"""사용자 관리 화면 (AdminUsersPage.tsx): 관리자가 계정을 발급하고 역할·사용 여부·이름·임시 비밀번호를 관리한다."""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import asyncio
import html
from collections.abc import Callable
from typing import Any

from nicegui import ui
from starlette.requests import Request

from realestate.lib.app_types import PASSWORD_MIN_LENGTH, USERNAME_RE, AdminUser, SessionUser, password_problem
from realestate.ui import theme
from realestate.ui.components import (
    alert,
    badge,
    button,
    card,
    dialog_frame,
    field,
    format_date,
    format_date_time,
    hint,
    set_busy,
    text_input,
)
from realestate.ui.layout import ROLE_LABEL, page_frame
from realestate.ui.session import error_message, get_ctx, require_user, revalidate, toast


def _error_box() -> tuple[ui.column, ui.label]:
    box = ui.column().classes("w-full")
    with box:
        with alert("destructive"):
            label = ui.label().classes("leading-relaxed")
    box.set_visibility(False)
    return box, label


def _show(box: ui.column, label: ui.label, msg: str) -> None:
    box.set_visibility(bool(msg))
    label.set_text(msg)


def _forbidden() -> None:
    with alert("destructive", "권한이 없습니다"):
        ui.label("관리자만 사용할 수 있는 화면입니다.")
        with ui.element("a").props('href="/listings"'):
            button("내 매물로 이동", variant="outline", small=True)


