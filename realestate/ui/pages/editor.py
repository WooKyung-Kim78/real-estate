"""매물 편집 화면 (EditorPage.tsx): 경로 /projects/{project_id}

탭 내용은 탭을 열 때마다 현재 상태(EditorState)에서 다시 그린다. 입력은 EditorState 에 바로 반영하고(저장 안 됨 표시), ‘저장’(또는 Ctrl+S)으로 서버에 저장한다.
"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import json
from typing import Any

from nicegui import ui

from realestate.lib.app_types import LOCAL_USER
from realestate.lib.issues import split_issues
from realestate.lib.property import move_in_missing
from realestate.lib.schema import Project, parse_project
from realestate.server.http import HttpError
from realestate.ui.components import alert, badge, button, dialog_frame, issue_cards, set_busy, workflow_select
from realestate.ui.layout import page_frame
from realestate.ui.pages.editor_approval import build_approval_tab
from realestate.ui.pages.editor_compare import build_compare_tab
from realestate.ui.pages.editor_listing import build_listing_tab
from realestate.ui.pages.editor_photos import build_photos_tab
from realestate.ui.pages.editor_preview import build_preview_tab
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.scroll import focus_field, run_keeping_scroll
from realestate.ui.session import error_message, get_ctx, notify, toast

TABS = (
    ("listing", "매물·사무소"),
    ("photos", "사진"),
    ("compare", "주변 매물 비교"),
    ("approval", "검증·승인·내보내기"),
    ("preview", "미리보기"),
)
_BUILDERS = {
    "listing": build_listing_tab,
    "photos": build_photos_tab,
    "compare": build_compare_tab,
    "approval": build_approval_tab,
    "preview": build_preview_tab,
}
_SAVE_JS = """
if (window.__reSave) window.removeEventListener('keydown', window.__reSave);
window.__reSave = (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); emitEvent('re_save'); } };
window.addEventListener('keydown', window.__reSave);
"""
_LEAVE_JS = "window.onbeforeunload = (e) => { e.preventDefault(); e.returnValue = ''; return ''; };"


@ui.page("/projects/{project_id}")
async def editor_page(project_id: str) -> None:
    user = LOCAL_USER
    ctx = get_ctx()
    with page_frame("매물 편집", back="/listings", wide=True):
        try:
            rec = ctx.store.require(user.id, project_id)
        except HttpError as e:
            _load_error(e.message)
            return
        build_editor(EditorState(ctx, user, project_id, rec.project, rec.workflowStatus, notify))


def _load_error(message: str) -> None:
    with alert("destructive", "매물을 불러오지 못했습니다"):
        ui.label(message).classes("text-sm")
        with ui.row().classes("gap-2"):
            button("다시 시도", variant="outline", small=True, on_click=lambda: ui.navigate.reload())
            ui.link("목록으로", "/listings").classes("text-sm self-center")


def build_editor(state: EditorState) -> None:
    """편집 화면 본문 (page_frame 안에서 부른다)"""
    cur: dict[str, Any] = {"tab": "listing", "leave": False}

    def open_issues() -> None:
        v = state.validation
        dlg = issue_cards(v.blockingErrors, v.warnings, goto_tab, goto_field)
        dlg.on("hide", lambda: dlg.delete())
        dlg.open()

    def goto_tab(tab: str) -> None:
        tabs.value = tab
        ui.run_javascript("window.scrollTo({top: 0, behavior: 'smooth'})")

    def goto_field(tab: str, field: str | None) -> None:
        """‘고치러 가기’: 탭을 열고 그 항목의 입력 칸으로 스크롤해 강조한다"""
        if tab == cur["tab"]:
            if field:
                focus_field(field)
            return
        goto_tab(tab)
        if field:
            ui.timer(0.5, lambda: focus_field(field), once=True)

    async def save() -> Project | None:
        return await state.save()

    def on_saved(saved: Project, invalidated: bool) -> None:
        from datetime import UTC, datetime

        from realestate.lib.validate import validate_listing_for_export

        suffix = " (승인 무효화됨)" if invalidated else ""
        blocking = len(split_issues(validate_listing_for_export(saved, datetime.now(UTC)).blockingErrors).blocking)
        if blocking:
            ui.notify(
                f"저장했습니다{suffix} — 게시 차단 사유 {blocking}건 (위의 ‘차단 {blocking}’ 버튼으로 확인)",
                type="warning",
                position="bottom-right",
                timeout=8000,
                multi_line=True,
            )
        else:
            toast(f"저장했습니다{suffix}", "success")
        if move_in_missing(saved.listing):
            # 저장은 되었지만 필수 항목이 비어 있다
            ui.notify(
                "입주가능일이 입력되지 않았습니다 (필수 항목). ‘매물·사무소’ 탭의 ‘입주가능일 구분’에서 입력하세요. 입력하지 않으면 게시용 영상을 내보낼 수 없습니다.",
                type="warning",
                position="bottom-right",
                timeout=10000,
                multi_line=True,
            )

    async def on_re_save(_: Any = None) -> None:
        await save()

    state.on_saved = on_saved
    ui.on("re_save", on_re_save)
    ui.timer(0.1, lambda: ui.run_javascript(_SAVE_JS), once=True)

    # ---------- 위쪽 막대 ----------
    with ui.element("div").classes(
        "sticky top-14 z-20 -mx-4 -mt-4 w-[calc(100%+2rem)] border-b border-[#e0e3e7] bg-[#f9fafb]/95 px-4 py-3 backdrop-blur md:-mx-6 md:-mt-6 md:w-[calc(100%+3rem)] md:px-6"
    ):

        @ui.refreshable
        def toolbar() -> None:
            l = state.project.listing
            title = l.location.complexName or "새 매물 (단지명 미입력)"
            n = state.issue_count
            with ui.row().classes("w-full flex-wrap items-center gap-x-3 gap-y-2"):
                with (
                    ui.element("a")
                    .props('href="/listings"')
                    .classes("flex items-center gap-1 text-sm no-underline text-[#131922] -ml-2 px-2 py-1 rounded-md hover:bg-[#ecf0f8]")
                ):
                    ui.icon("arrow_back").classes("text-base")
                    ui.label("목록으로")
                ui.label(title).classes("min-w-0 flex-1 truncate text-lg font-semibold").mark("editor-title")
                if state.dirty:
                    badge("저장 안 됨", "warning").mark("dirty-badge")
                else:
                    badge("저장됨", "muted").mark("saved-badge")
                workflow_select(state.workflow_status, lambda s: state.set_status(s), label="작업 상태")
                ib = button(
                    f"차단 {n}", variant="destructive" if n else "outline", icon="notifications", on_click=open_issues, marker="issue-alarm"
                ).props(f'aria-label="게시 차단 사유 {n}건 보기"')
                ib.classes("h-9")
                sb = button("저장", icon="save", on_click=save, marker="save")
                set_busy(sb, state.saving)
                with ui.button(icon="more_horiz").props('flat round dense color=grey-8 aria-label="더보기"'):
                    with ui.menu().props("anchor=bottom\\ right self=top\\ right"):
                        with ui.menu_item(on_click=lambda: open_json()).mark("menu-json"):
                            ui.icon("data_object").classes("mr-2 text-base")
                            ui.label("JSON 입력/보기")
            leave = state.dirty
            if leave != cur["leave"]:
                cur["leave"] = leave
                ui.run_javascript(_LEAVE_JS if leave else "window.onbeforeunload = null;")

        toolbar()
        state.subscribe(toolbar.refresh)

    # ---------- 알림 줄 ----------
    @ui.refreshable
    def banners() -> None:
        v = state.validation
        sp = split_issues(v.blockingErrors).blocking
        l = state.project.listing
        if state.alarm_on and sp:
            with alert("destructive", f"게시 차단 사유가 {len(sp)}건 있습니다").classes("w-full"):
                ui.label(f"{sp[0].message}{f' 외 {len(sp) - 1}건' if len(sp) > 1 else ''}").classes("text-sm")
                button("사유를 카드로 보기", variant="outline", small=True, on_click=open_issues)
        if state.workflow_status == "deleted":
            alert("info", message="삭제 상태의 매물입니다. 목록에서 복원하거나 위의 작업 상태를 바꿀 수 있습니다.")
        if l.isTestData:
            alert("warning", message="테스트용 가상 데이터입니다 — 승인과 무관하게 ‘테스트용 · 게시 금지’", icon="science")
        if l.status in ("CONTRACT_COMPLETED", "REQUEST_WITHDRAWN"):
            alert(
                "destructive",
                message=f"{'계약 완료' if l.status == 'CONTRACT_COMPLETED' else '의뢰 철회'} 매물입니다. 기존 게시물의 수정·삭제 여부를 확인하세요.",
            )

    with ui.column().classes("w-full gap-3").mark("editor-banners"):
        banners()
    state.subscribe(banners.refresh)

    # ---------- 탭 ----------
    with (
        ui.tabs(value="listing", on_change=lambda e: _tab_changed(e.value))
        .props("align=left dense inline-label")
        .classes("w-full border-b border-[#e0e3e7]") as tabs
    ):
        tabs.props('aria-label="편집 단계"')
        for key, label in TABS:
            ui.tab(key, label).props("no-caps").mark(f"tab-{key}")

    @ui.refreshable
    def tab_content() -> None:
        _BUILDERS[cur["tab"]](state, lambda: run_keeping_scroll(tab_content.refresh))

    def _tab_changed(tab: str) -> None:
        cur["tab"] = tab
        tab_content.refresh()

    with ui.column().classes("w-full gap-0").mark("editor-content"):
        tab_content()

    # ---------- JSON 입력/보기 ----------
    with dialog_frame(
        "JSON 입력/보기",
        "현재 매물 데이터를 JSON 으로 보거나, 붙여넣어 적용할 수 있습니다. 적용 후 저장해야 서버에 반영됩니다.",
        width="max-w-3xl",
    ) as json_dlg:
        json_area = (
            ui.textarea()
            .props('outlined dense rows=16 spellcheck=false aria-label="매물 JSON"')
            .classes("w-full font-mono text-xs")
            .mark("json-text")
        )
        json_err_box = ui.column().classes("w-full")
        with json_err_box, alert("destructive"):
            json_err = ui.label().classes("text-sm").mark("json-error")
        json_err_box.set_visibility(False)

        def apply_json() -> None:
            try:
                parsed, errors = parse_project(json.loads(json_area.value or ""))
                if parsed is None:
                    json_err.text = f"JSON 형식 오류: {'; '.join(errors)}"
                    json_err_box.set_visibility(True)
                    return
            except Exception as e:  # noqa: BLE001
                json_err.text = f"JSON 파싱 실패: {error_message(e)}"
                json_err_box.set_visibility(True)
                return
            state.replace(parsed)
            toast("JSON 을 불러왔습니다. 저장하면 반영됩니다.")
            json_dlg.close()
            tab_content.refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            button("닫기", variant="outline", on_click=json_dlg.close)
            button("이 JSON 적용", on_click=apply_json, marker="json-apply")

    def open_json() -> None:
        json_area.value = json.dumps(state.project.to_json_dict(), ensure_ascii=False, indent=2)
        json_err_box.set_visibility(False)
        json_dlg.open()
