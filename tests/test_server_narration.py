"""아나운서 음성(TTS) 테스트. TypeScript 판 server/narration.test.ts 를 옮긴 것이다 (모의 Windows 음성·모의 OpenAI 음성 API)."""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from realestate.lib.ai.types import CaptionError
from realestate.server.ai.network import FetchInit
from realestate.server.narration import NarrationService, wav_seconds
from tests._server_app_helpers import Client, Harness

KEY = "sk-narration-test-KEY-0123456789abcdef"


def wav(seconds: float, sr: int = 22050) -> bytes:
    """모의 음성: 22.05kHz 모노 16비트 WAV (길이는 초 단위)"""
    data = bytes(round(seconds * sr) * 2)
    header = (
        b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, sr, sr * 2, 2, 16) + b"data" + struct.pack("<I", len(data))
    )
    return header + data


class Calls:
    sapi = 0
    speech: list[dict[str, Any]] = []  # noqa: RUF012


calls = Calls()


async def fake_runner(script: str, env: dict[str, str]) -> str:
    if "GetInstalledVoices" in script:
        return "Microsoft Heami Desktop|ko-KR\r\nMicrosoft Zira Desktop|en-US\r\n"
    calls.sapi += 1
    Path(env["NARR_OUT"]).write_bytes(wav(2 + len(Path(env["NARR_IN"]).read_text(encoding="utf-8")) % 3))
    return ""


async def fake_speech(url: str, init: FetchInit) -> httpx.Response:
    calls.speech.append({"auth": init.headers.get("authorization"), "body": json.loads(init.body or b"{}")})
    return httpx.Response(200, content=wav(3), headers={"content-type": "audio/wav"})


@pytest.fixture(scope="module")
def h() -> Iterator[Harness]:
    with Harness("narr-test-", tts_platform="win32", tts_runner=fake_runner, tts_fetch=fake_speech) as harness:
        yield harness


def new_user(h: Harness, with_key: bool = False) -> Client:
    c, _ = h.make_user(key=KEY if with_key else None)
    return c


