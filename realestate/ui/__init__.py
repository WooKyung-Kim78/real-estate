"""NiceGUI 화면 (React 판 src/app 의 Python 이식).

mount_ui(app) 가 FastAPI 앱(server/app.py 의 create_app)에 화면을 붙인다 (server/main.run 이 부른다).
register_pages(ctx) 는 서버 없이 화면 경로만 등록한다 (시험에서 NiceGUI 사용자 시뮬레이션에 쓴다).

로그인이 없다. 앱을 열면 곧바로 내 매물 화면이다.
경로: / (→ /listings) · /listings · /projects/{id} (편집) · /settings

다른 화면 모듈(realestate.ui.pages.listings / editor)은 import 될 때 @ui.page(...) 로 경로를 등록한다. 모듈이 없으면 건너뛴다.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI
from nicegui import app as nicegui_app
from nicegui import ui
from starlette.responses import RedirectResponse, Response

from realestate.ui.session import set_ctx

if TYPE_CHECKING:
    from realestate.server.context import AppContext

SERVICE_NAME = "부동산 매물 쇼츠 제작기"
_PAGE_MODULES = ("settings", "listings", "editor")


def _import_page(name: str) -> None:
    mod = f"realestate.ui.pages.{name}"
    try:
        importlib.import_module(mod)
    except ModuleNotFoundError as e:
        if e.name not in (mod, "realestate.ui.pages"):
            raise  # 모듈 안의 다른 import 오류는 숨기지 않는다


def _register_routes() -> None:
    @nicegui_app.get("/")
    def root() -> Response:
        return RedirectResponse("/listings", status_code=303)


def register_pages(ctx: AppContext) -> None:
    set_ctx(ctx)
    _register_routes()
    for name in _PAGE_MODULES:
        _import_page(name)


def mount_ui(app: FastAPI) -> bool:
    ctx: AppContext = app.state.ctx
    # YouTube 연결 콜백이 해시 주소가 아니라 설정 화면 경로로 돌아오게 한다
    if ctx.cfg.youtube_return_path == "/#/settings":
        ctx.cfg.youtube_return_path = "/settings"
    register_pages(ctx)
    favicon = ctx.assets_dir / "favicon.svg"
    # storage_secret 을 주지 않는다: 이 앱은 NiceGUI 의 브라우저 저장소(세션 쿠키)를 쓰지 않는다
    ui.run_with(
        app,
        title=SERVICE_NAME,
        favicon=favicon if Path(favicon).is_file() else None,
        dark=False,
        language="ko-KR",
        show_welcome_message=False,
    )
    return True
