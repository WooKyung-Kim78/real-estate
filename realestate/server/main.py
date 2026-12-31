"""서버 시작 (TypeScript 판 server/index.ts). 설정은 모두 환경 변수(.env 포함)로 한다:

  PORT(8787) HOST(127.0.0.1) DATA_DIR(REALESTATE_DATA_DIR 또는 ./data)  APP_SECRET(운영 필수, API 키 암호화)  APP_ORIGIN(운영 필수)
  ADMIN_USERNAME / ADMIN_INITIAL_PASSWORD (사용자가 없을 때 첫 관리자 생성)  TRUST_PROXY=1  COOKIE_SECURE=0  RENDER_CONCURRENCY

기본은 127.0.0.1 에만 바인딩한다(이 PC 에서만 접속). 만료된 세션은 앱 수명 동안 한 시간마다 정리한다(server/app.py 의 lifespan).
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI

from realestate.paths import ROOT, data_dir

if TYPE_CHECKING:
    from realestate.server.context import AppContext


def load_dotenv(path: str | Path = ".env", environ: MutableMapping[str, str] | None = None) -> bool:
    """`이름=값` 줄로 된 .env 를 읽어 환경 변수에 채운다. 이미 설정된 환경 변수가 우선이며, 파일이 없으면 False.
    `#` 으로 시작하는 줄과 빈 줄은 건너뛰고, 값의 앞뒤 따옴표와 `이름 = 값` 의 공백은 지운다. `export 이름=값` 도 받는다."""
    env = os.environ if environ is None else environ
    p = Path(path)
    if not p.is_file():
        return False
    for raw in p.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key or key in env:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].rstrip()  # 값 뒤의 ` # 주석`
        env[key] = value
    return True


def mount_ui(app: FastAPI) -> bool:
    """realestate.ui 가 mount_ui(app) 를 정의했으면 호출해 화면을 붙인다 (NiceGUI 화면 연결 지점). 붙였으면 True.

    realestate.ui 모듈이 없거나 mount_ui 가 없으면 API 서버만 시작한다. 모듈 안에서 난 ImportError 는 숨기지 않는다.
    """
    try:
        ui = importlib.import_module("realestate.ui")
    except ModuleNotFoundError as e:
        if e.name == "realestate.ui":
            return False
        raise
    fn = getattr(ui, "mount_ui", None)
    if fn is None:
        return False
    fn(app)
    return True


@dataclass
class BuiltApp:
    app: FastAPI
    host: str
    port: int
    mounted: bool

    @property
    def ctx(self) -> AppContext:
        return self.app.state.ctx  # type: ignore[no-any-return]


def build_app(dotenv_paths: Sequence[Path] | None = None, log: Callable[[str], None] | None = None) -> BuiltApp:
    """환경 변수(.env 포함)로 서비스 묶음과 화면을 만든다. dotenv_paths 가 없으면 ./.env, 프로젝트 루트의 .env 를 차례로 찾는다."""
    from realestate.server.app import create_app
    from realestate.server.context import AppConfig

    for candidate in (Path.cwd() / ".env", ROOT / ".env") if dotenv_paths is None else dotenv_paths:
        if load_dotenv(candidate):
            break
    port = int(os.environ.get("PORT") or 8787)
    host = os.environ.get("HOST") or "127.0.0.1"
    dd = Path(os.environ["DATA_DIR"]).resolve() if os.environ.get("DATA_DIR") else data_dir()
    os.environ["REALESTATE_DATA_DIR"] = str(dd)  # paths.* 와 서버가 같은 폴더를 보게 한다
    cfg = AppConfig(data_dir=dd, root=ROOT, env=dict(os.environ), system_proxy=True, log=log)
    app = create_app(cfg)
    # ↓ NiceGUI 화면 연결 지점: realestate/ui/__init__.py 에 mount_ui(app) 를 정의하면 여기서 불러 붙인다
    return BuiltApp(app, host, port, mount_ui(app))


def run() -> None:
    """서버를 시작한다 (개발용 `python -m realestate.server.main`; 설치판·`python -m realestate` 는 realestate.launcher 를 쓴다). 종료는 Ctrl+C."""
    import uvicorn

    built = build_app()
    ctx = built.ctx
    print(
        f"서버: http://{built.host}:{built.port} ({'운영' if ctx.production else '개발'}{', 화면 포함' if built.mounted else ', API 만'})",
        flush=True,
    )
    try:
        uvicorn.run(built.app, host=built.host, port=built.port, log_level="warning")
    except KeyboardInterrupt:
        print("종료합니다", flush=True)
    finally:
        ctx.close()
    sys.stdout.flush()


if __name__ == "__main__":
    run()
