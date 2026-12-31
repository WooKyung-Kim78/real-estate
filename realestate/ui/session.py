"""화면(NiceGUI) 공용 계약. 다른 화면 모듈은 이 모듈의 함수만 쓰면 된다.

    get_ctx() -> AppContext     서비스 묶음 (app.state.ctx 와 같은 객체)
    page_request() -> Request   지금 화면(클라이언트)이 처음 열릴 때의 HTTP 요청
    toast(message, kind='info') 알림 (성공 4초 / 안내 6초 / 오류 8초)
    notify(message)             ‘실패·오류…’ 같은 말이 들어 있으면 오류 스타일
    error_message(e) -> str     예외 → 사용자에게 보일 한글 메시지 (YoutubeError·CaptionError 포함)

이 앱에는 로그인이 없다: 화면은 항상 고정된 로컬 사용자(realestate.lib.app_types.LOCAL_USER, 관리자 권한)로 서비스를 부른다.

    from realestate.lib.app_types import LOCAL_USER

    @ui.page('/listings')
    def listings() -> None:
        with page_frame('내 매물'):
            ctx.store.list(LOCAL_USER.id, None)
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from nicegui import ui
from starlette.requests import Request

if TYPE_CHECKING:
    from realestate.server.context import AppContext

_CTX: AppContext | None = None


def set_ctx(ctx: AppContext) -> None:
    """mount_ui / register_pages 가 호출한다."""
    global _CTX
    _CTX = ctx


def get_ctx() -> AppContext:
    if _CTX is None:
        raise RuntimeError("화면이 아직 연결되지 않았습니다 (realestate.ui.register_pages 를 먼저 호출하세요)")
    return _CTX


def page_request() -> Request:
    """지금 화면(클라이언트)이 처음 열릴 때의 HTTP 요청."""
    return ui.context.client.request


# ---------- 알림 ----------
_KIND = {"success": "positive", "error": "negative", "info": "info"}
_TIMEOUT_MS = {"success": 4000, "info": 6000, "error": 8000}


def toast(message: str, kind: Literal["success", "error", "info"] = "info") -> None:
    if not message:
        return
    ui.notify(
        message,
        type=_KIND[kind],
        position="bottom-right",
        timeout=_TIMEOUT_MS[kind],
        close_button="닫기" if kind == "error" else False,
        multi_line=True,
    )


_ERRORISH = re.compile(r"실패|오류|연결할 수 없|불가|형식")


def notify(message: str) -> None:
    toast(message, "error" if _ERRORISH.search(message or "") else "info")


def error_message(e: BaseException) -> str:
    msg = getattr(e, "message", None)
    if isinstance(msg, str) and msg:
        return msg
    return str(e) or "요청을 처리하지 못했습니다"
