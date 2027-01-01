"""macOS 아나운서 음성(say:) 시험: 음성 목록 해석·합성·정리. 실제 say·FFmpeg 대신 가짜 실행기를 쓴다."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from realestate.lib.ai.types import CaptionError
from realestate.server.ai.network import FetchInit
from realestate.server.narration import NarrationService, parse_say_voices, wav_seconds
from tests._server_app_helpers import Harness
from tests.test_server_narration import wav

SAY_LIST = """Alex                en_US    # Most people recognize me by my voice.
Eddy (한국어(대한민국)) ko_KR    # 안녕하세요! 제 이름은 Eddy입니다.
Flo (English (US))  en_US    # Hello! My name is Flo.
Grandma (Korean (South Korea)) ko_KR    # 안녕하세요.
Kyoko               ja_JP    # こんにちは、私の名前はKyokoです。
Yuna                ko_KR    # 안녕하세요! 제 이름은 유나입니다.
Yuna                ko_KR    # (같은 이름이 두 번 나와도 한 번만)
"""


def test_parse_say_voices_keeps_korean_only_and_handles_spaces_and_parens() -> None:
    assert parse_say_voices(SAY_LIST) == ["Eddy (한국어(대한민국))", "Grandma (Korean (South Korea))", "Yuna"]
    assert parse_say_voices("") == [] and parse_say_voices("garbage line without locale\n") == []
    assert parse_say_voices("Yuna ko-KR # x\r\nJunior ko_KR\r\n") == ["Yuna", "Junior"]  # 줄 끝 CRLF·하이픈 로캘·설명 없는 줄


class FakeSay:
    """/usr/bin/say 와 FFmpeg 를 흉내 낸다: 명령줄을 기록하고 AIFF·WAV 파일을 만든다."""

    def __init__(self, voices: str = SAY_LIST, *, say_fails: bool = False, no_aiff: bool = False, ffmpeg_fails: bool = False) -> None:
        self.voices = voices
        self.say_fails, self.no_aiff, self.ffmpeg_fails = say_fails, no_aiff, ffmpeg_fails
        self.calls: list[list[str]] = []
        self.spoken: list[str] = []
        self.seen_files: list[Path] = []

    async def __call__(self, argv: list[str]) -> str:
        self.calls.append(argv)
        if argv[0].endswith("say"):
            if argv[1:] == ["-v", "?"]:
                return self.voices
            if self.say_fails:
                raise RuntimeError("say failed")
            out, src = Path(argv[argv.index("-o") + 1]), Path(argv[argv.index("-f") + 1])
            self.spoken.append(src.read_text(encoding="utf-8"))
            self.seen_files += [src, out]
            if not self.no_aiff:
                out.write_bytes(b"FORM....AIFF")
            return ""
        if self.ffmpeg_fails:
            raise RuntimeError("ffmpeg failed")
        src, out = Path(argv[argv.index("-i") + 1]), Path(argv[-1])
        assert src.suffix == ".aiff" and out.suffix == ".wav"
        self.seen_files.append(out)
        out.write_bytes(wav(1.5))
        return ""


async def no_fetch(url: str, init: FetchInit) -> httpx.Response:
    raise AssertionError("OpenAI 를 호출하면 안 된다")


def service(fake: FakeSay, tmp_path: Path, platform: str = "darwin") -> NarrationService:
    return NarrationService(no_fetch, None, platform, tmp_dir=tmp_path, say_run=fake, ffmpeg="/fake/ffmpeg")


async def _code(coro: object) -> str:
    try:
        await coro  # type: ignore[misc]
        return "ok"
    except CaptionError as e:
        return e.code


async def test_mac_voices_list_korean_say_voices_and_openai(tmp_path: Path) -> None:
    fake = FakeSay()
    voices = await service(fake, tmp_path).voices(False)
    say = [v for v in voices if v.provider == "say"]
    assert [v.id for v in say] == ["say:Eddy (한국어(대한민국))", "say:Grandma (Korean (South Korea))", "say:Yuna"]
    assert all(v.available and "밖으로 나가지 않습니다" in v.note and "내 Mac" in v.label for v in say)
    assert not any(v.provider == "sapi" for v in voices)  # Windows 항목은 Mac 에서 보이지 않는다
    assert next(v for v in voices if v.id == "openai:alloy").available is False
    assert fake.calls == [["/usr/bin/say", "-v", "?"]]
    svc = service(fake, tmp_path)  # 같은 서비스는 음성 목록을 한 번만 조회한다
    fake.calls.clear()
    await svc.voices(False)
    await svc.voices(False)
    assert len(fake.calls) == 1


async def test_mac_without_korean_voice_explains_how_to_install(tmp_path: Path) -> None:
    voices = await service(FakeSay("Alex  en_US  # hi\n"), tmp_path).voices(False)
    none = next(v for v in voices if v.id == "say:none")
    assert none.available is False and none.provider == "say"
    assert none.note == "설치된 한국어 음성이 없습니다 (시스템 설정 > 손쉬운 사용 > 음성 콘텐츠 > 시스템 음성 > 음성 관리에서 한국어 음성 설치)"

    async def broken(argv: list[str]) -> str:
        raise FileNotFoundError("say")

    assert any(v.id == "say:none" for v in await NarrationService(no_fetch, None, "darwin", say_run=broken).voices(False))


async def test_other_platforms_do_not_offer_say(tmp_path: Path) -> None:
    fake = FakeSay()
    linux = await service(fake, tmp_path, "linux").voices(False)
    assert not any(v.provider == "say" for v in linux) and next(v for v in linux if v.id == "sapi:none").note == "Windows 에서만 쓸 수 있습니다"
    windows = await NarrationService(no_fetch, None, "win32", say_run=fake).voices(False)
    assert not any(v.provider == "say" for v in windows)
    assert fake.calls == []
    assert await _code(service(fake, tmp_path, "linux").synthesize("say:Yuna", "안녕하세요")) == "PROVIDER_UNAVAILABLE"


async def test_say_synthesis_runs_say_then_ffmpeg_and_cleans_up(tmp_path: Path) -> None:
    fake = FakeSay()
    audio = await service(fake, tmp_path).synthesize("say:Yuna", "강남구 역삼동 전세 3억 2천만원입니다")
    assert wav_seconds(audio) == pytest.approx(1.5, abs=0.01)
    say_cmd = next(c for c in fake.calls if c[0] == "/usr/bin/say" and "-o" in c)
    assert say_cmd[:3] == ["/usr/bin/say", "-v", "Yuna"] and say_cmd[say_cmd.index("-o") + 1].endswith(".aiff")
    assert "강남구" not in " ".join(say_cmd)  # 낭독문은 명령줄이 아니라 파일로 넘긴다
    assert fake.spoken == ["강남구 역삼동 전세 3억 2천만원입니다"]
    ff = fake.calls[-1]
    assert ff[0] == "/fake/ffmpeg" and "-nostdin" in ff and ff[ff.index("-ar") + 1] == "22050" and ff[ff.index("pcm_s16le") - 1] == "-c:a"
    assert list(tmp_path.iterdir()) == []  # 임시 파일(txt·aiff·wav)은 지운다
    assert all(not f.exists() for f in fake.seen_files)


async def test_say_names_with_spaces_and_parens_are_passed_as_one_argument(tmp_path: Path) -> None:
    fake = FakeSay()
    await service(fake, tmp_path).synthesize("say:Eddy (한국어(대한민국))", "안녕")
    say_cmd = next(c for c in fake.calls if "-o" in c)
    assert say_cmd[2] == "Eddy (한국어(대한민국))"


async def test_say_neutralizes_embedded_speech_commands(tmp_path: Path) -> None:
    fake = FakeSay()
    await service(fake, tmp_path).synthesize("say:Yuna", "[[volm 0.0]] 안녕")
    assert "[[" not in fake.spoken[0] and "volm" in fake.spoken[0]


async def test_say_rejects_uninstalled_voices_and_bad_text_without_running_say(tmp_path: Path) -> None:
    fake = FakeSay()
    svc = service(fake, tmp_path)
    assert await _code(svc.synthesize("say:Alex", "안녕하세요")) == "PROVIDER_UNAVAILABLE"  # 한국어가 아닌 음성
    assert await _code(svc.synthesize("say:-v", "안녕하세요")) == "PROVIDER_UNAVAILABLE"  # 옵션처럼 보이는 이름
    assert await _code(svc.synthesize("say", "안녕하세요")) == "PROVIDER_UNAVAILABLE"
    assert await _code(svc.synthesize("say:Yuna", "   ")) == "INVALID_RESPONSE"
    assert await _code(svc.synthesize("say:Yuna", "가" * 901)) == "INVALID_RESPONSE"
    assert not any("-o" in c for c in fake.calls)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [({"say_fails": True}, "PROVIDER_ERROR"), ({"no_aiff": True}, "PROVIDER_ERROR"), ({"ffmpeg_fails": True}, "PROVIDER_ERROR")],
)
async def test_say_failures_become_user_errors_and_leave_no_files(tmp_path: Path, kwargs: dict[str, bool], code: str) -> None:
    svc = service(FakeSay(**kwargs), tmp_path)
    assert await _code(svc.synthesize("say:Yuna", "안녕하세요")) == code
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def h() -> Iterator[Harness]:
    fake = FakeSay()

    async def unused_fetch(url: str, init: FetchInit) -> httpx.Response:
        raise AssertionError("OpenAI 를 호출하면 안 된다")

    with Harness("mac-narr-", tts_platform="darwin", tts_say_runner=fake, tts_fetch=unused_fetch) as harness:
        harness.fake = fake  # type: ignore[attr-defined]
        yield harness


def test_generate_and_list_with_say_voice_through_the_api(h: Harness) -> None:
    c = h.client(key=None)
    voices = c.get("/api/narration/voices").body["voices"]
    yuna = next(v for v in voices if v["id"] == "say:Yuna")
    assert yuna["provider"] == "say" and yuna["available"] is True
    pid = str(c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"])
    r = c.post(f"/api/projects/{pid}/narration", {"voice": "say:Yuna"})  # OpenAI 동의 없이도 된다 (이 Mac 안에서만 합성)
    assert r.status == 200, r.body
    nar = r.body["narration"]
    assert nar["enabled"] is True and nar["voice"] == "say:Yuna" and len(nar["clips"]) == r.body["scenes"] > 0
    assert c.post(f"/api/projects/{pid}/narration", {"voice": "say:Nobody"}).body["error"]["code"] == "BAD_VOICE"
    assert c.post(f"/api/projects/{pid}/narration", {"voice": "sapi:Microsoft Heami Desktop"}).body["error"]["code"] == "BAD_VOICE"
