"""설치판 런처 시험: 데이터 폴더·.env·빈 포트·한 번에 하나만 실행·하위 프로세스 실행 규칙·종료 처리."""

from __future__ import annotations

import http.server
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from realestate import __main__ as entry
from realestate import launcher
from realestate.paths import default_user_data_dir
from realestate.server import render_jobs
from realestate.server.render_jobs import RenderArgs, default_render_command
from realestate.server.vault import load_app_secret

ROOT = Path(__file__).resolve().parent.parent


def _user_dirs_env(tmp_path: Path) -> dict[str, str]:
    """사용자 데이터 폴더가 어느 운영체제에서든 tmp_path 안으로 가도록 하는 환경 변수 (Windows APPDATA, macOS/Linux HOME·XDG_DATA_HOME)"""
    home = tmp_path / "home"
    return {"APPDATA": str(tmp_path / "AppData"), "HOME": str(home), "USERPROFILE": str(home), "XDG_DATA_HOME": str(tmp_path / "xdg")}


def _isolate_user_dirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for k, v in _user_dirs_env(tmp_path).items():
        monkeypatch.setenv(k, v)
    from realestate import paths

    return paths.default_user_data_dir().resolve()


# ---------------------------------------------------------------- 데이터 폴더
def test_installed_mode_uses_user_data_dir_and_loads_env_from_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    expected = _isolate_user_dirs(monkeypatch, tmp_path)
    cwd = tmp_path / "somewhere"
    cwd.mkdir()
    (cwd / ".env").write_text("FROM_CWD=1\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "is_installed", lambda: True)
    env: dict[str, str] = {}
    dd = launcher.prepare_environment(env, cwd=cwd)
    assert dd == expected and dd.is_dir() and tmp_path.resolve() in dd.parents
    assert env["REALESTATE_DATA_DIR"] == str(dd)
    assert env["NICEGUI_STORAGE_PATH"] == str(dd / ".nicegui")  # 현재 폴더(Finder 실행은 /)가 아니라 데이터 폴더에 둔다
    assert "FROM_CWD" not in env  # 설치판은 현재 폴더의 .env 를 읽지 않는다
    (dd / ".env").write_text("UPDATE_URL=https://example.test/v.json\nPORT=9123\n", encoding="utf-8")
    env2: dict[str, str] = {}
    assert launcher.prepare_environment(env2, cwd=cwd) == dd
    assert env2["UPDATE_URL"] == "https://example.test/v.json" and env2["PORT"] == "9123"
    # 사용자가 지정한 폴더가 있으면 그대로 쓴다
    custom = tmp_path / "custom"
    assert launcher.prepare_environment({"REALESTATE_DATA_DIR": str(custom)}) == custom.resolve()


def test_dev_mode_keeps_local_data_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "is_installed", lambda: False)
    monkeypatch.setattr(launcher, "ROOT", tmp_path / "repo")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / ".env").write_text("HELLO=world\n", encoding="utf-8")
    env: dict[str, str] = {}
    dd = launcher.prepare_environment(env, cwd=cwd)
    assert dd == (tmp_path / "repo" / "data").resolve() and env["HELLO"] == "world"


def test_installed_flag_from_env_and_frozen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from realestate import paths

    monkeypatch.delenv("REALESTATE_INSTALLED", raising=False)
    assert not paths.is_installed()
    monkeypatch.setenv("REALESTATE_INSTALLED", "1")
    assert paths.is_installed()
    monkeypatch.delenv("REALESTATE_INSTALLED")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert paths.is_installed()
    expected = _isolate_user_dirs(monkeypatch, tmp_path)
    monkeypatch.delenv("REALESTATE_DATA_DIR", raising=False)
    assert paths.data_dir() == expected  # prepare_environment 를 거치지 않는 하위 프로세스도 같은 폴더


def test_app_secret_is_created_in_user_data_dir(tmp_path: Path) -> None:
    dd = tmp_path / "real-estate"
    secret = load_app_secret(dd, {})
    assert len(secret) >= 32 and (dd / ".dev-app-secret").is_file()
    assert load_app_secret(dd, {}) == secret


