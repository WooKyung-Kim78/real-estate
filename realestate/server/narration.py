"""아나운서 음성(TTS). 장면별 낭독문을 WAV 로 합성해 둔다 (렌더·미리보기 중에는 합성하지 않는다).

- sapi  : Windows 에 설치된 한국어 음성(예: Microsoft Heami). 로컬에서만 합성하며 어떤 데이터도 밖으로 나가지 않는다.
- say   : macOS 에 설치된 한국어 음성(예: Yuna). /usr/bin/say 로 AIFF 를 만들고 FFmpeg 로 WAV 로 바꾼다. 로컬에서만 합성하며
          어떤 데이터도 밖으로 나가지 않는다.
- openai: 사용자 본인의 OpenAI 키로 낭독문(주소·금액 포함)을 OpenAI 에 보낸다. 사용자의 명시적 확인이 필요하다.

목소리 id 는 'sapi:<Windows 음성 이름>' · 'say:<macOS 음성 이름>' · 'openai:<목소리>' 이며, voices() 에 있는 것만 합성할 수 있다.
NarrationService 는 프레임워크 비종속이다. 목소리 목록(voices), 낭독문 하나의 합성(synthesize), 매물 전체 클립 만들기(generate)를 제공한다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import struct
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from realestate.lib.ai.types import CaptionError
from realestate.lib.app_types import VoiceInfo
from realestate.lib.export_guard import plan_render
from realestate.lib.jsutil import js_len, js_round, js_trim, to_iso_string
from realestate.lib.media import is_user_media, user_media_file
from realestate.lib.narration import narration_hash, scene_narration_text
from realestate.lib.schema import NarrationClip, NarrationConfig, Project
from realestate.server.ai.network import FetchInit, FetchLike, to_network_error
from realestate.server.ai.openai import classify_openai_failure
from realestate.server.http import HttpError
from realestate.server.projects import UserFiles

OPENAI_SPEECH_URL = "https://api.openai.com/v1/audio/speech"
OPENAI_TTS_MODEL = "gpt-4o-mini-tts"
OPENAI_VOICES = ("alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer")
OPENAI_INSTRUCTIONS = "한국어 부동산 안내 방송의 아나운서처럼 차분하고 또렷하게, 약간 밝은 톤으로 읽어 주세요. 숫자와 단위는 정확하게 읽고 문장 사이에 짧게 쉬어 주세요."

Voice = VoiceInfo
# PowerShell 스크립트와 환경 변수를 받아 표준 출력을 돌려준다 (시험에서 모의 실행기로 바꾼다)
PowerShellRunner = Callable[[str, dict[str, str]], Awaitable[str]]
# 명령줄(say·FFmpeg)을 받아 표준 출력을 돌려준다. 실패하면 예외 (시험에서 모의 실행기로 바꾼다)
SayRunner = Callable[[list[str]], Awaitable[str]]

SAY_BIN = "/usr/bin/say"
SAY_NONE_NOTE = "설치된 한국어 음성이 없습니다 (시스템 설정 > 손쉬운 사용 > 음성 콘텐츠 > 시스템 음성 > 음성 관리에서 한국어 음성 설치)"
# `say -v '?'` 의 한 줄: "Yuna                ko_KR    # 안녕하세요! …" (이름에 공백·괄호가 있을 수 있다)
_SAY_VOICE_LINE = re.compile(r"^(?P<name>\S.*?)\s+(?P<locale>[A-Za-z]{2,3}[_-][A-Za-z0-9]{2,8})\s*(?:#.*)?$")

_LIST_VOICES_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
    "ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name }"
)
_SPEAK_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; $t = [System.IO.File]::ReadAllText($env:NARR_IN, [System.Text.Encoding]::UTF8); "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoice($env:NARR_VOICE); $s.Rate = 3; "
    "$s.SetOutputToWaveFile($env:NARR_OUT); $s.Speak($t); $s.Dispose()"
)


def _run_powershell(script: str, env: dict[str, str]) -> str:
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        env={**os.environ, **env},
        capture_output=True,
        timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=True,
    )
    return r.stdout.decode("utf-8", errors="replace")


async def default_runner(script: str, env: dict[str, str]) -> str:
    # 이벤트 루프 종류와 무관하게 동작하도록 스레드에서 실행한다
    return await asyncio.to_thread(_run_powershell, script, env)


def _run_argv(argv: list[str]) -> str:
    r = subprocess.run(argv, capture_output=True, timeout=90, check=True, stdin=subprocess.DEVNULL)
    return r.stdout.decode("utf-8", errors="replace")


async def default_say_runner(argv: list[str]) -> str:
    return await asyncio.to_thread(_run_argv, argv)


def parse_say_voices(out: str) -> list[str]:
    """`say -v '?'` 출력에서 한국어(ko_KR 등) 음성 이름만 모은다 (같은 이름은 한 번만)."""
    names: list[str] = []
    for line in re.split(r"\r?\n", out):
        m = _SAY_VOICE_LINE.match(line.strip())
        if m and m["locale"].lower().startswith("ko") and m["name"] not in names:
            names.append(m["name"])
    return names


def _find_ffmpeg() -> str:
    env = os.environ.get("FFMPEG_BIN")
    if env:
        return env
    import imageio_ffmpeg

    return str(imageio_ffmpeg.get_ffmpeg_exe())


def wav_seconds(buf: bytes) -> float | None:
    """WAV 헤더에서 재생 시간(초)을 구한다. data 크기 필드가 비정상(스트리밍)이어도 실제 바이트 수로 계산한다."""
    if len(buf) < 44 or buf[0:4] != b"RIFF" or buf[8:12] != b"WAVE":
        return None
    pos = 12
    byte_rate = 0
    while pos + 8 <= len(buf):
        cid = buf[pos : pos + 4]
        size = struct.unpack("<I", buf[pos + 4 : pos + 8])[0]
        if cid == b"fmt " and pos + 20 <= len(buf):
            byte_rate = struct.unpack("<I", buf[pos + 16 : pos + 20])[0]
        if cid == b"data":
            available = len(buf) - (pos + 8)
            n = available if size in (0, 0xFFFFFFFF) else min(available, size)
            return n / byte_rate if byte_rate > 0 else None
        pos += 8 + size + (size % 2)
    return None


class NarrationService:
    def __init__(
        self,
        fetch: FetchLike,
        run: PowerShellRunner | None = None,
        platform: str | None = None,
        speech_url: str | None = None,
        tmp_dir: str | Path | None = None,
        now: Callable[[], datetime] | None = None,
        *,
        say_run: SayRunner | None = None,
        ffmpeg: str | None = None,
    ) -> None:
        self._fetch = fetch
        self._run = run or default_runner
        self._say_run = say_run or default_say_runner
        self._ffmpeg = ffmpeg
        self._platform = platform or sys.platform
        self._speech_url = speech_url or OPENAI_SPEECH_URL
        self._tmp_dir = Path(tmp_dir) if tmp_dir else Path(tempfile.gettempdir())
        self._now = now or (lambda: datetime.now(UTC))
        self._sapi_voices: list[str] | None = None
        self._say_voices: list[str] | None = None
        self._busy: set[str] = set()

    @property
    def is_windows(self) -> bool:
        return self._platform in ("win32", "windows")

    @property
    def is_mac(self) -> bool:
        return self._platform in ("darwin", "macos")

    async def installed_korean(self) -> list[str]:
        """설치된 한국어 SAPI 음성 이름 목록 (Windows 에서만. 조회에 실패하면 빈 목록)"""
        if not self.is_windows:
            return []
        if self._sapi_voices is None:
            try:
                out = await self._run(_LIST_VOICES_SCRIPT, {})
                names: list[str] = []
                for line in re.split(r"\r?\n", out):
                    parts = js_trim(line).split("|")
                    if parts[0] and re.match(r"ko", parts[1] if len(parts) > 1 else "", re.IGNORECASE):
                        names.append(parts[0])
                self._sapi_voices = names
            except Exception:  # noqa: BLE001 - 음성 목록을 못 읽으면 ‘없음’으로 본다
                self._sapi_voices = []
        return self._sapi_voices

    async def installed_say_korean(self) -> list[str]:
        """설치된 한국어 macOS 음성 이름 목록 (macOS 에서만. `say -v '?'` 조회에 실패하면 빈 목록)"""
        if not self.is_mac:
            return []
        if self._say_voices is None:
            try:
                self._say_voices = parse_say_voices(await self._say_run([SAY_BIN, "-v", "?"]))
            except Exception:  # noqa: BLE001 - 음성 목록을 못 읽으면 ‘없음’으로 본다
                self._say_voices = []
        return self._say_voices

    async def voices(self, openai_key: bool) -> list[Voice]:
        out: list[Voice] = []
        ko = await self.installed_korean()
        for n in ko:
            out.append(
                Voice(
                    id=f"sapi:{n}",
                    label=f"{n} (내 PC 한국어 음성)",
                    provider="sapi",
                    available=True,
                    note="내 PC 에서만 합성합니다. 데이터가 밖으로 나가지 않습니다",
                )
            )
        if self.is_mac:
            say_ko = await self.installed_say_korean()
            for n in say_ko:
                out.append(
                    Voice(
                        id=f"say:{n}",
                        label=f"{n} (내 Mac 한국어 음성)",
                        provider="say",
                        available=True,
                        note="내 Mac 에서만 합성합니다. 데이터가 밖으로 나가지 않습니다",
                    )
                )
            if not say_ko:
                out.append(Voice(id="say:none", label="macOS 한국어 음성", provider="say", available=False, note=SAY_NONE_NOTE))
        elif not ko:
            note = (
                "설치된 한국어 음성이 없습니다 (Windows 설정 > 시간 및 언어 > 음성에서 한국어 음성 설치)"
                if self.is_windows
                else "Windows 에서만 쓸 수 있습니다"
            )
            out.append(Voice(id="sapi:none", label="Windows 한국어 음성", provider="sapi", available=False, note=note))
        for v in OPENAI_VOICES:
            out.append(
                Voice(
                    id=f"openai:{v}",
                    label=f"OpenAI {v}",
                    provider="openai",
                    available=openai_key,
                    note="낭독문(주소·금액 포함)을 OpenAI 로 전송합니다" if openai_key else "설정에서 OpenAI API 키를 저장해야 합니다",
                )
            )
        return out

    async def synthesize(self, voice_id: str, text: str, *, api_key: str | None = None, timeout_ms: int = 60_000) -> bytes:
        """낭독문 하나를 WAV 로 합성한다. 목소리는 voices() 에 있는 것만 허용한다."""
        parts = voice_id.split(":")[:2]  # JS split(':', 2) 와 같다
        provider = parts[0]
        name = parts[1] if len(parts) > 1 else None
        if not js_trim(text) or js_len(text) > 900:
            raise CaptionError("INVALID_RESPONSE", "tts-text", "낭독문이 비어 있거나 너무 깁니다")
        if provider == "sapi":
            return await self._sapi(name, text)
        if provider == "say":
            return await self._say(name, text)
        if provider == "openai":
            return await self._openai(name, text, api_key, timeout_ms)
        raise CaptionError("PROVIDER_UNAVAILABLE", "tts-voice", "선택할 수 없는 목소리입니다")

    async def _say(self, name: str | None, text: str) -> bytes:
        if name is None or name not in await self.installed_say_korean():
            raise CaptionError("PROVIDER_UNAVAILABLE", "tts-say", "설치되지 않은 음성입니다")
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        id = secrets.token_hex(8)
        in_file = self._tmp_dir / f"narr-{id}.txt"
        aiff = self._tmp_dir / f"narr-{id}.aiff"
        wav = self._tmp_dir / f"narr-{id}.wav"
        # say 는 [[rate 100]] 같은 내장 명령을 해석하므로 낭독문의 ‘[[’ 는 무력화한다. 낭독문은 명령줄이 아닌 파일로 넘긴다
        in_file.write_text(text.replace("[[", "[ ["), encoding="utf-8")
        try:
            await self._say_run([SAY_BIN, "-v", name, "-o", str(aiff), "-f", str(in_file)])
            if not aiff.exists():
                raise CaptionError("PROVIDER_ERROR", "tts-say-nofile", "음성 파일을 만들지 못했습니다")
            ffmpeg = self._ffmpeg or _find_ffmpeg()
            await self._say_run(
                [ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-i", str(aiff), "-map_metadata", "-1", "-ac", "1", "-ar", "22050"]
                + ["-c:a", "pcm_s16le", str(wav)]
            )
            if not wav.exists():
                raise CaptionError("PROVIDER_ERROR", "tts-say-nowav", "음성 파일을 만들지 못했습니다")
            return wav.read_bytes()
        except CaptionError:
            raise
        except Exception:  # noqa: BLE001 - 어떤 실패든 사용자 안내 문구로 바꾼다
            raise CaptionError("PROVIDER_ERROR", "tts-say", "내 Mac 의 음성 합성에 실패했습니다") from None
        finally:
            for f in (in_file, aiff, wav):
                f.unlink(missing_ok=True)

    async def _sapi(self, name: str | None, text: str) -> bytes:
        if name is None or name not in await self.installed_korean():
            raise CaptionError("PROVIDER_UNAVAILABLE", "tts-sapi", "설치되지 않은 음성입니다")
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        id = secrets.token_hex(8)
        in_file = self._tmp_dir / f"narr-{id}.txt"
        out_file = self._tmp_dir / f"narr-{id}.wav"
        in_file.write_text(text, encoding="utf-8")
        try:
            await self._run(_SPEAK_SCRIPT, {"NARR_IN": str(in_file), "NARR_OUT": str(out_file), "NARR_VOICE": name})
            if not out_file.exists():
                raise CaptionError("PROVIDER_ERROR", "tts-sapi-nofile", "음성 파일을 만들지 못했습니다")
            return out_file.read_bytes()
        except CaptionError:
            raise
        except Exception:  # noqa: BLE001 - 어떤 실패든 사용자 안내 문구로 바꾼다
            raise CaptionError("PROVIDER_ERROR", "tts-sapi", "내 PC 의 음성 합성에 실패했습니다") from None
        finally:
            in_file.unlink(missing_ok=True)
            out_file.unlink(missing_ok=True)

    async def _openai(self, voice: str | None, text: str, api_key: str | None, timeout_ms: int) -> bytes:
        if voice is None or voice not in OPENAI_VOICES:
            raise CaptionError("PROVIDER_UNAVAILABLE", "tts-voice", "선택할 수 없는 목소리입니다")
        if not api_key:
            raise CaptionError("NO_KEY")
        body = json.dumps(
            {"model": OPENAI_TTS_MODEL, "voice": voice, "input": text, "response_format": "wav", "instructions": OPENAI_INSTRUCTIONS},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        cm = asyncio.timeout(timeout_ms / 1000)
        try:
            async with cm:
                try:
                    res = await self._fetch(
                        self._speech_url,
                        FetchInit("POST", {"content-type": "application/json", "authorization": f"Bearer {api_key}"}, body),
                    )
                except Exception as e:
                    raise to_network_error(e) from e
                if not res.is_success:
                    try:
                        parsed: Any = res.json()
                    except ValueError:
                        parsed = None
                    raise classify_openai_failure(res.status_code, parsed)
                buf = res.content
        except CaptionError:
            raise
        except Exception as e:
            if cm.expired():
                raise CaptionError("TIMEOUT") from e
            raise to_network_error(e) from e
        if wav_seconds(buf) is None:
            raise CaptionError("INVALID_RESPONSE", "tts-not-wav", "음성 응답을 해석하지 못했습니다")
        return buf

    # ---------- 매물 전체 ----------
    def try_lock(self, user_id: str) -> bool:
        """사용자당 동시에 한 번만 만든다. 이미 만드는 중이면 False"""
        if user_id in self._busy:
            return False
        self._busy.add(user_id)
        return True

    def unlock(self, user_id: str) -> None:
        self._busy.discard(user_id)

    async def generate(
        self,
        user_id: str,
        project: Project,
        voice: str,
        files: UserFiles,
        *,
        openai_key: str | None,
        openai_consent: bool,
    ) -> tuple[NarrationConfig, int]:
        """매물의 장면별 낭독문을 합성해 사용자 폴더에 저장하고 (narration 설정, 장면 수) 를 돌려준다. 매물은 수정하지 않는다.

        오류: HttpError(400 BAD_VOICE, 409 VOICE_UNAVAILABLE, 429 BUSY, 413 QUOTA_EXCEEDED), CaptionError(동의·공급자 오류)
        같은 낭독문·목소리의 기존 클립은 다시 합성하지 않는다.
        """
        listed = await self.voices(openai_key is not None)
        v = next((x for x in listed if x.id == voice), None)
        if v is None:
            raise HttpError(400, "BAD_VOICE", "선택할 수 없는 목소리입니다")
        if not v.available:
            raise HttpError(409, "VOICE_UNAVAILABLE", v.note)
        if v.provider == "openai" and not openai_consent:
            raise CaptionError("TEXT_CONSENT_REQUIRED", None, "낭독문(주소·금액 포함)을 OpenAI 에 보내기 전에 확인이 필요합니다")
        if not self.try_lock(user_id):
            raise HttpError(429, "BUSY", "음성을 만드는 중입니다. 끝난 뒤 다시 시도하세요")
        try:
            media_dir = files.media_dir(user_id)
            scenes = plan_render(project, "review").storyboard.scenes
            texts = list(dict.fromkeys(t for t in (scene_narration_text(s, project) for s in scenes) if t))[:40]
            n = project.audio.narration
            prior = {c.textHash: c for c in n.clips} if n.voice == voice else {}
            clips: list[NarrationClip] = []
            used = files.used_bytes(user_id)
            for text in texts:
                h = narration_hash(text, voice)
                had = prior.get(h)
                if had and is_user_media(had.src) and files.media_path(user_id, user_media_file(had.src)):
                    clips.append(had)
                    continue
                wav = await self.synthesize(voice, text, api_key=openai_key)
                seconds = wav_seconds(wav)
                if not seconds or seconds <= 0:
                    raise CaptionError("INVALID_RESPONSE", "tts-duration", "음성 길이를 알 수 없습니다")
                file = f"{hashlib.sha256(wav).hexdigest()[:32]}.wav"
                if not (media_dir / file).exists():
                    if used + len(wav) > files.quota_bytes:
                        raise HttpError(
                            413, "QUOTA_EXCEEDED", "저장 용량을 초과했습니다. 사용하지 않는 매물을 영구 삭제해 공간을 확보하세요"
                        )
                    (media_dir / file).write_bytes(wav)
                    used += len(wav)
                try:
                    clips.append(NarrationClip(textHash=h, src=f"user-media/{file}", seconds=js_round(seconds * 100) / 100))
                except ValidationError:
                    raise CaptionError("INVALID_RESPONSE", "tts-duration", "음성 길이를 알 수 없습니다") from None
            result = NarrationConfig(enabled=True, voice=voice, generatedAt=to_iso_string(self._now()), clips=clips)
            return result, len(texts)
        finally:
            self.unlock(user_id)
