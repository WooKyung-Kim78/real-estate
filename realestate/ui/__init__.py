"""NiceGUI 화면 (React 판 src/app 의 Python 이식).

mount_ui(app) 가 FastAPI 앱(server/app.py 의 create_app)에 화면을 붙인다 (server/main.run 이 부른다).
register_pages(ctx) 는 서버 없이 화면 경로만 등록한다 (시험에서 NiceGUI 사용자 시뮬레이션에 쓴다).

경로: /login · / (→ /listings) · /listings · /projects/{id} (편집) · /settings · /admin/users
보조 경로(화면이 아님): /auth/finish (로그인 쿠키 심기) · /auth/clear (로그아웃 쿠키 삭제)

다른 화면 모듈(realestate.ui.pages.listings / editor)은 import 될 때 @ui.page(...) 로 경로를 등록한다. 모듈이 없으면 건너뛴다.
"""

from __future__ import annotations

import hashlib
import importlib
import re
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI
from nicegui import app as nicegui_app
from nicegui import ui
from starlette.responses import RedirectResponse, Response

from realestate.server.http import clear_cookie, session_cookie
from realestate.ui.session import redeem_login_ticket, set_ctx

if TYPE_CHECKING:
    from realestate.server.context import AppContext

SERVICE_NAME = "부동산 매물 쇼츠 제작기"
_PAGE_MODULES = ("auth", "settings", "admin_users", "listings", "editor")
_SAFE_NEXT = re.compile(r"^/(?!/)[\w\-./?=&%가-힣]*$")


def safe_next(path: str | None) -> str:
    """로그인 뒤 돌아갈 곳: 이 앱 안의 경로만 허용한다 (열린 리디렉션 방지)."""
    return path if path and _SAFE_NEXT.match(path) and not path.startswith(("/auth/", "/login")) else "/listings"


def _import_page(name: str) -> None:
    mod = f"realestate.ui.pages.{name}"
    try:
        importlib.import_module(mod)
    except ModuleNotFoundError as e:
        if e.name not in (mod, "realestate.ui.pages"):
            raise  # 모듈 안의 다른 import 오류는 숨기지 않는다


def _register_routes(ctx: AppContext) -> None:
    @nicegui_app.get("/")
    def root() -> Response:
        return RedirectResponse("/listings", status_code=303)

    @nicegui_app.get("/auth/finish")
    def finish(t: str | None = None, next: str | None = None) -> Response:
        """화면에서 만든 일회용 티켓을 sid 쿠키로 바꾼다 (/api/auth/login 이 심는 것과 같은 쿠키)."""
        session = redeem_login_ticket(t)
        if session is None:
            return RedirectResponse("/login", status_code=303, headers={"cache-control": "no-store"})
        return RedirectResponse(
            safe_next(next),
            status_code=303,
            headers={"set-cookie": session_cookie(session.token, session.expires_at, ctx.http_config), "cache-control": "no-store"},
        )

    @nicegui_app.get("/auth/clear")
    def clear() -> Response:
        return RedirectResponse(
            "/login", status_code=303, headers={"set-cookie": clear_cookie(ctx.http_config), "cache-control": "no-store"}
        )


def register_pages(ctx: AppContext) -> None:
    set_ctx(ctx)
    _register_routes(ctx)
    for name in _PAGE_MODULES:
        _import_page(name)


def mount_ui(app: FastAPI) -> bool:
    ctx: AppContext = app.state.ctx
    # YouTube 연결 콜백이 해시 주소가 아니라 설정 화면 경로로 돌아오게 한다
    if ctx.cfg.youtube_return_path == "/#/settings":
        ctx.cfg.youtube_return_path = "/settings"
    register_pages(ctx)
    favicon = ctx.assets_dir / "favicon.svg"
    secret = hashlib.sha256(f"nicegui-storage:{ctx.secret}".encode()).hexdigest()
    ui.run_with(
        app,
        title=SERVICE_NAME,
        favicon=favicon if Path(favicon).is_file() else None,
        dark=False,
        language="ko-KR",
        storage_secret=secret,
        show_welcome_message=False,
    )
    return True