# ---------------------------------------------------------------- 포트·한 번에 하나
def test_find_free_port_skips_busy_ports() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        busy = s.getsockname()[1]
        s.listen()
        assert not launcher.port_is_free(busy)
        got = launcher.find_free_port(busy)
        assert got != busy and got > busy and launcher.port_is_free(got)


def test_instance_lock_is_exclusive_and_releases(tmp_path: Path) -> None:
    first, second = launcher.InstanceLock(tmp_path), launcher.InstanceLock(tmp_path)
    assert first.acquire()
    first.write_info(8800)
    assert not second.acquire()
    assert second.read_info() and second.read_info()["port"] == 8800  # type: ignore[index]
    first.release()
    assert first.read_info() is None
    assert second.acquire()
    second.release()


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps({"ok": self.path == "/api/health"}).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a: Any) -> None:
        pass


def test_second_launch_opens_browser_to_running_instance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        owner = launcher.InstanceLock(tmp_path)
        assert owner.acquire()
        owner.write_info(port)
        opened: list[str] = []
        monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url) or True)
        said: list[str] = []
        guest = launcher.InstanceLock(tmp_path)
        assert not guest.acquire()
        assert launcher.attach_existing(guest, open_browser=True, wait=3, out=said.append) == 0
        assert opened == [f"http://127.0.0.1:{port}"] and "이미 실행 중" in said[0]
        opened.clear()
        assert launcher.attach_existing(guest, open_browser=False, wait=3, out=said.append) == 0 and opened == []
        owner.release()
    finally:
        server.shutdown()


def test_attach_existing_gives_up_when_unresponsive(tmp_path: Path) -> None:
    said: list[str] = []
    assert launcher.attach_existing(launcher.InstanceLock(tmp_path), open_browser=False, wait=0.4, out=said.append) == 1
    assert "응답이 없습니다" in said[0]


def test_request_shutdown_calls_registered_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    assert launcher.request_shutdown() is False
    called = threading.Event()
    monkeypatch.setattr(launcher, "SHUTDOWN_DELAY", 0.01)
    launcher.set_shutdown_hook(called.set)
    try:
        assert launcher.request_shutdown() is True
        assert called.wait(2)
    finally:
        launcher.set_shutdown_hook(None)


# ---------------------------------------------------------------- 하위 프로세스
def _args(tmp_path: Path, progress: list[float] | None = None) -> RenderArgs:
    return RenderArgs("p.json", "review", str(tmp_path / "out.mp4"), str(tmp_path), (progress if progress is not None else []).append)


def test_render_command_uses_run_module_when_frozen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    a = _args(tmp_path)
    assert default_render_command(a)[:3] == [sys.executable, "-m", "realestate.cli.render"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    cmd = default_render_command(a)
    assert cmd[:3] == [sys.executable, "--run-module", "realestate.cli.render"]
    assert cmd[3:7] == ["--project", "p.json", "--mode", "review"]


def test_run_module_only_runs_cli_modules(capsys: pytest.CaptureFixture[str]) -> None:
    assert entry.main(["--run-module", "os"]) == 2
    assert entry.main(["--run-module", "realestate.server.main"]) == 2
    assert entry.main(["--run-module"]) == 2
    assert entry.main(["--run-module", "realestate.cli.render"]) == 1  # 인자 없이 실행하면 사용법을 알리고 1
    assert "사용법" in capsys.readouterr().err


def test_terminate_render_processes_stops_running_child(tmp_path: Path) -> None:
    code = "import time;print('렌더링 10%', flush=True);time.sleep(60)"
    progress: list[float] = []
    result: list[Any] = []
    a = _args(tmp_path, progress)
    t = threading.Thread(target=lambda: result.append(render_jobs._run_blocking([sys.executable, "-c", code], a, None)))
    t.start()
    deadline = time.monotonic() + 20
    while not progress and time.monotonic() < deadline:
        time.sleep(0.05)
    assert progress
    assert render_jobs.terminate_render_processes() == 1
    t.join(15)
    assert not t.is_alive() and result[0].ok is False


def test_stop_new_blocks_later_renders(tmp_path: Path) -> None:
    try:
        render_jobs.terminate_render_processes(stop_new=True)
        r = render_jobs._run_blocking([sys.executable, "-c", "print(1)"], _args(tmp_path), None)
        assert r.ok is False and "종료" in r.message
    finally:
        render_jobs._STOPPING.clear()


# ---------------------------------------------------------------- 실제 실행
def _http(port: int, method: str, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a: Any, **k: Any) -> None:
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=headers or {}, data=b"{}" if method == "POST" else None)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def _check_open_without_login_and_cross_origin_blocked(port: int) -> None:
    status, headers, _ = _http(port, "GET", "/")
    assert status == 303 and headers["location"] == "/listings"
    status, headers, body = _http(port, "GET", "/listings")
    assert status == 200 and "set-cookie" not in headers and "로그인" not in body.decode("utf-8")
    assert _http(port, "GET", "/api/projects")[0] == 200  # 쿠키 없이 같은 출처 로컬 요청
    same = {"x-requested-with": "fetch", "origin": f"http://127.0.0.1:{port}"}
    assert _http(port, "POST", "/api/projects", same)[0] == 201
    evil = {"x-requested-with": "fetch", "origin": "http://evil.example"}
    assert _http(port, "POST", "/api/projects", evil)[0] == 403
    assert _http(port, "GET", "/api/projects", {"host": "evil.example"})[0] == 403
    assert _http(port, "GET", "/login")[0] == 404


