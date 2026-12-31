"""로그인·첫 관리자 설정·임시 비밀번호 변경 화면 (AuthPages.tsx).

로그인은 화면 안에서 AuthService 를 직접 부른다. 인증에 성공하면 세션을 만들고, 일회용 티켓으로 /auth/finish 에 보내
/api/auth/login 이 심는 것과 같은 sid 쿠키를 브라우저에 심은 뒤 원래 가려던 화면(next)으로 돌려보낸다.
"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import asyncio
from urllib.parse import quote

from nicegui import ui
from starlette.requests import Request

from realestate.lib.app_types import PASSWORD_MIN_LENGTH, USERNAME_RE, SessionUser, password_problem
from realestate.lib.jsutil import js_len
from realestate.server.auth import AuthError
from realestate.ui import safe_next, theme
from realestate.ui.components import alert, button, card, card_content, change_password_form, field, hint, set_busy, text_input
from realestate.ui.layout import SERVICE_NAME
from realestate.ui.session import current_user, error_message, get_ctx, issue_login_ticket, page_request, remote_ip, session_token


def _finish_url(ticket: str, next_path: str | None) -> str:
    return f"/auth/finish?t={ticket}" + (f"&next={quote(next_path, safe='/')}" if next_path else "")


def _centered() -> ui.column:
    theme.apply_theme()
    ui.page_title(f"로그인 · {SERVICE_NAME}")
    root = ui.column().classes("min-h-screen w-full items-center justify-center bg-[#f1f3f6] p-4")
    with root:
        with ui.column().classes("w-full max-w-sm gap-6") as inner:
            with ui.column().classes("w-full items-center gap-2 text-center"):
                with ui.element("div").classes("flex size-11 items-center justify-center rounded-xl bg-[#2256bb] text-white"):
                    ui.icon("apartment").classes("text-2xl")
                ui.label(SERVICE_NAME).classes("text-lg font-semibold")
    return inner


def _logout() -> None:
    get_ctx().auth.destroy_session(session_token(page_request()))
    ui.navigate.to("/auth/clear")


def _login_card(next_path: str | None, notice: str | None) -> None:
    busy = False

    async def submit() -> None:
        nonlocal busy
        if busy:
            return
        name, pw = (username.value or "").strip(), password.value or ""
        if not name or not pw:
            return show("아이디와 비밀번호를 입력하세요")
        if js_len(name) > 64 or js_len(pw) > 256:
            return show("아이디와 비밀번호를 입력하세요")
        busy = True
        set_busy(submit_btn, True)
        show("")
        ctx = get_ctx()
        req = page_request()
        try:
            user = await asyncio.to_thread(ctx.auth.authenticate, name, pw, remote_ip(req))
        except AuthError as e:
            ctx.log(f"[auth] 로그인 실패 code={e.code} ip={remote_ip(req)}")
            busy = False
            set_busy(submit_btn, False)
            return show(e.message or "아이디 또는 비밀번호가 올바르지 않습니다")
        except Exception:  # noqa: BLE001
            busy = False
            set_busy(submit_btn, False)
            return show("서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.")
        session = ctx.auth.create_session(user.id)
        ctx.log(f"[auth] 로그인 user={user.id}")
        password.set_value("")
        ui.navigate.to(_finish_url(issue_login_ticket(session), next_path))

    def show(msg: str) -> None:
        error_box.set_visibility(bool(msg))
        error_label.set_text(msg)

    with card():
        with ui.column().classes("w-full gap-1.5 px-6 pt-6"):
            ui.label("로그인").classes("text-xl font-semibold leading-none")
            ui.label("발급받은 아이디와 비밀번호로 로그인하세요.").classes(theme.MUTED + " text-sm")
        with card_content():
            if notice:
                alert("info", message=notice)
            with field("아이디"):
                username = text_input(marker="login-username", autocomplete="username", on_enter=submit).props("autofocus")
            with field("비밀번호"):
                password = text_input(password=True, marker="login-password", autocomplete="current-password", on_enter=submit)
            with ui.column().classes("w-full") as error_box:
                with alert("destructive", "로그인하지 못했습니다"):
                    error_label = ui.label().classes("leading-relaxed")
            error_box.set_visibility(False)
            submit_btn = button("로그인", on_click=submit, marker="login-submit", classes="w-full")


def _setup_card(next_path: str | None) -> None:
    """사용자가 한 명도 없을 때(개발 환경) 첫 관리자 계정을 만든다. 운영에서는 ADMIN_INITIAL_PASSWORD 환경 변수로 만든다."""
    busy = False

    def create(name: str, display: str, pw: str) -> SessionUser:
        auth = get_ctx().auth
        if auth.user_count() > 0:
            raise AuthError("SETUP_DONE", "이미 사용자가 있습니다. 로그인하세요", 409)
        return auth.create_user(name, display, pw, "admin")

    async def submit() -> None:
        nonlocal busy
        if busy:
            return
        name, display, pw = (username.value or "").strip().lower(), (display_name.value or "").strip(), password.value or ""
        if not USERNAME_RE.search(name):
            return show("아이디는 영문 소문자·숫자로 시작하고, 영문 소문자·숫자·점(.)·밑줄(_)·하이픈(-)으로 3~32자여야 합니다")
        problem = password_problem(pw)
        if problem:
            return show(problem)
        if pw != (confirm_pw.value or ""):
            return show("비밀번호와 확인 입력이 다릅니다")
        busy = True
        set_busy(submit_btn, True)
        show("")
        try:
            user = await asyncio.to_thread(create, name, display or "관리자", pw)
        except Exception as e:  # noqa: BLE001
            busy = False
            set_busy(submit_btn, False)
            return show(error_message(e))
        ctx = get_ctx()
        session = ctx.auth.create_session(user.id)
        ctx.log("[auth] 첫 관리자 계정을 만들었습니다.")
        ui.navigate.to(_finish_url(issue_login_ticket(session), next_path))

    def show(msg: str) -> None:
        error_box.set_visibility(bool(msg))
        error_label.set_text(msg)

    with card():
        with ui.column().classes("w-full gap-1.5 px-6 pt-6"):
            ui.label("처음 설정").classes("text-xl font-semibold leading-none")
            ui.label("아직 등록된 사용자가 없습니다. 관리자 계정을 만들어 시작하세요.").classes(theme.MUTED + " text-sm")
        with card_content():
            with field("아이디"):
                username = text_input(marker="setup-username", autocomplete="username", on_enter=submit).props("autofocus")
                hint("영문 소문자·숫자·점·밑줄·하이픈, 3~32자")
            with field("이름"):
                display_name = text_input(marker="setup-display-name", on_enter=submit)
            with field("비밀번호"):
                password = text_input(password=True, marker="setup-password", autocomplete="new-password", on_enter=submit)
                hint(f"영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상")
            with field("비밀번호 확인"):
                confirm_pw = text_input(password=True, marker="setup-confirm", autocomplete="new-password", on_enter=submit)
            with ui.column().classes("w-full") as error_box:
                with alert("destructive"):
                    error_label = ui.label().classes("leading-relaxed")
            error_box.set_visibility(False)
            submit_btn = button("관리자 계정 만들기", on_click=submit, marker="setup-submit", classes="w-full")


def _force_change_card(user: SessionUser, next_path: str | None) -> None:
    """관리자가 발급한 임시 비밀번호로 로그인한 경우: 비밀번호를 바꾸기 전에는 다른 화면을 쓸 수 없다"""
    with card():
        with ui.column().classes("w-full gap-1.5 px-6 pt-6"):
            ui.label("비밀번호를 변경하세요").classes("text-xl font-semibold leading-none")
            ui.label(f"{user.displayName}님은 임시 비밀번호로 로그인했습니다. 새 비밀번호를 설정한 뒤에 사용할 수 있습니다.").classes(
                theme.MUTED + " text-sm leading-relaxed"
            )
        with card_content():
            change_password_form(lambda _u: ui.navigate.to(safe_next(next_path)), submit_label="변경하고 시작하기")
            button("로그아웃", variant="ghost", small=True, on_click=_logout, marker="force-logout")


@ui.page("/login")
def login_page(request: Request, next: str | None = None) -> None:
    ctx = get_ctx()
    user = current_user(request)
    next_path = safe_next(next) if next else None
    if user is not None and not user.mustChangePassword:
        ui.navigate.to(next_path or "/listings")
        return
    with _centered():
        if user is not None:
            _force_change_card(user, next_path)
        elif ctx.auth.user_count() == 0 and not ctx.production:
            _setup_card(next_path)
        else:
            _login_card(next_path, None)
