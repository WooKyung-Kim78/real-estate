"""AppShell (AppShell.tsx): 왼쪽 메뉴 + 위쪽 막대(현재 위치·사용자 메뉴) + 본문 컬럼.

    with page_frame('내 매물', user):                          # 본문 컬럼을 돌려준다
    with page_frame('매물 편집', user, back='/listings'):      # ‘내 매물 / 매물 편집’ (앞 항목은 back 링크)
    with page_frame('사용자', user, crumbs=['관리자', '사용자'])  # 현재 위치 글자를 직접 정한다

‘새 매물’ 메뉴는 `/listings?new=1` 로 이동한다. 내 매물 화면은 new=1 쿼리가 있으면 새 매물 대화상자(NewListingDialog)를 열어야 한다.
"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from nicegui import ui

from realestate.lib.app_types import SessionUser
from realestate.ui import theme
from realestate.ui.components import badge, button, change_password_form, dialog_frame
from realestate.ui.session import get_ctx, page_request, session_token
from realestate.ui.update_ui import update_banner

SERVICE_NAME = "부동산 매물 쇼츠 제작기"
ROLE_LABEL = {"admin": "관리자", "user": "일반 사용자"}
_BACK_LABEL = {"/listings": "내 매물", "/settings": "설정", "/admin/users": "사용자"}


def _logout() -> None:
    get_ctx().auth.destroy_session(session_token(page_request()))
    ui.navigate.to("/auth/clear")


def _nav_link(text: str, icon: str, href: str, active: bool) -> None:
    with (
        ui.element("a")
        .props(f'href="{href}"' + (' aria-current="page"' if active else ""))
        .classes("re-nav-link" + (" active" if active else ""))
    ):
        ui.icon(icon)
        ui.label(text)


def _sidebar(user: SessionUser, path: str) -> None:
    with ui.column().classes("h-full w-full flex-nowrap gap-0 bg-[#f5f7f9]"):
        with ui.row().classes("h-14 w-full shrink-0 flex-nowrap items-center gap-2.5 border-b border-[#e0e3e7] px-4"):
            with ui.element("div").classes("flex size-8 shrink-0 items-center justify-center rounded-lg bg-[#2256bb] text-white"):
                ui.icon("apartment").classes("text-base")
            with ui.column().classes("min-w-0 gap-0 leading-tight"):
                ui.label(SERVICE_NAME).classes("truncate text-sm font-semibold")
                ui.label("개업공인중개사 검토용").classes("truncate text-xs " + theme.MUTED)
        with ui.element("nav").props('aria-label="주 메뉴"').classes("flex w-full flex-1 flex-col gap-1 overflow-y-auto p-3"):
            _nav_link("내 매물", "view_list", "/listings", path == "/listings" or path.startswith("/projects/"))
            _nav_link("새 매물", "add_circle_outline", "/listings?new=1", False)
            _nav_link("설정", "settings", "/settings", path == "/settings")
            if user.role == "admin":
                ui.separator().classes("my-2")
                ui.label("관리자").classes("px-3 pb-1 text-xs font-medium " + theme.MUTED)
                _nav_link("사용자", "group", "/admin/users", path == "/admin/users")
        ui.label("이 앱은 광고의 적법성이나 가격의 적정성을 보증하지 않습니다. 최종 책임은 담당 개업공인중개사에게 있습니다.").classes(
            "w-full shrink-0 border-t border-[#e0e3e7] p-3 text-xs leading-relaxed " + theme.MUTED
        )


def _user_menu(user: SessionUser) -> None:
    with dialog_frame("비밀번호 변경", "현재 비밀번호를 확인한 뒤 새 비밀번호로 바꿉니다.") as pw_dialog:
        change_password_form(lambda _u: pw_dialog.close(), pw_dialog.close, marker_prefix="menu-pw")

    with ui.button().props('flat no-caps color=dark aria-label="사용자 메뉴"').classes("h-9 gap-2 px-2 re-btn-ghost").mark("user-menu"):
        ui.label((user.displayName or user.username)[:1].upper()).classes(
            "flex size-7 items-center justify-center rounded-full bg-[#2256bb]/10 text-xs font-semibold text-[#2256bb]"
        )
        ui.label(user.displayName).classes("max-w-32 truncate text-sm max-sm:hidden")
        ui.icon("unfold_more").classes("text-sm " + theme.MUTED)
        with ui.menu().props('anchor="bottom right" self="top right"').classes("w-60"):
            with ui.column().classes("gap-1.5 px-4 py-2"):
                ui.label(user.displayName).classes("truncate text-sm font-medium")
                with ui.row().classes("items-center gap-2 text-xs " + theme.MUTED):
                    ui.label(f"@{user.username}").classes("truncate")
                    badge(ROLE_LABEL[user.role], "info" if user.role == "admin" else "muted")
            ui.separator()
            with ui.menu_item(on_click=pw_dialog.open).mark("menu-change-password"):
                ui.icon("vpn_key").classes("mr-2 text-base")
                ui.label("비밀번호 변경")
            with ui.menu_item(on_click=_logout).mark("menu-logout"):
                ui.icon("logout").classes("mr-2 text-base")
                ui.label("로그아웃")


@contextmanager
def page_frame(
    title: str, user: SessionUser, *, back: str | None = None, wide: bool = False, crumbs: Sequence[str] | None = None
) -> Iterator[ui.column]:
    theme.apply_theme()
    ui.page_title(f"{title} · {SERVICE_NAME}")
    path = page_request().url.path
    shown = list(crumbs) if crumbs else ([_BACK_LABEL.get(back, "뒤로"), title] if back else [title])

    drawer = ui.left_drawer().props("width=256 breakpoint=768 show-if-above bordered").classes("p-0 bg-[#f5f7f9]")
    with drawer:
        _sidebar(user, path)

    with ui.header(fixed=True, elevated=False).classes(
        "h-14 flex-nowrap items-center gap-2 border-b border-[#e0e3e7] bg-white/90 px-3 text-[#131922] backdrop-blur md:px-4"
    ):
        button(icon="menu", variant="ghost", on_click=drawer.toggle, classes="size-9 min-w-0 p-0").props(
            'round aria-label="메뉴 열기/닫기"'
        ).tooltip("메뉴 열기/닫기")
        ui.separator().props("vertical").classes("mx-1 h-5")
        with ui.element("nav").props('aria-label="현재 위치"').classes("min-w-0 flex-1"):
            with ui.row().classes("flex-nowrap items-center gap-1.5 text-sm"):
                for i, c in enumerate(shown):
                    last = i == len(shown) - 1
                    if i:
                        ui.label("/").classes("text-[#5c646f]")
                    if not last and i == 0 and back and not crumbs:
                        with ui.element("a").props(f'href="{back}"').classes("truncate text-[#5c646f] no-underline hover:text-[#131922]"):
                            ui.label(c)
                    else:
                        ui.label(c).classes("truncate " + ("font-medium" if last else theme.MUTED))
        update_banner(user)
        _user_menu(user)

    with ui.column().classes("mx-auto w-full flex-1 gap-5 p-4 md:p-6 " + ("max-w-screen-2xl" if wide else "max-w-6xl")) as main:
        yield main