def test_bind_host_is_loopback_unless_explicitly_overridden() -> None:
    assert launcher.bind_host({}) == "127.0.0.1"
    assert launcher.bind_host({"HOST": "  "}) == "127.0.0.1"
    for ok in ("127.0.0.1", "localhost", "::1"):
        assert launcher.bind_host({"HOST": ok}) == ok
    for bad in ("0.0.0.0", "::", "192.168.0.5", "my-pc.local"):
        with pytest.raises(ValueError, match="로그인이 없어"):
            launcher.bind_host({"HOST": bad})
        assert launcher.bind_host({"HOST": bad, "ALLOW_NON_LOOPBACK_HOST": "1"}) == bad
    with pytest.raises(ValueError):
        launcher.bind_host({"HOST": "0.0.0.0", "ALLOW_NON_LOOPBACK_HOST": "0"})


def test_launch_refuses_non_loopback_host_without_override(tmp_path: Path) -> None:
    env = {**os.environ, **_user_dirs_env(tmp_path), "REALESTATE_INSTALLED": "1", "HOST": "0.0.0.0", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    for k in ("REALESTATE_DATA_DIR", "DATA_DIR", "ALLOW_NON_LOOPBACK_HOST"):
        env.pop(k, None)
    r = subprocess.run(
        [sys.executable, "-m", "realestate", "--no-browser"], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False
    )
    assert r.returncode == 1 and "설정 오류" in r.stderr and "HOST=0.0.0.0" in r.stderr


def test_real_launch_second_instance_and_graceful_stop(tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {
        **os.environ,
        **_user_dirs_env(tmp_path),
        "REALESTATE_INSTALLED": "1",
        "PORT": str(port),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }
    for k in ("REALESTATE_DATA_DIR", "DATA_DIR", "APP_SECRET", "HOST", "ALLOW_NON_LOOPBACK_HOST", "UPDATE_URL", "REALESTATE_LOG"):
        env.pop(k, None)
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    first = subprocess.Popen(
        [sys.executable, "-m", "realestate", "--no-browser"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        creationflags=flags,
    )
    try:
        assert launcher.wait_for_health(port, timeout=60), "서버가 시작되지 않았습니다"
        data = default_user_data_dir(environ=env, home=tmp_path / "home")
        assert (data / "app.db").is_file() and (data / ".dev-app-secret").is_file()
        assert json.loads((data / "instance.json").read_text(encoding="utf-8"))["port"] == port
        _check_open_without_login_and_cross_origin_blocked(port)
        second = subprocess.run(
            [sys.executable, "-m", "realestate", "--no-browser"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        assert second.returncode == 0 and "이미 실행 중" in second.stdout and f"127.0.0.1:{port}" in second.stdout
        first.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
        out, _ = first.communicate(timeout=30)
        assert "종료했습니다" in out
        assert not (data / "instance.json").exists()
    finally:
        if first.poll() is None:
            first.kill()
            first.communicate()
