"""macOS 지원 시험 (경로·런처·글꼴·네트워크·렌더 종료). 실제 Mac 없이 운영체제 값(platform)·가짜 실행기·임시 폴더로 각 분기를 검사한다."""

from __future__ import annotations

import io
import os
import signal
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
import truststore

from realestate import launcher, paths
from realestate.lib import fonts as fonts_mod
from realestate.lib.fonts import (
    FontSpec,
    choose_face_index,
    collection_face_names,
    last_resort_fonts,
    pick_system_font,
    ttc_face_index,
)
from realestate.render import overlay
from realestate.server import render_jobs
from realestate.server.ai import network
from realestate.server.ai.macos_proxy import MacProxySettings, macos_bypass, parse_scutil_proxy, read_macos_proxy

# ---------------------------------------------------------------- 경로


def test_default_user_data_dir_per_platform(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert paths.default_user_data_dir("win32", {"APPDATA": str(tmp_path / "Roaming")}, home) == tmp_path / "Roaming" / "real-estate"
    assert paths.default_user_data_dir("win32", {}, home) == home / "AppData" / "Roaming" / "real-estate"
    assert paths.default_user_data_dir("darwin", {"APPDATA": "x", "XDG_DATA_HOME": "y"}, home) == home / "Library" / "Application Support" / "real-estate"
    assert paths.default_user_data_dir("linux", {"XDG_DATA_HOME": str(tmp_path / "xdg")}, home) == tmp_path / "xdg" / "real-estate"
    assert paths.default_user_data_dir("linux", {}, home) == home / ".local" / "share" / "real-estate"


def test_log_dir_is_library_logs_on_mac_and_data_dir_elsewhere(tmp_path: Path) -> None:
    assert paths.log_dir("darwin", tmp_path / "data", tmp_path / "home") == tmp_path / "home" / "Library" / "Logs" / "real-estate"
    assert paths.log_dir("win32", tmp_path / "data", tmp_path / "home") == tmp_path / "data"
    assert paths.log_dir("linux", tmp_path / "data") == tmp_path / "data"


def test_frozen_bundle_reads_assets_from_meipass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """.app 으로 묶이면 public/ 은 sys._MEIPASS 아래에 있다 (ROOT 는 가져올 때 정해지므로 모듈을 다시 불러 확인한다)."""
    import importlib

    bundle = tmp_path / "RealEstateShorts.app" / "Contents" / "Frameworks"
    (bundle / "public").mkdir(parents=True)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.delenv("REALESTATE_ASSET_DIR", raising=False)
    try:
        reloaded = importlib.reload(paths)
        assert reloaded.asset_dir() == (bundle / "public").resolve()
        assert reloaded.ROOT == bundle.resolve()
    finally:
        monkeypatch.undo()
        importlib.reload(paths)


# ---------------------------------------------------------------- 런처
def test_should_log_to_file_only_for_frozen_app_without_terminal() -> None:
    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    assert launcher.should_log_to_file({}, frozen=True, stdout=io.StringIO()) is True  # Finder 더블클릭: 터미널 없음
    assert launcher.should_log_to_file({}, frozen=True, stdout=None) is True
    assert launcher.should_log_to_file({}, frozen=True, stdout=Tty()) is False  # 터미널에서 실행
    assert launcher.should_log_to_file({}, frozen=False, stdout=io.StringIO()) is False  # 개발 실행·시험은 그대로 출력
    assert launcher.should_log_to_file({}, frozen=False, stdout=None) is True
    assert launcher.should_log_to_file({"REALESTATE_LOG": "stdout"}, frozen=True, stdout=None) is False
    assert launcher.should_log_to_file({"REALESTATE_LOG": "FILE"}, frozen=False, stdout=Tty()) is True


def test_log_file_path_mac_vs_other(tmp_path: Path) -> None:
    assert launcher.log_file_path(tmp_path / "data", "darwin", tmp_path / "home") == tmp_path / "home" / "Library" / "Logs" / "real-estate" / "real-estate.log"
    assert launcher.log_file_path(tmp_path / "data", "win32", tmp_path / "home") == tmp_path / "data" / "real-estate.log"


def test_redirect_output_to_log_appends_rotates_and_survives_unwritable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "dup2", lambda *_a: None)  # 시험 프로세스의 실제 표준 출력 기술자는 건드리지 않는다
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(launcher, "_log_path", None)
    log = tmp_path / "Logs" / "real-estate.log"
    log.parent.mkdir()
    log.write_bytes(b"x" * (launcher.MAX_LOG_BYTES + 1))
    got = launcher.redirect_output_to_log(log)
    try:
        assert got == log and sys.stdout is sys.stderr
        print("한글 로그 줄", flush=True)
        sys.stdout.flush()
    finally:
        sys.stdout.close()
    assert (tmp_path / "Logs" / "real-estate.log.1").stat().st_size > launcher.MAX_LOG_BYTES  # 너무 커서 넘겼다
    text = log.read_text(encoding="utf-8")
    assert "시작 (pid" in text and "한글 로그 줄" in text
    blocked = tmp_path / "file-not-dir"
    blocked.write_text("x")
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert launcher.redirect_output_to_log(blocked / "sub" / "a.log") is None  # 만들 수 없으면 출력은 그대로 둔다


