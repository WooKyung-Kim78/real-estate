"""업데이트 화면 조각: 위쪽 막대의 새 버전 안내와 설정 화면의 ‘프로그램 정보 / 업데이트’ 카드.

업데이트는 항상 사용자가 [업데이트]를 눌러야 시작한다: 내려받기(진행률) → SHA-256·서명 검증 → 확인 대화상자 → 설치 프로그램 실행 후 종료.
이 앱은 한 사람이 자기 PC 에서 쓰므로 누구에게나 [업데이트] 버튼이 보인다.
"""

from __future__ import annotations

import sys

from nicegui import ui

from realestate import launcher
from realestate.ui import theme
from realestate.ui.components import (
    alert,
    badge,
    button,
    card,
    card_content,
    card_header,
    confirm,
    dialog_frame,
    format_date_time,
    set_busy,
)
from realestate.ui.session import get_ctx, toast
from realestate.updater import UpdateError, UpdateInfo
from realestate.version import __version__


def _show_notes(info: UpdateInfo) -> None:
    with dialog_frame(f"새 버전 {info.version} 변경 내용") as dlg:
        if info.notes:
            with ui.element("ul").classes("list-disc space-y-1 pl-5 text-sm leading-relaxed"):
                for n in info.notes:
                    with ui.element("li"):
                        ui.label(n)
        else:
            ui.label("변경 내용이 적혀 있지 않습니다.").classes("text-sm " + theme.MUTED)
        with ui.row().classes("w-full justify-end"):
            button("닫기", variant="outline", on_click=dlg.close)
    dlg.open()


class _UpdateButton:
    """[업데이트] 버튼 + 내려받기 진행률. 눌렀을 때의 전체 과정을 맡는다."""

    def __init__(self, marker: str, small: bool = False) -> None:
        self.btn = button("업데이트", icon="system_update_alt", on_click=self.run, marker=marker, small=small)
        self.bar = ui.linear_progress(value=0, show_value=False).props("rounded instant-feedback size=6px").classes("w-28")
        self.bar.set_visibility(False)

    def _busy(self, busy: bool) -> None:
        set_busy(self.btn, busy)
        self.bar.set_visibility(busy)
        self.bar.value = 0

    def _progress(self, done: int, total: int | None) -> None:
        if total:
            self.bar.value = min(1.0, done / total)

    async def run(self) -> None:
        ctx = get_ctx()
        svc = ctx.updates
        info = svc.available
        if info is None:
            toast("설치할 새 버전이 없습니다", "info")
            return
        self._busy(True)
        try:
            path = await svc.download(self._progress)
        except UpdateError as e:
            toast(e.message, "error")
            return
        except Exception:  # noqa: BLE001 - 예상하지 못한 오류도 화면에는 안내만 한다
            toast("업데이트를 내려받지 못했습니다", "error")
            return
        finally:
            self._busy(False)
        ok = await confirm(
            f"새 버전 {info.version} 을(를) 내려받아 검증했습니다.\n지금 설치하면 이 프로그램이 종료되고 설치가 끝난 뒤 자동으로 다시 시작됩니다. "
            "렌더 중인 작업이 있으면 중단되니 끝난 뒤에 진행하세요. 작업 중인 내용은 이미 저장되어 있습니다.",
            title="업데이트를 설치할까요?",
            confirm_label="지금 설치",
        )
        if not ok:
            return
        try:
            await svc.install(path)
        except UpdateError as e:
            toast(e.message, "error")
            return
        toast("설치 프로그램을 시작했습니다. 이 프로그램은 곧 종료되고 설치 뒤 다시 시작됩니다.", "success")


@ui.refreshable
def update_banner() -> None:
    """위쪽 막대의 ‘새 버전 x.y.z 이 있습니다 · 변경 내용 · [업데이트]’ (새 버전이 없거나 업데이트 기능이 꺼져 있으면 아무것도 그리지 않는다)"""
    svc = get_ctx().updates
    info = svc.available
    if not svc.enabled or info is None:
        return
    with (
        ui.row()
        .classes("shrink-0 flex-nowrap items-center gap-2 rounded-md bg-[#2256bb]/10 px-2.5 py-1 text-xs text-[#2256bb]")
        .mark("update-banner")
    ):
        ui.icon("system_update_alt").classes("text-base")
        ui.label(f"새 버전 {info.version} 이 있습니다" + (" (필수)" if info.required else "")).classes("whitespace-nowrap max-sm:hidden")
        ui.label(f"새 버전 {info.version}").classes("whitespace-nowrap sm:hidden")
        ui.label("·").classes("max-sm:hidden")
        ui.button("변경 내용", on_click=lambda: _show_notes(info)).props("flat dense no-caps color=primary").classes(
            "text-xs max-sm:hidden"
        ).mark("update-notes")
        _UpdateButton("update-banner-install", small=True)


