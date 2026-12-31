"""NiceGUI 화면 시험 공용 환경 (테스트 파일이 아님).

화면 시험은 nicegui 의 사용자 시뮬레이션(user_simulation)을 쓴다. 시뮬레이션은 메인 파일(tests/_ui_main.py)을 runpy 로 실행해
앱을 세우므로, 메인 파일이 시험이 만든 서비스 묶음을 가져다 쓸 수 있게 모듈 전역(CURRENT)으로 넘긴다.

    @pytest.fixture
    async def env(): ...                 # 임시 data 폴더 + AppContext (UiEnv)
    async with user_simulation(main_file=MAIN_FILE) as user: ...
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from realestate.server.context import AppConfig, AppContext

ROOT = Path(__file__).resolve().parent.parent
MAIN_FILE = Path(__file__).resolve().parent / "_ui_main.py"


@dataclass
class UiEnv:
    dir: Path
    ctx: AppContext


CURRENT: UiEnv | None = None


def start(**cfg: object) -> UiEnv:
    """임시 data 폴더에 서비스 묶음을 만든다 (로그인이 없으므로 사용자 준비가 필요 없다)."""
    global CURRENT
    d = Path(tempfile.mkdtemp(prefix="ui-test-"))
    config = AppConfig(data_dir=d, root=ROOT, env={}, secret="k" * 40, log=lambda _m: None, **cfg)  # type: ignore[arg-type]
    CURRENT = UiEnv(d, AppContext.create(config))
    return CURRENT


def stop() -> None:
    global CURRENT
    if CURRENT is not None:
        CURRENT.ctx.close()
        shutil.rmtree(CURRENT.dir, ignore_errors=True)
    CURRENT = None
