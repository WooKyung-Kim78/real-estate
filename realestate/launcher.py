"""설치판 실행기: `python -m realestate` / RealEstateShorts.exe (Windows) / RealEstateShorts.app (macOS).

- 사용자 데이터 폴더: 묶은 실행 파일(sys.frozen) 또는 REALESTATE_INSTALLED=1 이면 운영체제별 사용자 데이터 폴더(paths.default_user_data_dir:
  Windows %APPDATA%\\real-estate, macOS ~/Library/Application Support/real-estate, Linux ~/.local/share/real-estate).
  그 폴더의 .env 를 읽는다. 개발 중에는 ./data 와 ./.env.
- 127.0.0.1 의 빈 포트(기본 8787, 사용 중이면 다음 빈 포트)에서 서버를 시작하고, /api/health 가 답하면 기본 브라우저를 연다(--no-browser 로 끈다).
  로그인이 없으므로 루프백이 아닌 HOST 는 ALLOW_NON_LOOPBACK_HOST=1 이 없으면 거부한다(bind_host).
- 한 PC(사용자 폴더)에서 하나만 실행한다: 데이터 폴더의 app.lock 을 잠그고 instance.json 에 포트를 적는다.
  이미 실행 중이면 새로 시작하지 않고 실행 중인 주소로 브라우저만 연다.
- Ctrl+C·콘솔 창 닫기(Windows)·터미널 닫기(SIGHUP)·종료 신호(SIGTERM)에는 실행 중인 렌더를 멈추고 차분히 종료한다.
- 터미널이 없는 실행(묶은 앱을 Finder 에서 연 경우 등)은 출력을 로그 파일로 보낸다: macOS ~/Library/Logs/real-estate/real-estate.log,
  그 밖에는 데이터 폴더의 real-estate.log. 환경 변수 REALESTATE_LOG=stdout 이면 항상 콘솔에, file 이면 항상 파일에 쓴다.

이 모듈은 가져올 때 표준 라이브러리만 쓴다 (서버 모듈은 실행할 때 불러온다).
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from realestate.paths import ROOT, default_user_data_dir, is_installed, log_dir
from realestate.version import __version__

APP_TITLE = "부동산 매물 쇼츠 제작기"
DEFAULT_PORT = 8787
PORT_SCAN = 50
LOCK_FILE = "app.lock"
INFO_FILE = "instance.json"
LOG_FILE = "real-estate.log"
MAX_LOG_BYTES = 5 * 1024 * 1024
LOOPBACK_BIND_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

SHUTDOWN_DELAY = 1.5
_shutdown_hook: Callable[[], None] | None = None
_log_path: Path | None = None


# ---------------------------------------------------------------- 종료 요청
def set_shutdown_hook(hook: Callable[[], None] | None) -> None:
    global _shutdown_hook
    _shutdown_hook = hook


def can_shutdown() -> bool:
    """런처가 서버를 돌리고 있어 request_shutdown 으로 끝낼 수 있는가"""
    return _shutdown_hook is not None


def request_shutdown() -> bool:
    """실행 중인 서버에 종료를 요청한다 (업데이트 설치 프로그램이 파일을 바꿀 수 있게). 런처가 서버를 돌리고 있지 않으면 False."""
    hook = _shutdown_hook
    if hook is None:
        return False
    timer = threading.Timer(SHUTDOWN_DELAY, hook)  # 화면이 안내 메시지를 보여줄 시간을 준다
    timer.daemon = True
    timer.start()
    return True


# ---------------------------------------------------------------- 환경
def prepare_environment(environ: MutableMapping[str, str] | None = None, cwd: Path | None = None) -> Path:
    """사용자 데이터 폴더를 정하고 만들며 .env 를 읽는다. REALESTATE_DATA_DIR 를 채워 돌려준다."""
    from realestate.server.main import load_dotenv

    env = os.environ if environ is None else environ
    installed = is_installed()
    if installed and not env.get("REALESTATE_DATA_DIR") and not env.get("DATA_DIR"):
        env["REALESTATE_DATA_DIR"] = str(default_user_data_dir())
    if installed:
        base = Path(env.get("DATA_DIR") or env["REALESTATE_DATA_DIR"])
        base.mkdir(parents=True, exist_ok=True)
        candidates = [base / ".env"]
    else:
        candidates = [(cwd or Path.cwd()) / ".env", ROOT / ".env"]
    for c in candidates:
        if load_dotenv(c, env):
            break
    chosen = env.get("DATA_DIR") or env.get("REALESTATE_DATA_DIR") or str(ROOT / "data")
    dd = Path(chosen).resolve()
    dd.mkdir(parents=True, exist_ok=True)
    env["REALESTATE_DATA_DIR"] = str(dd)
    if installed:
        # 묶은 앱은 현재 폴더가 읽기 전용(macOS Finder 실행은 /)일 수 있어 NiceGUI 의 저장 폴더도 데이터 폴더 안에 둔다
        env.setdefault("NICEGUI_STORAGE_PATH", str(dd / ".nicegui"))
    return dd


# ---------------------------------------------------------------- 로그 파일 (터미널 없이 실행될 때)
def should_log_to_file(env: Mapping[str, str | None] | None = None, *, frozen: bool | None = None, stdout: Any = ...) -> bool:
    """출력을 로그 파일로 보낼 것인가. REALESTATE_LOG=stdout|file 로 강제할 수 있고, 기본은 묶은 앱이 터미널 없이 실행된 경우다."""
    e = os.environ if env is None else env
    mode = (e.get("REALESTATE_LOG") or "").strip().lower()
    if mode == "stdout":
        return False
    if mode == "file":
        return True
    is_frozen_app = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    stream = sys.stdout if stdout is ... else stdout
    try:
        tty = stream is not None and stream.isatty()
    except (ValueError, OSError):
        tty = False
    return (is_frozen_app or stream is None) and not tty


def log_file_path(data_dir: Path, platform: str | None = None, home: Path | None = None) -> Path:
    return log_dir(platform, data_dir, home) / LOG_FILE


def redirect_output_to_log(path: Path) -> Path | None:
    """표준 출력·오류(와 같은 파일 기술자를 쓰는 하위 출력)를 로그 파일에 덧붙인다. 파일을 열 수 없으면 None (출력은 그대로 둔다)."""
    global _log_path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
            os.replace(path, path.with_name(path.name + ".1"))
        fh = path.open("a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return None
    fh.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} {APP_TITLE} {__version__} 시작 (pid {os.getpid()}) ===\n")
    with contextlib.suppress(OSError, ValueError):
        os.dup2(fh.fileno(), 1)
        os.dup2(fh.fileno(), 2)
    sys.stdout = sys.stderr = fh
    _log_path = path
    return path


def _applescript_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def notify_failure(message: str, *, run: Callable[..., Any] = subprocess.run, platform: str | None = None) -> bool:
    """터미널이 없는 macOS 실행(Finder)에서는 오류가 로그에만 남아 사용자가 모르므로 대화상자로도 알린다. 알렸으면 True."""
    if (platform or sys.platform) != "darwin" or _log_path is None:
        return False
    body = f"{message}\n\n자세한 내용: {_log_path}"
    script = "display dialog " + _applescript_quote(body) + " with title " + _applescript_quote(APP_TITLE)
    script += ' buttons {"확인"} default button 1 with icon caution'
    try:
        run(["/usr/bin/osascript", "-e", script], check=False, timeout=600, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def open_url(url: str, *, run: Callable[..., Any] = subprocess.run, platform: str | None = None) -> bool:
    """기본 브라우저로 주소를 연다. macOS 에서 webbrowser 가 실패하면 /usr/bin/open 을 쓴다."""
    with contextlib.suppress(Exception):
        if webbrowser.open(url):
            return True
    if (platform or sys.platform) == "darwin":
        try:
            return int(run(["/usr/bin/open", url], check=False, timeout=15, capture_output=True).returncode) == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


def find_free_port(start: int = DEFAULT_PORT, host: str = "127.0.0.1", tries: int = PORT_SCAN) -> int:
    for p in range(start, min(start + tries, 65536)):
        if port_is_free(p, host):
            return p
    raise OSError(f"{start} 번부터 {tries}개 포트가 모두 사용 중입니다")


def health_ok(port: int, host: str = "127.0.0.1", timeout: float = 1.5) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 이 PC 안의 주소는 프록시를 거치지 않는다
    try:
        with opener.open(f"http://{host}:{port}/api/health", timeout=timeout) as r:
            return r.status == 200 and bool(json.loads(r.read(1000)).get("ok"))
    except (OSError, ValueError):
        return False


def wait_for_health(port: int, host: str = "127.0.0.1", timeout: float = 30.0, interval: float = 0.25) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if health_ok(port, host):
            return True
        time.sleep(interval)
    return False


# ---------------------------------------------------------------- 한 번에 하나만 실행
class InstanceLock:
    """데이터 폴더의 app.lock 을 운영체제 파일 잠금으로 잡는다 (프로세스가 죽으면 저절로 풀린다). 포트는 instance.json 에 적는다."""

    def __init__(self, data_dir: Path) -> None:
        self.lock_path = data_dir / LOCK_FILE
        self.info_path = data_dir / INFO_FILE
        self._fh: IO[bytes] | None = None

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = self.lock_path.open("a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def write_info(self, port: int, host: str = "127.0.0.1") -> None:
        self.info_path.write_text(json.dumps({"pid": os.getpid(), "port": port, "host": host, "version": __version__}), encoding="utf-8")

    def read_info(self) -> dict[str, Any] | None:
        try:
            d = json.loads(self.info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) and isinstance(d.get("port"), int) else None

    def release(self) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        with contextlib.suppress(OSError):
            self.info_path.unlink()
        with contextlib.suppress(OSError):
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        fh.close()


def attach_existing(lock: InstanceLock, *, open_browser: bool, wait: float = 15.0, out: Callable[[str], None] = print) -> int:
    """이미 실행 중인 프로그램을 찾아 그 주소로 브라우저만 연다."""
    deadline = time.monotonic() + wait
    while True:
        info = lock.read_info()
        if info and health_ok(info["port"], info.get("host") or "127.0.0.1"):
            url = f"http://127.0.0.1:{info['port']}"
            out(f"{APP_TITLE} 이(가) 이미 실행 중입니다. {url} 을(를) 엽니다.")
            if open_browser:
                open_url(url)
            return 0
        if time.monotonic() >= deadline:
            out(
                "이미 실행 중인 프로그램이 있지만 응답이 없습니다. 잠시 뒤 다시 시도하거나, "
                + ("활동 상태 보기에서" if sys.platform == "darwin" else "작업 관리자에서")
                + " RealEstateShorts 를 끝낸 뒤 다시 실행하세요."
            )
            return 1
        time.sleep(0.3)


# ---------------------------------------------------------------- 콘솔 창 닫기
def install_console_close_handler(on_close: Callable[[], None], done: threading.Event, grace: float = 4.0) -> object | None:
    """Windows 콘솔 창 닫기·로그오프·종료 신호에 on_close 를 부르고 정리가 끝날 때까지(최대 grace 초) 기다린다. Ctrl+C 는 건드리지 않는다."""
    if sys.platform != "win32":
        return None
    import ctypes

    routine = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def handler(ctrl_type: int) -> int:
        if ctrl_type in (2, 5, 6):  # CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT
            on_close()
            done.wait(grace)
            return 1
        return 0

    callback = routine(handler)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(callback, True)  # type: ignore[attr-defined]
    return callback  # 참조를 유지해야 한다


# ---------------------------------------------------------------- 실행
def _parse_args(argv: list[str]) -> tuple[bool, int | None]:
    no_browser = os.environ.get("REALESTATE_NO_BROWSER") == "1"
    port: int | None = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--no-browser":
            no_browser = True
        elif a in ("--version", "-V"):
            print(f"{APP_TITLE} {__version__}")
            raise SystemExit(0)
        elif a == "--port" and i + 1 < len(argv) and argv[i + 1].isdigit():
            port = int(argv[i + 1])
            i += 1
        elif a in ("-h", "--help"):
            print(f"사용법: RealEstateShorts [--no-browser] [--port 번호] [--version]\n  {APP_TITLE} 을(를) 시작하고 브라우저를 엽니다.")
            raise SystemExit(0)
        else:
            print(f"알 수 없는 옵션입니다: {a}  (--help 참고)", file=sys.stderr)
            raise SystemExit(2)
        i += 1
    return no_browser, port


def _pause_if_console() -> None:
    """묶은 실행 파일을 더블클릭해 연 콘솔 창이 오류 메시지를 읽기 전에 사라지지 않게 한다."""
    if getattr(sys, "frozen", False) and sys.stdin is not None and sys.stdin.isatty():
        with contextlib.suppress(EOFError, OSError):
            input("\nEnter 키를 누르면 창이 닫힙니다...")


def _start_browser_thread(port: int) -> None:
    def work() -> None:
        url = f"http://127.0.0.1:{port}"
        if wait_for_health(port):
            if not open_url(url):
                print(f"브라우저를 열지 못했습니다. 브라우저에서 {url} 을(를) 직접 여세요.", flush=True)
        else:
            print(f"서버가 아직 응답하지 않습니다. 잠시 뒤 브라우저에서 {url} 을(를) 직접 여세요.", flush=True)

    threading.Thread(target=work, name="open-browser", daemon=True).start()


def install_signal_handlers(handler: Callable[[], None], sig: Any = signal) -> list[str]:
    """종료 신호(Ctrl+C·종료·터미널 닫기)에 handler 를 건다. SIGBREAK 는 Windows 에만, SIGHUP 은 Windows 에 없으므로 이름이 없으면 건너뛴다.
    건 신호 이름 목록을 돌려준다."""
    installed: list[str] = []
    for name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
        number = getattr(sig, name, None)
        if number is not None:
            sig.signal(number, lambda *_: handler())
            installed.append(name)
    return installed


def stop_hint(platform: str | None = None) -> str:
    if (platform or sys.platform) == "darwin":
        return "종료: 터미널에서 Ctrl+C, 또는 Dock 의 앱 아이콘 → 종료, 또는 설정 화면의 ‘프로그램 종료’ (렌더 중이면 중단됩니다)."
    return "이 창을 닫거나 Ctrl+C 를 누르면 프로그램이 종료됩니다 (렌더 중이면 중단됩니다)."


def _console_log(message: str) -> None:
    print(message, flush=True)


def bind_host(env: Mapping[str, str | None] | None = None) -> str:
    """서버가 바인딩할 주소. 기본은 127.0.0.1(이 PC 에서만 접속). 로그인이 없으므로 루프백이 아닌 HOST 는
    ALLOW_NON_LOOPBACK_HOST=1 을 함께 줄 때만 받아들인다(같은 네트워크의 누구나 모든 기능을 쓰게 되므로 권하지 않는다)."""
    e = os.environ if env is None else env
    host = (e.get("HOST") or "").strip() or "127.0.0.1"
    if host.lower() in LOOPBACK_BIND_HOSTS or e.get("ALLOW_NON_LOOPBACK_HOST") == "1":
        return host
    raise ValueError(
        f"HOST={host} 는 이 PC 밖에서도 접속할 수 있는 주소입니다. 이 앱에는 로그인이 없어 접속하는 누구나 모든 매물과 설정(저장된 API 키의 사용 포함)을 "
        "쓸 수 있으므로 시작하지 않습니다. HOST 를 지우거나 127.0.0.1 로 하세요. 위험을 알고도 열려면 ALLOW_NON_LOOPBACK_HOST=1 을 함께 설정합니다."
    )


def serve(no_browser: bool, port_arg: int | None, data_dir: Path, lock: InstanceLock) -> int:
    import uvicorn

    from realestate.server.main import build_app
    from realestate.server.render_jobs import terminate_render_processes

    class _Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self) -> Iterator[None]:
            yield  # 종료 신호는 아래에서 직접 처리한다

    start = port_arg or int(os.environ.get("PORT") or DEFAULT_PORT)
    try:
        host = bind_host()
    except ValueError as e:
        print(f"설정 오류: {e}", file=sys.stderr)
        return 1
    try:
        port = find_free_port(start, host)
    except OSError as e:
        print(f"서버를 시작할 수 없습니다: {e}", file=sys.stderr)
        return 1
    if port != start:
        print(f"{start} 번 포트가 사용 중이어서 {port} 번 포트를 사용합니다.")
    os.environ["PORT"] = str(port)

    try:
        built = build_app(dotenv_paths=[], log=_console_log)  # .env 는 prepare_environment 가 이미 읽었다
    except Exception as e:  # noqa: BLE001 - 설정 오류를 한글로 안내하고 끝낸다
        from realestate.server.vault import SecretConfigError

        if isinstance(e, SecretConfigError | ValueError):
            print(f"설정 오류: {e}", file=sys.stderr)
        else:
            print(f"시작하지 못했습니다: {type(e).__name__}: {e}", file=sys.stderr)
            traceback.print_exc()
        return 1
    ctx = built.ctx
    server = _Server(uvicorn.Config(built.app, host=host, port=port, log_level="warning", timeout_graceful_shutdown=5))
    done = threading.Event()
    stopping = threading.Event()

    def stop() -> None:
        """종료를 시작한다: 실행 중인 렌더부터 멈춰 종료가 렌더를 기다리지 않게 한다."""
        if stopping.is_set():
            return
        stopping.set()
        server.should_exit = True
        n = terminate_render_processes(stop_new=True)
        if n:
            print(f"실행 중이던 렌더 {n}건을 중단했습니다.", flush=True)

    # uvicorn 은 종료 신호를 처리한 뒤 신호를 다시 일으켜 프로세스를 끝내 버리므로(정리 코드가 실행되지 않는다) 직접 처리한다
    install_signal_handlers(stop)
    set_shutdown_hook(stop)
    _handler = install_console_close_handler(stop, done)
    lock.write_info(port, host)
    url = f"http://127.0.0.1:{port}"
    print(f"\n{APP_TITLE} {__version__}")
    print(f"  주소: {url}")
    print(f"  데이터 폴더: {data_dir}")
    if _log_path is not None:
        print(f"  로그 파일: {_log_path}")
    if ctx.updates.enabled:
        print(f"  업데이트 확인: {ctx.updates.url}")
    print(f"  {stop_hint()}\n", flush=True)
    if not no_browser:
        _start_browser_thread(port)
    code = 0
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    except Exception as e:  # noqa: BLE001
        print(f"서버가 멈췄습니다: {type(e).__name__}: {e}", file=sys.stderr)
        code = 1
    finally:
        print("종료하는 중입니다...", flush=True)
        stop()
        ctx.close()
        lock.release()
        set_shutdown_hook(None)
        done.set()
    print("종료했습니다.", flush=True)
    return code


def main(argv: list[str] | None = None) -> int:
    from realestate.cli._args import use_utf8_streams

    use_utf8_streams()
    no_browser, port_arg = _parse_args(list(sys.argv[1:] if argv is None else argv))
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            import ctypes

            ctypes.windll.kernel32.SetConsoleTitleW(APP_TITLE)  # type: ignore[attr-defined]
    try:
        data_dir = prepare_environment()
    except OSError as e:
        print(f"데이터 폴더를 만들 수 없습니다: {e}", file=sys.stderr)
        _pause_if_console()
        return 1
    if should_log_to_file():
        redirect_output_to_log(log_file_path(data_dir))
    lock = InstanceLock(data_dir)
    if not lock.acquire():
        code = attach_existing(lock, open_browser=not no_browser)
        if code:
            notify_failure("이미 실행 중인 프로그램이 응답하지 않습니다. 잠시 뒤 다시 시도하세요.")
        return code
    try:
        code = serve(no_browser, port_arg, data_dir, lock)
    finally:
        lock.release()
    if code:
        notify_failure("프로그램을 시작하지 못했거나 도중에 멈췄습니다.")
        _pause_if_console()
    return code