def update_card() -> None:
    """설정 화면의 ‘프로그램 정보 / 업데이트’ 카드"""
    svc = get_ctx().updates

    async def check() -> None:
        set_busy(btn["check"], True)
        found = await svc.check(force=True)
        if svc.last_error:
            toast("업데이트를 확인하지 못했습니다", "error")
        elif found:
            toast(f"새 버전 {found.version} 이 있습니다", "info")
        else:
            toast("최신 버전입니다", "success")
        body.refresh()
        update_banner.refresh()

    btn: dict[str, ui.button] = {}

    async def quit_app() -> None:
        ok = await confirm(
            "프로그램을 종료합니다. 렌더 중인 작업이 있으면 중단되며, 작업 중인 내용은 이미 저장되어 있습니다.",
            title="프로그램을 종료할까요?",
            confirm_label="종료",
        )
        if ok and launcher.request_shutdown():
            toast("프로그램을 종료합니다. 이 브라우저 탭은 닫아도 됩니다.", "success")

    @ui.refreshable
    def body() -> None:
        info = svc.available
        with card_content():
            with ui.element("div").classes("grid gap-x-6 gap-y-3 text-sm sm:grid-cols-[10rem_1fr]"):
                ui.label("현재 버전").classes(theme.MUTED)
                ui.label(__version__).classes("font-medium").mark("update-current")
                ui.label("업데이트 확인 주소").classes(theme.MUTED)
                if svc.url_error:
                    ui.label(f"{svc.url_error} ({svc.url})").classes("break-all text-[#b4181b]").mark("update-url")
                elif svc.enabled:
                    ui.label(svc.url).classes("break-all").mark("update-url")
                else:
                    ui.label("설정되지 않음 (UPDATE_URL 을 .env 에 적으면 업데이트 확인이 켜집니다)").classes(theme.MUTED).mark(
                        "update-url"
                    )
                if svc.enabled:
                    ui.label("마지막 확인").classes(theme.MUTED)
                    ui.label(format_date_time(svc.last_check_at) if svc.last_check_at else "아직 확인하지 않았습니다").mark(
                        "update-last-check"
                    )
            if svc.last_error:
                with alert("destructive", "업데이트를 확인하지 못했습니다"):
                    ui.label(svc.last_error)
            if svc.enabled and not info and not svc.last_error and svc.last_check_at:
                with ui.row().classes("items-center gap-2 text-sm"):
                    badge("최신 버전입니다", "success")
            if info:
                with alert("info", f"새 버전 {info.version} 이 있습니다" + (" (필수 업데이트)" if info.required else "")):
                    if info.notes:
                        with ui.element("ul").classes("list-disc space-y-1 pl-5 leading-relaxed"):
                            for n in info.notes:
                                with ui.element("li"):
                                    ui.label(n)
                    with ui.row().classes("items-center gap-3 pt-1"):
                        _UpdateButton("update-install")
            if svc.enabled:
                with ui.row().classes("items-center gap-3"):
                    btn["check"] = button("지금 확인", icon="refresh", variant="outline", on_click=check, marker="update-check")
                    ui.label("설치는 직접 [업데이트]를 눌렀을 때만 진행됩니다.").classes("text-xs " + theme.MUTED)
            if sys.platform == "darwin" and launcher.can_shutdown():
                with ui.row().classes("items-center gap-3"):
                    button("프로그램 종료", icon="power_settings_new", variant="outline", on_click=quit_app, marker="app-quit")
                    ui.label("Mac 에는 콘솔 창이 없어 여기서 끝낼 수 있습니다 (Dock 의 앱 아이콘 → 종료도 같습니다).").classes(
                        "text-xs " + theme.MUTED
                    )

    with card().mark("update-card"):
        card_header("프로그램 정보 / 업데이트", "프로그램 버전과 새 버전 확인 상태입니다.", icon="info")
        body()
