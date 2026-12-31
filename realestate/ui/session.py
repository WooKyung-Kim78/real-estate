"""화면(NiceGUI) 공용 세션 계약. 다른 화면 모듈은 이 모듈의 함수만 쓰면 된다.

    get_ctx() -> AppContext                         서비스 묶음 (app.state.ctx 와 같은 객체)
    current_user(request) -> SessionUser | None     쿠키 sid 로 로그인한 사용자 (임시 비밀번호 상태 포함)
    require_user(request) -> SessionUser | None     로그인 + 비밀번호 변경 완료 상태가 아니면 /login 으로 보내고 None
    toast(message, kind='info')                     sonner 대신 쓰는 알림 (성공 4초 / 안내 6초 / 오류 8초)
    notify(message)                                 messages.ts 의 notify: ‘실패·오류…’ 같은 말이 들어 있으면 오류 스타일
    error_message(e) -> str                         예외 → 사용자에게 보일 한글 메시지 (AuthError·YoutubeError·CaptionError 포함)
    revalidate(user, admin=False) -> SessionUser | None   버튼 동작 직전에 계정이 아직 유효한지 다시 확인 (관리자 동작에 필수)

페이지 함수 안에서의 사용 예:

    @ui.page('/listings')
    def listings(request: Request) -> None:
        user = require_user(request)
        if user is None:
            return
        with page_frame('내 매물', user):
            ...

로그인은 화면 안에서 AuthService 를 직접 부른 뒤(세션 생성), 일회용 티켓으로 /auth/finish 에 보내 /api/auth/login 과 같은 sid 쿠키를 심는다 (issue_login_ticket).
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from nicegui import ui
from starlette.requests import Request

from realestate.lib.app_types import SessionUser
from realestate.server.auth import AuthError, SessionToken
from realestate.server.http import SESSION_COOKIE, client_ip, parse_cookies

if TYPE_CHECKING:
    from realestate.server.context import AppContext

LOGIN_PATH = "/login"
_CTX: AppContext | None = None
_TICKET_TTL_SEC = 60.0


def set_ctx(ctx: AppContext) -> None:
    """mount_ui / register_pages 가 호출한다."""
    global _CTX
    _CTX = ctx


def get_ctx() -> AppContext:
    if _CTX is None:
        raise RuntimeError("화면이 아직 연결되지 않았습니다 (realestate.ui.register_pages 를 먼저 호출하세요)")
    return _CTX


def page_request() -> Request:
    """지금 화면(클라이언트)이 처음 열릴 때의 HTTP 요청. 버튼 핸들러 안에서 쿠키·IP 를 읽을 때 쓴다."""
    return ui.context.client.request


def session_token(request: Request) -> str | None:
    return parse_cookies(request.headers.get("cookie")).get(SESSION_COOKIE)


def current_user(request: Request) -> SessionUser | None:
    return get_ctx().auth.get_session(session_token(request))


def require_user(request: Request) -> SessionUser | None:
    user = current_user(request)
    if user is None or user.mustChangePassword:
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        ui.navigate.to(LOGIN_PATH + (f"?next={quote(target, safe='/')}" if target != "/" else ""))
        return None
    return user


def revalidate(user: SessionUser, admin: bool = False) -> SessionUser | None:
    """열려 있던 화면에서 동작할 때, 계정이 비활성화·강등·삭제되지 않았는지 다시 확인한다. 아니면 로그인 화면으로 보내고 None."""
    now = current_user(page_request())
    ok = now is not None and now.id == user.id and not now.mustChangePassword and (not admin or now.role == "admin")
    if not ok:
        toast("로그인이 필요하거나 권한이 없습니다. 다시 로그인하세요", "error")
        ui.navigate.to(LOGIN_PATH)
        return None
    return now


def remote_ip(request: Request) -> str:
    ctx = get_ctx()
    return client_ip(request.headers, request.client.host if request.client else None, ctx.http_config)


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
    if isinstance(e, AuthError):
        return e.message
    msg = getattr(e, "message", None)
    if isinstance(msg, str) and msg:
        return msg
    return str(e) or "요청을 처리하지 못했습니다"


# ---------- 로그인 티켓 ----------
@dataclass
class _Ticket:
    session: SessionToken
    exp: float


_tickets: dict[str, _Ticket] = {}


def issue_login_ticket(session: SessionToken) -> str:
    """생성한 세션을 브라우저 쿠키로 옮기기 위한 일회용(60초) 티켓. /auth/finish?t=<티켓> 에서 한 번만 쓸 수 있다."""
    now = time.monotonic()
    for k in [k for k, v in _tickets.items() if v.exp < now]:
        del _tickets[k]
    ticket = secrets.token_urlsafe(32)
    _tickets[ticket] = _Ticket(session, now + _TICKET_TTL_SEC)
    return ticket


def redeem_login_ticket(ticket: str | None) -> SessionToken | None:
    t = _tickets.pop(ticket or "", None)
    return t.session if t and t.exp >= time.monotonic() else None