def test_notify_failure_shows_dialog_only_for_headless_mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    run = lambda argv, **_k: calls.append(argv)
    monkeypatch.setattr(launcher, "_log_path", None)
    assert launcher.notify_failure("실패", run=run, platform="darwin") is False  # 로그로 돌리지 않았으면(터미널 실행) 알리지 않는다
    monkeypatch.setattr(launcher, "_log_path", tmp_path / 'real"estate.log')
    assert launcher.notify_failure("실패", run=run, platform="win32") is False
    assert launcher.notify_failure('실패 "원인"', run=run, platform="darwin") is True
    argv = calls[0]
    assert argv[:2] == ["/usr/bin/osascript", "-e"]
    assert '\\"원인\\"' in argv[2] and 'real\\"estate.log' in argv[2] and "display dialog" in argv[2]

    def boom(*_a: Any, **_k: Any) -> None:
        raise OSError("no osascript")

    assert launcher.notify_failure("실패", run=boom, platform="darwin") is False


def test_open_url_falls_back_to_open_command_on_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **_k: Any) -> Any:
        calls.append(argv)
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: False)
    assert launcher.open_url("http://127.0.0.1:8787", run=fake_run, platform="darwin") is True
    assert calls == [["/usr/bin/open", "http://127.0.0.1:8787"]]
    assert launcher.open_url("http://127.0.0.1:8787", run=fake_run, platform="win32") is False
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: True)
    calls.clear()
    assert launcher.open_url("http://127.0.0.1:8787", run=fake_run, platform="darwin") is True and calls == []


def test_signal_handlers_skip_names_the_platform_lacks() -> None:
    hooked: dict[Any, Any] = {}
    mac_like = types.SimpleNamespace(SIGINT=2, SIGTERM=15, SIGHUP=1, signal=lambda n, h: hooked.__setitem__(n, h))  # SIGBREAK 없음
    called: list[int] = []
    assert launcher.install_signal_handlers(lambda: called.append(1), mac_like) == ["SIGINT", "SIGTERM", "SIGHUP"]
    hooked[15](15, None)
    assert called == [1]
    windows_like = types.SimpleNamespace(SIGINT=2, SIGTERM=15, SIGBREAK=21, signal=lambda n, h: None)  # SIGHUP 없음
    assert launcher.install_signal_handlers(lambda: None, windows_like) == ["SIGINT", "SIGTERM", "SIGBREAK"]


def test_stop_hint_mentions_dock_and_settings_on_mac() -> None:
    assert "Dock" in launcher.stop_hint("darwin") and "프로그램 종료" in launcher.stop_hint("darwin")
    assert "창을 닫거나" in launcher.stop_hint("win32")


def test_instance_lock_uses_flock_on_non_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """fcntl.flock(LOCK_EX | LOCK_NB) 분기: 이미 잠겨 있으면(BlockingIOError) 실패, 아니면 성공. 가짜 fcntl 로 어느 운영체제에서든 확인한다."""
    held: set[str] = set()
    seen: list[tuple[int, int]] = []

    def flock(fd: int, op: int) -> None:
        seen.append((fd, op))
        key = "lock"
        if op & fake.LOCK_UN:
            held.discard(key)
            return
        if key in held:
            raise BlockingIOError(11, "Resource temporarily unavailable")
        held.add(key)

    fake = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=flock)
    monkeypatch.setitem(sys.modules, "fcntl", fake)
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    first, second = launcher.InstanceLock(tmp_path), launcher.InstanceLock(tmp_path)
    assert first.acquire() and not second.acquire()
    assert all(op == fake.LOCK_EX | fake.LOCK_NB for _fd, op in seen)
    first.write_info(8791)
    assert second.read_info() == {"pid": os.getpid(), "port": 8791, "host": "127.0.0.1", "version": launcher.__version__}
    first.release()  # 닫으면 운영체제가 잠금을 풀지만, 가짜에서는 직접 풀어 준다
    held.clear()
    assert second.acquire()
    second.release()