class _Page:
    def __init__(self, me: SessionUser) -> None:
        self.me = me
        self.users: list[AdminUser] = []
        self.load_error = ""
        self._build_dialogs()

    # ---------- 데이터 ----------
    def load(self) -> None:
        try:
            self.users = get_ctx().auth.list_users()
            self.load_error = ""
        except Exception as e:  # noqa: BLE001
            self.load_error = error_message(e)

    def admin(self) -> SessionUser | None:
        """동작 직전에 내가 아직 활성 관리자인지 다시 확인한다"""
        return revalidate(self.me, admin=True)

    def upsert(self, u: AdminUser) -> None:
        self.users = [u if x.id == u.id else x for x in self.users]
        self.table.refresh()

    def guard(self, u: AdminUser) -> str | None:
        """본인과 마지막 활성 관리자에게는 위험한 동작을 막는다 (서버도 막으며, 서버 오류 메시지는 그대로 표시한다)"""
        active_admins = sum(1 for x in self.users if x.role == "admin" and not x.disabled)
        if u.id == self.me.id:
            return "본인 계정에는 사용할 수 없습니다"
        if u.role == "admin" and not u.disabled and active_admins <= 1:
            return "마지막 관리자에게는 사용할 수 없습니다"
        return None

    async def update(self, actor: SessionUser, target: str, **patch: Any) -> AdminUser:
        ctx = get_ctx()
        updated = await asyncio.to_thread(lambda: ctx.auth.update_user(actor.id, target, **patch))
        ctx.log(f"[admin] 사용자 수정 actor={actor.id} target={target} fields={','.join(patch)}")
        return updated

    async def patch(self, u: AdminUser, ok_message: str, **patch: Any) -> None:
        actor = self.admin()
        if actor is None:
            return
        try:
            self.upsert(await self.update(actor, u.id, **patch))
            toast(ok_message, "success")
        except Exception as e:  # noqa: BLE001
            toast(error_message(e), "error")

    # ---------- 대화상자 ----------
    def _build_dialogs(self) -> None:
        self._build_create()
        self._build_rename()
        self._build_reset()
        self._build_delete()

    def _build_create(self) -> None:
        busy = False

        async def submit() -> None:
            nonlocal busy
            if busy:
                return
            name = (username.value or "").strip()
            if not USERNAME_RE.search(name):
                return _show(
                    box, lbl, "아이디는 영문 소문자·숫자로 시작하고, 영문 소문자·숫자·점(.)·밑줄(_)·하이픈(-)으로 3~32자여야 합니다"
                )
            if not (display.value or "").strip():
                return _show(box, lbl, "이름을 입력하세요")
            problem = password_problem(password.value or "")
            if problem:
                return _show(box, lbl, problem)
            actor = self.admin()
            if actor is None:
                return
            busy = True
            set_busy(submit_btn, True)
            _show(box, lbl, "")
            ctx = get_ctx()
            try:
                created = await asyncio.to_thread(ctx.auth.create_user, name, display.value.strip(), password.value, role.value, True)
                view = ctx.auth.admin_view(created.id)
                ctx.log(f"[admin] 사용자 생성 actor={actor.id} target={created.id} role={created.role}")
            except Exception as e:  # noqa: BLE001
                busy = False
                set_busy(submit_btn, False)
                return _show(box, lbl, error_message(e))
            busy = False
            set_busy(submit_btn, False)
            toast(f"{created.displayName}(@{created.username}) 사용자를 추가했습니다", "success")
            if view:
                self.users = [*self.users, view]
                self.table.refresh()
            self.create_dialog.close()

        with dialog_frame("사용자 추가", "임시 비밀번호를 발급합니다. 사용자는 처음 로그인할 때 비밀번호를 바꿔야 합니다.") as dlg:
            with field("아이디"):
                username = text_input(marker="new-username", autocomplete="off", on_enter=submit)
                username.on_value_change(lambda e: username.set_value(e.value.lower()) if e.value and e.value != e.value.lower() else None)
                hint("영문 소문자·숫자·점·밑줄·하이픈, 3~32자")
            with field("이름"):
                display = text_input(marker="new-display", autocomplete="off", on_enter=submit)
            with field("임시 비밀번호"):
                password = text_input(password=True, marker="new-password", autocomplete="new-password", on_enter=submit)
                hint(f"영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상")
            with field("역할"):
                role = (
                    ui.select({"user": ROLE_LABEL["user"], "admin": ROLE_LABEL["admin"]}, value="user")
                    .props("outlined dense")
                    .classes("w-full")
                    .mark("new-role")
                )
            box, lbl = _error_box()
            with ui.row().classes("w-full justify-end gap-2"):
                button("취소", variant="outline", on_click=dlg.close, marker="new-cancel")
                submit_btn = button("추가", on_click=submit, marker="new-submit")
        self.create_dialog = dlg
        self._reset_create = lambda: (
            username.set_value(""),
            display.set_value(""),
            password.set_value(""),
            role.set_value("user"),
            _show(box, lbl, ""),
        )

    def open_create(self) -> None:
        self._reset_create()
        self.create_dialog.open()

    def _build_rename(self) -> None:
        target: dict[str, AdminUser | None] = {"u": None}
        busy = False

        async def submit() -> None:
            nonlocal busy
            u = target["u"]
            if u is None or busy:
                return
            if not (name.value or "").strip():
                return _show(box, lbl, "이름을 입력하세요")
            actor = self.admin()
            if actor is None:
                return
            busy = True
            set_busy(submit_btn, True)
            try:
                updated = await self.update(actor, u.id, display_name=name.value.strip())
            except Exception as e:  # noqa: BLE001
                return _show(box, lbl, error_message(e))
            finally:
                busy = False
                set_busy(submit_btn, False)
            toast("이름을 수정했습니다", "success")
            self.upsert(updated)
            dlg.close()

        with dialog_frame("이름 수정") as dlg:
            sub = ui.label().classes(theme.MUTED + " -mt-3 text-sm")
            with field("이름"):
                name = text_input(marker="rename-display", on_enter=submit)
            box, lbl = _error_box()
            with ui.row().classes("w-full justify-end gap-2"):
                button("취소", variant="outline", on_click=dlg.close, marker="rename-cancel")
                submit_btn = button("저장", on_click=submit, marker="rename-submit")

        def open_for(u: AdminUser) -> None:
            target["u"] = u
            sub.set_text(f"@{u.username}")
            name.set_value(u.displayName)
            _show(box, lbl, "")
            dlg.open()

        self.open_rename = open_for

    def _build_reset(self) -> None:
        target: dict[str, AdminUser | None] = {"u": None}
        busy = False

        async def submit() -> None:
            nonlocal busy
            u = target["u"]
            if u is None or busy:
                return
            problem = password_problem(password.value or "")
            if problem:
                return _show(box, lbl, problem)
            actor = self.admin()
            if actor is None:
                return
            busy = True
            set_busy(submit_btn, True)
            try:
                updated = await self.update(actor, u.id, password=password.value)
            except Exception as e:  # noqa: BLE001
                return _show(box, lbl, error_message(e))
            finally:
                busy = False
                set_busy(submit_btn, False)
            toast(f"{u.displayName}님의 임시 비밀번호를 재설정했습니다", "success")
            password.set_value("")
            self.upsert(updated)
            dlg.close()

        with dialog_frame("임시 비밀번호 재설정") as dlg:
            desc = ui.label().classes(theme.MUTED + " -mt-3 text-sm leading-relaxed")
            with field("임시 비밀번호"):
                password = text_input(password=True, marker="reset-password", autocomplete="new-password", on_enter=submit)
                hint(f"영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상")
            box, lbl = _error_box()
            with ui.row().classes("w-full justify-end gap-2"):
                button("취소", variant="outline", on_click=dlg.close, marker="reset-cancel")
                submit_btn = button("재설정", on_click=submit, marker="reset-submit")

        def open_for(u: AdminUser) -> None:
            target["u"] = u
            desc.set_text(
                f"{u.displayName}(@{u.username})의 비밀번호를 임시 비밀번호로 바꿉니다. 사용자는 다음 로그인 때 새 비밀번호를 설정해야 합니다."
            )
            password.set_value("")
            _show(box, lbl, "")
            dlg.open()

        self.open_reset = open_for

    def _build_delete(self) -> None:
        target: dict[str, AdminUser | None] = {"u": None}
        busy = False

        async def submit() -> None:
            nonlocal busy
            u = target["u"]
            if u is None or busy:
                return
            actor = self.admin()
            if actor is None:
                return
            busy = True
            set_busy(submit_btn, True)
            ctx = get_ctx()
            try:
                await asyncio.to_thread(ctx.auth.delete_user, actor.id, u.id)
                await asyncio.to_thread(ctx.files.delete_user, u.id)
                ctx.log(f"[admin] 사용자 삭제 actor={actor.id} target={u.id}")
            except Exception as e:  # noqa: BLE001
                return _show(box, lbl, error_message(e))
            finally:
                busy = False
                set_busy(submit_btn, False)
            self.users = [x for x in self.users if x.id != u.id]
            toast(f"{u.displayName}(@{u.username}) 사용자를 삭제했습니다", "success")
            self.table.refresh()
            dlg.close()

        with dialog_frame("사용자를 삭제할까요?") as dlg:
            desc = ui.html("", sanitize=False).classes(theme.MUTED + " -mt-3 text-sm leading-relaxed")
            box, lbl = _error_box()
            with ui.row().classes("w-full justify-end gap-2"):
                button("취소", variant="outline", on_click=dlg.close, marker="delete-cancel")
                submit_btn = button("사용자와 매물 삭제", variant="destructive", on_click=submit, marker="delete-confirm")

        def open_for(u: AdminUser) -> None:
            target["u"] = u
            who = html.escape(f"{u.displayName}(@{u.username})")
            desc.set_content(
                f"{who} 계정을 삭제하면 이 사용자의 <strong>모든 매물과 업로드한 사진도 함께 지워지며</strong> 되돌릴 수 없습니다. 계정만 막으려면 ‘비활성화’를 사용하세요."
            )
            _show(box, lbl, "")
            dlg.open()

        self.open_delete = open_for

    # ---------- 화면 ----------
    def render(self) -> None:
        with ui.row().classes("w-full flex-wrap items-end justify-between gap-3"):
            with ui.column().classes("gap-0"):
                ui.label("사용자 관리").classes(theme.H1)
                ui.label("계정을 발급하고 역할·사용 여부를 관리합니다.").classes("text-sm " + theme.MUTED)
            button("사용자 추가", icon="add", on_click=self.open_create, marker="add-user")

        alert(
            "info",
            "매물 내용은 볼 수 없습니다",
            "관리자는 다른 사용자의 매물 내용·사진·API 키를 볼 수 없습니다. 표에는 삭제 상태가 아닌 매물의 개수만 표시됩니다.",
            icon="verified_user",
        )

        @ui.refreshable
        def table() -> None:
            if self.load_error:
                with alert("destructive", "사용자 목록을 불러오지 못했습니다"):
                    ui.label(self.load_error)

                    def retry() -> None:
                        self.load()
                        table.refresh()

                    button("다시 시도", variant="outline", small=True, on_click=retry)
            with card("overflow-hidden"):
                with ui.element("table").classes("w-full text-sm").props('data-testid="users-table"'):
                    with ui.element("thead"), ui.element("tr").classes("bg-[#f5f7f9] text-left"):
                        for text, cls in (
                            ("아이디", "pl-4"),
                            ("이름", ""),
                            ("역할", ""),
                            ("상태", ""),
                            ("매물", "max-sm:hidden text-right"),
                            ("가입일", "max-md:hidden"),
                            ("마지막 로그인", "max-lg:hidden"),
                            ("", "w-12 pr-4"),
                        ):
                            with ui.element("th").classes(f"h-10 px-2 font-medium {theme.MUTED} {cls}"):
                                ui.label(text if text else "동작").classes("" if text else "sr-only")
                    with ui.element("tbody"):
                        for u in self.users:
                            self._row(u)

        self.table = table
        self.load()
        table()

    def _row(self, u: AdminUser) -> None:
        blocked = self.guard(u)
        is_me = u.id == self.me.id
        with (
            ui.element("tr").classes("border-t border-[#e0e3e7] " + (theme.MUTED if u.disabled else "")).props(f'data-user="{u.username}"')
        ):
            with ui.element("td").classes("py-3 pl-4 pr-2 font-medium"):
                with ui.row().classes("items-center gap-2 flex-nowrap"):
                    ui.label(f"@{u.username}")
                    if is_me:
                        badge("나", "outline")
            with ui.element("td").classes("px-2 py-3"):
                ui.label(u.displayName)
            with ui.element("td").classes("px-2 py-3"):
                badge(ROLE_LABEL[u.role], "info" if u.role == "admin" else "muted")
            with ui.element("td").classes("px-2 py-3"):
                badge("비활성" if u.disabled else "활성", "danger" if u.disabled else "success")
            with ui.element("td").classes("px-2 py-3 text-right tabular-nums max-sm:hidden"):
                ui.label(f"{u.projectCount}건")
            with ui.element("td").classes("px-2 py-3 max-md:hidden"):
                ui.label(format_date(u.createdAt))
            with ui.element("td").classes("px-2 py-3 max-lg:hidden"):
                ui.label(format_date_time(u.lastLoginAt) if u.lastLoginAt else "없음")
            with ui.element("td").classes("py-3 pl-2 pr-4"):
                self._menu(u, blocked)

    def _menu(self, u: AdminUser, blocked: str | None) -> None:
        def item(text: str, icon: str, handler: Callable[[], Any], *, enabled: bool = True, danger: bool = False, marker: str) -> None:
            mi = ui.menu_item(on_click=handler).mark(f"{marker}-{u.username}")
            with mi:
                ui.icon(icon).classes("mr-2 text-base " + ("text-[#de2024]" if danger else ""))
                ui.label(text).classes("text-[#de2024]" if danger else "")
            mi.set_enabled(enabled)

        with (
            ui.button(icon="more_horiz")
            .props(f'flat round dense color=dark aria-label="@{u.username} 동작 메뉴"')
            .classes("re-btn-ghost")
            .mark(f"row-menu-{u.username}")
        ):
            with ui.menu().props('anchor="bottom right" self="top right"').classes("w-56"):
                item("이름 수정", "edit", lambda: self.open_rename(u), marker="rename")
                item("임시 비밀번호 재설정", "vpn_key", lambda: self.open_reset(u), marker="reset")
                ui.separator()
                if blocked:
                    ui.label(blocked).classes("px-4 py-1 text-xs " + theme.MUTED)
                item(
                    "활성화" if u.disabled else "비활성화",
                    "person_add" if u.disabled else "person_off",
                    lambda: self.patch(
                        u, "사용자를 활성화했습니다" if u.disabled else "사용자를 비활성화했습니다", disabled=not u.disabled
                    ),
                    enabled=not blocked or u.disabled,
                    marker="toggle",
                )
                item(
                    "일반 사용자로 변경" if u.role == "admin" else "관리자로 변경",
                    "shield" if u.role == "admin" else "verified_user",
                    lambda: self.patch(
                        u,
                        "일반 사용자로 변경했습니다" if u.role == "admin" else "관리자로 변경했습니다",
                        role="user" if u.role == "admin" else "admin",
                    ),
                    enabled=not blocked,
                    marker="role",
                )
                item("삭제", "delete_outline", lambda: self.open_delete(u), enabled=not blocked, danger=True, marker="delete")


@ui.page("/admin/users")
def admin_users_page(request: Request) -> None:
    user = require_user(request)
    if user is None:
        return
    with page_frame("사용자", user, crumbs=["관리자", "사용자"]):
        if user.role != "admin":
            _forbidden()
            return
        _Page(user).render()