def sample_id(c: Client) -> str:
    return str(c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"])


# ---------- 음성·음악 목록 ----------
def test_only_korean_pc_voices_openai_voices_need_a_key_and_builtin_music_is_listed(h: Harness) -> None:
    c = new_user(h)
    v = c.get("/api/narration/voices").body
    heami = next(x for x in v["voices"] if x["id"] == "sapi:Microsoft Heami Desktop")
    assert heami["available"] is True and heami["provider"] == "sapi"
    assert not any("Zira" in x["id"] for x in v["voices"])  # 한국어가 아닌 음성은 제외
    assert next(x for x in v["voices"] if x["id"] == "openai:alloy")["available"] is False
    assert v["openaiConsent"] is False
    k = new_user(h, True)
    assert next(x for x in k.get("/api/narration/voices").body["voices"] if x["id"] == "openai:alloy")["available"] is True
    assert {"bright-morning.wav", "calm-evening.wav"} <= {t["id"] for t in c.get("/api/music").body["tracks"]}


# ---------- 아나운서 음성 만들기 ----------
def test_pc_voice_makes_scene_clips_reuses_existing_ones_and_files_are_owner_only(h: Harness) -> None:
    c = new_user(h)
    other = new_user(h)
    pid = sample_id(c)
    calls.sapi = 0
    r = c.post(f"/api/projects/{pid}/narration", {"voice": "sapi:Microsoft Heami Desktop"})
    assert r.status == 200
    nar = r.body["narration"]
    assert nar["enabled"] is True and nar["voice"] == "sapi:Microsoft Heami Desktop"
    assert len(nar["clips"]) == r.body["scenes"]
    assert calls.sapi == r.body["scenes"]
    import re

    assert all(re.fullmatch(r"user-media/[a-f0-9]{32}\.wav", x["src"]) and x["seconds"] >= 2 for x in nar["clips"])

    # 서버가 매물에 저장해 둔다
    saved = c.get(f"/api/projects/{pid}").body["project"]
    assert len(saved["audio"]["narration"]["clips"]) == len(nar["clips"])

    file = nar["clips"][0]["src"].replace("user-media/", "")
    got = c.get(f"/api/media/{file}")
    assert (got.status, got.headers["content-type"]) == (200, "audio/wav")
    assert other.get(f"/api/media/{file}").status == 404

    # 다시 만들면 이미 있는 클립을 재사용한다
    c.post(f"/api/projects/{pid}/narration", {"voice": "sapi:Microsoft Heami Desktop"})
    assert calls.sapi == r.body["scenes"]


def test_openai_voice_needs_user_consent_then_uses_own_key(h: Harness) -> None:
    c = new_user(h, True)
    pid = sample_id(c)
    calls.speech.clear()
    blocked = c.post(f"/api/projects/{pid}/narration", {"voice": "openai:alloy"})
    assert (blocked.status, blocked.body["error"]["code"]) == (409, "TEXT_CONSENT_REQUIRED")
    assert calls.speech == []

    assert c.post("/api/narration/consent", {"provider": "openai"}).body["openaiConsent"] is True
    assert c.get("/api/narration/voices").body["openaiConsent"] is True
    ok = c.post(f"/api/projects/{pid}/narration", {"voice": "openai:alloy"})
    assert ok.status == 200
    assert len(calls.speech) == ok.body["scenes"]
    assert calls.speech[0]["auth"] == f"Bearer {KEY}"
    assert calls.speech[0]["body"]["voice"] == "alloy" and calls.speech[0]["body"]["response_format"] == "wav"
    assert "마포구 상암동" in calls.speech[0]["body"]["input"]
    assert KEY not in ok.text
    assert ok.body["narration"]["clips"][0]["seconds"] == pytest.approx(3, abs=0.1)
    assert c.post("/api/narration/consent", {"provider": "gemini"}).status == 400


def test_bad_unavailable_or_keyless_voices_and_other_users_projects_are_rejected(h: Harness) -> None:
    c = new_user(h)
    pid = sample_id(c)
    assert c.post(f"/api/projects/{pid}/narration", {"voice": "sapi:Nobody"}).body["error"]["code"] == "BAD_VOICE"
    no_key = c.post(f"/api/projects/{pid}/narration", {"voice": "openai:alloy"})
    assert (no_key.status, no_key.body["error"]["code"]) == (409, "VOICE_UNAVAILABLE")
    assert new_user(h).post(f"/api/projects/{pid}/narration", {"voice": "sapi:Microsoft Heami Desktop"}).status == 404  # 남의 매물


# ---------- WAV 길이 ----------
def test_wav_seconds_uses_real_byte_count_when_data_size_is_bogus() -> None:
    b = bytearray(wav(1.5))
    assert wav_seconds(bytes(b)) == pytest.approx(1.5, abs=0.01)
    b[40:44] = struct.pack("<I", 0xFFFFFFFF)  # 스트리밍 응답처럼 크기를 모르는 경우
    assert wav_seconds(bytes(b)) == pytest.approx(1.5, abs=0.01)
    assert wav_seconds(b"not wav") is None


# ---------- 서비스 단독 ----------
async def _codes(coro: Any) -> str:
    try:
        await coro
        return "ok"
    except CaptionError as e:
        return e.code


async def test_openai_synthesis_errors_are_classified_without_leaking_provider_text() -> None:
    async def fetch_401(url: str, init: FetchInit) -> httpx.Response:
        return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": f"leak {KEY}"}})

    async def fetch_text(url: str, init: FetchInit) -> httpx.Response:
        return httpx.Response(200, content=b"not a wav")

    async def fetch_hang(url: str, init: FetchInit) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, content=wav(1))

    async def fetch_down(url: str, init: FetchInit) -> httpx.Response:
        raise ConnectionRefusedError("down")

    s = NarrationService(fetch_401)
    assert await _codes(s.synthesize("openai:alloy", "안녕하세요", api_key=KEY)) == "AUTH"
    assert await _codes(s.synthesize("openai:alloy", "안녕하세요")) == "NO_KEY"
    assert await _codes(s.synthesize("openai:nobody", "안녕하세요", api_key=KEY)) == "PROVIDER_UNAVAILABLE"
    assert await _codes(s.synthesize("openai:alloy", "   ", api_key=KEY)) == "INVALID_RESPONSE"
    assert await _codes(s.synthesize("openai:alloy", "가" * 901, api_key=KEY)) == "INVALID_RESPONSE"
    assert await _codes(s.synthesize("other:x", "안녕하세요")) == "PROVIDER_UNAVAILABLE"
    assert await _codes(NarrationService(fetch_text).synthesize("openai:alloy", "안녕", api_key=KEY)) == "INVALID_RESPONSE"
    assert await _codes(NarrationService(fetch_hang).synthesize("openai:alloy", "안녕", api_key=KEY, timeout_ms=50)) == "TIMEOUT"
    assert await _codes(NarrationService(fetch_down).synthesize("openai:alloy", "안녕", api_key=KEY)) == "NETWORK"
    try:
        await s.synthesize("openai:alloy", "안녕하세요", api_key=KEY)
    except CaptionError as e:
        assert KEY not in str(e) and KEY not in (e.detail or "")


async def test_sapi_runs_only_for_installed_korean_voices_and_cleans_temp_files(tmp_path: Path) -> None:
    seen: list[str] = []

    async def runner(script: str, env: dict[str, str]) -> str:
        if "GetInstalledVoices" in script:
            return "Microsoft Heami Desktop|ko-KR\r\n"
        seen.append(env["NARR_IN"])
        Path(env["NARR_OUT"]).write_bytes(wav(1))
        return ""

    async def no_fetch(url: str, init: FetchInit) -> httpx.Response:
        raise AssertionError("OpenAI 를 호출하면 안 된다")

    s = NarrationService(no_fetch, runner, "win32", tmp_dir=tmp_path)
    assert wav_seconds(await s.synthesize("sapi:Microsoft Heami Desktop", "안녕하세요")) == pytest.approx(1, abs=0.01)
    assert list(tmp_path.iterdir()) == []  # 임시 파일은 지운다
    assert await _codes(s.synthesize("sapi:Other", "안녕하세요")) == "PROVIDER_UNAVAILABLE"
    assert len(seen) == 1

    async def broken(script: str, env: dict[str, str]) -> str:
        if "GetInstalledVoices" in script:
            return "Microsoft Heami Desktop|ko-KR\r\n"
        raise RuntimeError("powershell failed")

    assert await _codes(NarrationService(no_fetch, broken, "win32", tmp_dir=tmp_path).synthesize("sapi:Microsoft Heami Desktop", "안녕")) == "PROVIDER_ERROR"
    assert list(tmp_path.iterdir()) == []
    v = await NarrationService(no_fetch, None, "linux").voices(False)
    assert next(x for x in v if x.id == "sapi:none").note == "Windows 에서만 쓸 수 있습니다"