# ---------------------------------------------------------------- 렌더 하위 프로세스 종료
class _FakeChild:
    pid = 4321

    def __init__(self) -> None:
        self.killed = False

    def poll(self) -> None:
        return None

    def kill(self) -> None:
        self.killed = True


def test_render_children_are_killed_as_a_process_group_on_posix(monkeypatch: pytest.MonkeyPatch) -> None:
    groups: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: groups.append((pgid, sig)), raising=False)
    monkeypatch.setattr(render_jobs.sys, "platform", "darwin")
    child = _FakeChild()
    with render_jobs._CHILDREN_LOCK:
        render_jobs._CHILDREN.add(child)  # type: ignore[arg-type]
    try:
        assert render_jobs.terminate_render_processes() == 1
    finally:
        with render_jobs._CHILDREN_LOCK:
            render_jobs._CHILDREN.discard(child)  # type: ignore[arg-type]
    assert groups == [(4321, getattr(signal, "SIGKILL", signal.SIGTERM))]  # FFmpeg 까지 한 번에
    assert child.killed is False


def test_process_group_kill_falls_back_to_child_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(_pgid: int, _sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", gone, raising=False)
    child = _FakeChild()
    render_jobs._kill_process_group(child)  # type: ignore[arg-type]
    assert child.killed is True


def test_render_subprocess_starts_its_own_session_on_posix(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    class FakePopen:
        def __init__(self, cmd: list[str], **kw: Any) -> None:
            seen.update(kw)
            raise OSError("stop here")

    monkeypatch.setattr(render_jobs.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(render_jobs.sys, "platform", "darwin")
    a = render_jobs.RenderArgs("p.json", "review", str(tmp_path / "o.mp4"), str(tmp_path), lambda _p: None)
    assert render_jobs._run_blocking(["x"], a, str(tmp_path)).ok is False
    assert seen["start_new_session"] is True and seen["cwd"] == str(tmp_path)
    monkeypatch.setattr(render_jobs.sys, "platform", "win32")
    render_jobs._run_blocking(["x"], a, None)
    assert seen["start_new_session"] is False


# ---------------------------------------------------------------- 글꼴
APPLE_SD_GOTHIC_NEO = [
    ("Apple SD Gothic Neo", "Regular"),
    ("Apple SD Gothic Neo", "Thin"),
    ("Apple SD Gothic Neo", "UltraLight"),
    ("Apple SD Gothic Neo", "Light"),
    ("Apple SD Gothic Neo", "Medium"),
    ("Apple SD Gothic Neo", "SemiBold"),
    ("Apple SD Gothic Neo", "Bold"),
    ("Apple SD Gothic Neo", "ExtraBold"),
    ("Apple SD Gothic Neo", "Heavy"),
]
NOTO_CJK = [
    ("Noto Sans CJK JP", "Regular"),
    ("Noto Sans CJK KR", "Regular"),
    ("Noto Sans CJK SC", "Regular"),
    ("Noto Sans CJK TC", "Regular"),
    ("Noto Sans CJK HK", "Regular"),
]


def fake_face_opener(table: dict[str, list[tuple[str, str]]]) -> Any:
    def open_face(path: str, index: int) -> tuple[str, str]:
        faces = table.get(path)
        if faces is None or index >= len(faces):
            raise OSError("cannot open resource")  # Pillow 는 없는 면 번호에 OSError 를 낸다
        return faces[index]

    return open_face


def test_choose_face_index_picks_regular_and_bold_faces() -> None:
    assert choose_face_index(APPLE_SD_GOTHIC_NEO, False) == 0
    assert choose_face_index(APPLE_SD_GOTHIC_NEO, True) == 6
    shuffled = [APPLE_SD_GOTHIC_NEO[i] for i in (4, 8, 6, 0, 1)]  # 순서가 달라도 이름으로 고른다
    assert choose_face_index(shuffled, False) == 3 and choose_face_index(shuffled, True) == 2
    assert choose_face_index(NOTO_CJK, False) == 1  # 일본어(JP)가 아니라 한글(KR) 면
    assert choose_face_index([("Foo", "Medium"), ("Foo", "SemiBold")], False) == 0  # 보통이 없으면 가장 가까운 굵기
    assert choose_face_index([("Foo", "Medium"), ("Foo", "SemiBold")], True) == 1
    assert choose_face_index([("Foo", "Italic"), ("Foo", "Bold Italic"), ("Foo", "Bold")], True) == 2  # 기울임 제외
    assert choose_face_index([("Foo Bold", "Regular"), ("Foo", "Regular")], True) == 0  # 패밀리 이름에 굵기가 든 경우
    assert choose_face_index([("Foo Bold", "Regular"), ("Foo", "Regular")], False) == 1
    assert choose_face_index([("Foo", "Weird")], True) == 0 and choose_face_index([], True) == 0


def test_ttc_face_index_reads_names_until_index_runs_out() -> None:
    ttc = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
    opener = fake_face_opener({ttc: APPLE_SD_GOTHIC_NEO})
    assert collection_face_names(ttc, opener) == APPLE_SD_GOTHIC_NEO
    assert ttc_face_index(ttc, False, opener) == 0 and ttc_face_index(ttc, True, opener) == 6
    assert ttc_face_index("/x/AppleGothic.ttf", True, opener) == 0  # .ttf 는 열어 보지 않는다
    assert ttc_face_index("/x/missing.ttc", True, opener) == 0  # 열 수 없으면 0


def test_pick_system_font_prefers_apple_sd_gothic_neo_with_bold_face(tmp_path: Path) -> None:
    ttc = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
    present = {ttc, "/System/Library/Fonts/Supplemental/AppleGothic.ttf"}
    opener = fake_face_opener({ttc: APPLE_SD_GOTHIC_NEO})
    assert pick_system_font(False, exists=present.__contains__, open_face=opener) == FontSpec(ttc, 0)
    assert pick_system_font(True, exists=present.__contains__, open_face=opener) == FontSpec(ttc, 6)
    only_gothic = {"/System/Library/Fonts/Supplemental/AppleGothic.ttf"}
    assert pick_system_font(True, exists=only_gothic.__contains__, open_face=opener) == FontSpec("/System/Library/Fonts/Supplemental/AppleGothic.ttf", 0)
    nanum = {str(tmp_path / "Library/Fonts/NanumGothicBold.ttf")}
    assert pick_system_font(True, exists=nanum.__contains__, home=tmp_path) == FontSpec(str(tmp_path / "Library/Fonts/NanumGothicBold.ttf"))  # ~/Library/Fonts
    assert pick_system_font(False, exists=lambda _p: False) is None


def test_windows_system_font_choice_is_unchanged() -> None:
    present = {"C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf", "/System/Library/Fonts/AppleSDGothicNeo.ttc"}
    assert pick_system_font(False, exists=present.__contains__) == FontSpec("C:/Windows/Fonts/malgun.ttf", 0)
    assert pick_system_font(True, exists=present.__contains__) == FontSpec("C:/Windows/Fonts/malgunbd.ttf", 0)
    assert fonts_mod.SYSTEM_FONT_CANDIDATES[400][0] == "C:/Windows/Fonts/malgun.ttf"
    assert fonts_mod.LAST_RESORT_FONTS[:4] == (
        "C:/Windows/Fonts/NotoSansKR-VF.ttf",
        "C:/Windows/Fonts/seguisym.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialuni.ttf",
    )


def test_last_resort_fonts_cover_mac_and_linux_symbols() -> None:
    helvetica = "/System/Library/Fonts/Helvetica.ttc"
    present = {
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Apple Symbols.ttf",
        helvetica,
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    }
    opener = fake_face_opener({helvetica: [("Helvetica", "Regular"), ("Helvetica", "Bold"), ("Helvetica", "Light")]})
    got = last_resort_fonts(True, exists=present.__contains__, open_face=opener)
    assert [f.path for f in got] == [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Apple Symbols.ttf",
        helvetica,
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    assert got[2].index == 1  # 굵은 글씨는 Helvetica.ttc 의 Bold 면


def test_overlay_opens_each_face_with_its_ttc_index(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    opened: list[tuple[str, int, int]] = []

    class FakeFont:
        def getmetrics(self) -> tuple[int, int]:
            return 880, 120

    def fake_truetype(path: str, size: int, index: int = 0) -> FakeFont:
        opened.append((path, size, index))
        return FakeFont()

    monkeypatch.setattr(overlay.ImageFont, "truetype", fake_truetype)
    monkeypatch.setattr(overlay, "pick_system_font", lambda bold: FontSpec("/fake/AppleSDGothicNeo.ttc", 6 if bold else 0))
    monkeypatch.setattr(overlay, "last_resort_fonts", lambda bold: [FontSpec("/fake/Helvetica.ttc", 1 if bold else 0)])
    overlay.font_faces.cache_clear()
    overlay._face.cache_clear()
    try:
        bold = overlay.font_faces("system", True, str(tmp_path))
        regular = overlay.font_faces("system", False, str(tmp_path))
        assert [(f.path, f.index) for f in bold] == [("/fake/AppleSDGothicNeo.ttc", 6), ("/fake/Helvetica.ttc", 1)]
        assert [(f.path, f.index) for f in regular] == [("/fake/AppleSDGothicNeo.ttc", 0), ("/fake/Helvetica.ttc", 0)]
        assert ("/fake/AppleSDGothicNeo.ttc", 1000, 6) in opened
        bold[0].pil(40)
        assert ("/fake/AppleSDGothicNeo.ttc", 40, 6) in opened
    finally:
        overlay.font_faces.cache_clear()
        overlay._face.cache_clear()


@pytest.mark.skipif(not os.path.isfile("C:/Windows/Fonts/msgothic.ttc"), reason="Windows 글꼴 모음(.ttc)이 있을 때만")
def test_real_ttc_faces_can_be_read_with_pillow() -> None:
    names = collection_face_names("C:/Windows/Fonts/msgothic.ttc")
    assert len(names) >= 2 and all(isinstance(a, str) and isinstance(b, str) for a, b in names)
    assert overlay.Face("C:/Windows/Fonts/msgothic.ttc", 1).pil(20).getname()[0] == names[1][0]


# ---------------------------------------------------------------- 시스템 프록시·인증서
SCUTIL_PAC = """<dictionary> {
  ExceptionsList : <array> {
    0 : *.local
    1 : 169.254/16
    2 : intranet.example.com
  }
  FTPPassive : 1
  HTTPEnable : 0
  HTTPSEnable : 1
  HTTPSPort : 8443
  HTTPSProxy : secure-proxy.example.com
  ProxyAutoConfigEnable : 1
  ProxyAutoConfigURLString : http://pac.example.com/proxy.pac
  SOCKSEnable : 0
}
"""
SCUTIL_STATIC = """<dictionary> {
  ExcludeSimpleHostnames : 1
  ExceptionsList : <array> {
    0 : *.corp.example
    1 : 10.0/8
  }
  HTTPEnable : 1
  HTTPPort : 8080
  HTTPProxy : proxy.example.com
  HTTPSEnable : 1
  HTTPSPort : 8443
  HTTPSProxy : secure-proxy.example.com
  ProxyAutoConfigEnable : 0
  ProxyAutoConfigURLString : http://old.example.com/proxy.pac
}
"""


def test_parse_scutil_proxy_pac_and_static() -> None:
    pac = parse_scutil_proxy(SCUTIL_PAC)
    assert pac.pac_url == "http://pac.example.com/proxy.pac"
    assert pac.https == "http://secure-proxy.example.com:8443" and pac.http is None  # HTTPEnable : 0
    assert pac.exceptions == ("*.local", "169.254/16", "intranet.example.com") and pac.exclude_simple is False
    static = parse_scutil_proxy(SCUTIL_STATIC)
    assert static.pac_url is None  # 꺼진 PAC 는 쓰지 않는다
    assert static.http == "http://proxy.example.com:8080" and static.https == "http://secure-proxy.example.com:8443"
    assert static.exclude_simple is True and static.exceptions == ("*.corp.example", "10.0/8")
    assert not parse_scutil_proxy("").any and not parse_scutil_proxy("<dictionary> {\n  ExceptionsList : <array> {\n  }\n}\n").any
    assert parse_scutil_proxy("  HTTPSEnable : 1\n  HTTPSProxy : p.example.com\n").https == "http://p.example.com"  # 포트가 없으면 생략


def test_macos_bypass_rules() -> None:
    s = parse_scutil_proxy(SCUTIL_STATIC)
    assert macos_bypass("printer", s) is True  # 단순 호스트 이름
    assert macos_bypass("wiki.corp.example", s) is True and macos_bypass("corp.example", s) is True
    assert macos_bypass("10.20.30.40", s) is True and macos_bypass("11.0.0.1", s) is False  # 10.0/8
    assert macos_bypass("api.openai.com", s) is False
    assert macos_bypass("169.254.1.1", MacProxySettings(exceptions=("169.254/16",))) is True
    assert macos_bypass("a.local", MacProxySettings(exceptions=("*.local",))) is True


def test_read_macos_proxy_uses_scutil_and_ignores_failures() -> None:
    calls: list[list[str]] = []

    def ok(argv: list[str], **_k: Any) -> Any:
        calls.append(argv)
        return types.SimpleNamespace(returncode=0, stdout=SCUTIL_STATIC.encode("utf-8"))

    assert read_macos_proxy(ok).http == "http://proxy.example.com:8080" and calls == [["/usr/sbin/scutil", "--proxy"]]
    assert not read_macos_proxy(lambda *_a, **_k: types.SimpleNamespace(returncode=1, stdout=b"")).any

    def missing(*_a: Any, **_k: Any) -> Any:
        raise FileNotFoundError

    assert not read_macos_proxy(missing).any

    def hang(*_a: Any, **_k: Any) -> Any:
        raise subprocess.TimeoutExpired("scutil", 5)

    assert not read_macos_proxy(hang).any


def _mac_network(monkeypatch: pytest.MonkeyPatch, settings: MacProxySettings, env: dict[str, str] | None = None) -> network.AiNetwork:
    monkeypatch.setattr(network.sys, "platform", "darwin")
    monkeypatch.setattr(network, "read_macos_proxy", lambda: settings)
    return network.AiNetwork(env or {}, system_proxy=True)


async def test_network_uses_macos_system_pac(monkeypatch: pytest.MonkeyPatch) -> None:
    net = _mac_network(monkeypatch, parse_scutil_proxy(SCUTIL_PAC))
    assert net.mode == "pac" and net._pac_source == "http://pac.example.com/proxy.pac"
    await net.aclose()


async def test_network_uses_macos_static_proxy_with_exceptions(monkeypatch: pytest.MonkeyPatch) -> None:
    net = _mac_network(monkeypatch, parse_scutil_proxy(SCUTIL_STATIC))
    try:
        assert net.mode == "proxy"
        via = await net.choices("https://api.openai.com/v1/audio/speech")
        assert [(c.kind, c.url) for c in via] == [("PROXY", "http://secure-proxy.example.com:8443")]
        plain = await net.choices("http://example.com/")
        assert [(c.kind, c.url) for c in plain] == [("PROXY", "http://proxy.example.com:8080")]
        assert [c.kind for c in await net.choices("https://wiki.corp.example/")] == ["DIRECT"]  # 예외 목록
        assert [c.kind for c in await net.choices("http://127.0.0.1:8787/")] == ["DIRECT"]  # 루프백은 항상 직접
    finally:
        await net.aclose()


async def test_network_env_proxy_beats_macos_system_and_flag_off_skips_scutil(monkeypatch: pytest.MonkeyPatch) -> None:
    net = _mac_network(monkeypatch, parse_scutil_proxy(SCUTIL_STATIC), {"AI_PROXY_URL": "http://env-proxy.example.com:3128"})
    assert [c.url for c in await net.choices("https://api.openai.com/")] == ["http://env-proxy.example.com:3128"]
    await net.aclose()

    def unexpected() -> MacProxySettings:
        raise AssertionError("system_proxy=False 이면 scutil 을 읽지 않는다")

    monkeypatch.setattr(network, "read_macos_proxy", unexpected)
    off = network.AiNetwork({}, system_proxy=False)
    assert off.mode == "direct"
    await off.aclose()


def test_make_ssl_context_uses_truststore_on_every_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """키체인(macOS)·Windows 저장소는 truststore 가 운영체제별로 고른다. 코드는 운영체제로 갈라지지 않는다."""
    monkeypatch.setattr(network.sys, "platform", "darwin")
    assert isinstance(network.make_ssl_context({}), truststore.SSLContext)
    monkeypatch.setattr(network.sys, "platform", "win32")
    assert isinstance(network.make_ssl_context({}), truststore.SSLContext)
