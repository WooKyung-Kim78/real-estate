"""내 매물 화면 (ListingsPage.tsx): 경로 /listings. ?new=1 이면 새 매물 대화상자를 연다."""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

from typing import Any

from nicegui import ui
from starlette.requests import Request

from realestate.lib.app_types import WORKFLOW_LABEL, ProjectSummary, WorkflowStatus
from realestate.lib.media import photo_url
from realestate.ui import theme
from realestate.ui.components import alert, badge, button, card, confirm, format_date, skeleton, workflow_select
from realestate.ui.layout import page_frame
from realestate.ui.pages.listings_new import create_new_listing_dialog
from realestate.ui.session import error_message, get_ctx, notify, require_user, toast

FILTERS = (
    ("all", "전체"),
    ("saved", WORKFLOW_LABEL["saved"]),
    ("in_progress", WORKFLOW_LABEL["in_progress"]),
    ("completed", WORKFLOW_LABEL["completed"]),
    ("deleted", WORKFLOW_LABEL["deleted"]),
)


def _sample_label(name: str) -> str:
    return name[:-5] if name.lower().endswith(".json") else name


@ui.page("/listings")
async def listings_page(request: Request, new: str | None = None) -> None:
    user = require_user(request)
    if user is None:
        return
    ctx = get_ctx()
    with page_frame("내 매물", user):
        st: dict[str, Any] = {"filter": "all", "query": "", "projects": None, "counts": None, "error": ""}

        def go_editor(pid: str) -> None:
            ui.navigate.to(f"/projects/{pid}")

        open_new = create_new_listing_dialog(user, go_editor)

        # ---------- 데이터 ----------
        def load(silent: bool = False) -> None:
            if not silent:
                st["projects"] = None
                list_view.refresh()
            try:
                r = ctx.store.list(user.id, None if st["filter"] == "all" else st["filter"])
                st["projects"] = [ProjectSummary.model_validate(p) for p in r["projects"]]
                st["counts"] = r["counts"]
                st["error"] = ""
            except Exception as e:  # noqa: BLE001
                st["error"] = error_message(e)
                if not silent:
                    st["projects"] = []
            filters_view.refresh()
            error_view.refresh()
            list_view.refresh()

        def create_sample(name: str) -> None:
            try:
                rec = ctx.store.create(user.id, {"sample": name})
            except Exception as e:  # noqa: BLE001
                notify(f"매물을 만들지 못했습니다: {error_message(e)}")
                return
            go_editor(rec.id)

        def change_status(p: ProjectSummary, status: WorkflowStatus) -> None:
            if p.workflowStatus == status:
                return
            try:
                ctx.store.set_status(user.id, p.id, status)
            except Exception as e:  # noqa: BLE001
                notify(f"작업 상태를 바꾸지 못했습니다: {error_message(e)}")
                load(silent=True)
                return
            load(silent=True)
            if status == "deleted":
                ui.notify(
                    f"‘{p.title}’을(를) 삭제 상태로 옮겼습니다",
                    position="bottom-right",
                    timeout=6000,
                    actions=[
                        {
                            "label": "되돌리기",
                            "handler": lambda: change_status(p.model_copy(update={"workflowStatus": "deleted"}), p.workflowStatus),
                        }
                    ],
                )

        async def purge(p: ProjectSummary) -> None:
            if not await confirm(
                f"‘{p.title}’과(와) 업로드한 사진이 완전히 지워지며 되돌릴 수 없습니다.",
                title="매물을 영구 삭제할까요?",
                confirm_label="영구 삭제",
                danger=True,
            ):
                return
            try:
                ctx.store.purge(user.id, p.id)
            except Exception as e:  # noqa: BLE001
                notify(f"영구 삭제하지 못했습니다: {error_message(e)}")
                return
            toast(f"‘{p.title}’을(를) 영구 삭제했습니다", "success")
            load(silent=True)

        # ---------- 머리말 ----------
        def sample_menu() -> None:
            names = ctx.store.sample_names()
            sample_btn = button("가상 샘플로 시작", icon="science", variant="outline", marker="sample-menu").props("icon-right=expand_more")
            with sample_btn:
                with ui.menu().classes("w-64").style("max-height: 20rem"):
                    ui.label("가상 테스트 데이터로 만든 매물은 게시할 수 없습니다.").classes("px-4 py-2 text-xs " + theme.MUTED)
                    ui.separator()
                    if names:
                        for s in names:
                            ui.menu_item(_sample_label(s), on_click=lambda _=None, s=s: create_sample(s)).mark(f"sample-{s}")
                    else:
                        ui.label("사용할 수 있는 샘플이 없습니다.").classes("px-4 py-3 text-sm " + theme.MUTED)

        def new_button() -> None:
            button("새 매물", icon="add", on_click=open_new, marker="new-listing")

        with ui.row().classes("w-full flex-wrap items-end justify-between gap-3"):
            with ui.column().classes("gap-0.5"):
                ui.label("내 매물").classes(theme.H1)
                ui.label("매물별로 작업 상태를 관리하고, 열어서 사진·검증·승인·MP4 내보내기를 진행하세요.").classes(
                    "text-sm " + theme.MUTED
                )
            with ui.row().classes("gap-2"):
                sample_menu()
                new_button()

        # ---------- 필터 ----------
        with ui.row().classes("w-full flex-wrap items-center justify-between gap-3"):

            @ui.refreshable
            def filters_view() -> None:
                counts = st["counts"] or {}
                with (
                    ui.tabs(value=st["filter"], on_change=lambda e: set_filter(e.value))
                    .props("dense align=left no-caps inline-label")
                    .props('aria-label="작업 상태 필터"')
                ):
                    for key, label in FILTERS:
                        with ui.tab(key, label=label).mark(f"filter-{key}"):
                            badge(str(counts.get(key, 0)), "secondary").props(f'aria-label="{counts.get(key, 0)}건"').classes("ml-1.5")

            def set_filter(v: str) -> None:
                if v == st["filter"]:
                    return
                st["filter"] = v
                load()

            filters_view()
            search = (
                ui.input(placeholder="제목 검색")
                .props('outlined dense clearable type=search aria-label="제목 검색"')
                .classes("w-full sm:w-64")
                .mark("search")
            )
            search.props("prepend-icon=search")

            def query_changed(e: Any) -> None:
                st["query"] = (e.value or "").strip().lower()
                list_view.refresh()

            search.on_value_change(query_changed)

        @ui.refreshable
        def error_view() -> None:
            if st["error"]:
                with alert("destructive", "매물 목록을 불러오지 못했습니다"):
                    ui.label(st["error"]).classes("text-sm")
                    button("다시 시도", variant="outline", small=True, on_click=lambda: load())

        error_view()

        # ---------- 목록 ----------
        with card("overflow-hidden"):

            @ui.refreshable
            def list_view() -> None:
                projects: list[ProjectSummary] | None = st["projects"]
                if projects is None:
                    with ui.column().classes("w-full gap-3 p-4").props('aria-busy="true" aria-label="불러오는 중"'):
                        for _ in range(4):
                            with ui.row().classes("w-full items-center gap-3 flex-nowrap"):
                                skeleton("size-12")
                                skeleton("h-4 flex-1")
                                skeleton("h-8 w-24")
                    return
                shown = [p for p in projects if not st["query"] or st["query"] in p.title.lower()]
                if not shown:
                    _empty(projects)
                    return
                with ui.element("div").classes("w-full overflow-x-auto"):
                    with ui.element("table").classes("w-full text-sm border-collapse").mark("listings-table"):
                        with ui.element("thead"), ui.element("tr").classes("bg-[#f5f7f9] text-left text-[#5c646f]"):
                            for h, cls in (
                                ("", "w-16 pl-4"),
                                ("제목", ""),
                                ("거래 · 가격", "hidden lg:table-cell"),
                                ("사진", "hidden md:table-cell text-right"),
                                ("승인", "hidden sm:table-cell"),
                                ("수정일", "hidden md:table-cell"),
                                ("작업 상태", ""),
                                ("", "w-12 pr-4"),
                            ):
                                with ui.element("th").classes(f"px-3 py-2 font-medium whitespace-nowrap {cls}").props("scope=col"):
                                    ui.label(h)
                        with ui.element("tbody"):
                            for p in shown:
                                _row(p)

            def _empty(all_projects: list[ProjectSummary]) -> None:
                with ui.column().classes("w-full items-center gap-3 px-6 py-14 text-center"):
                    with ui.element("div").classes("flex size-12 items-center justify-center rounded-full bg-[#eff2f5] " + theme.MUTED):
                        ui.icon("inbox").classes("text-2xl")
                    if all_projects:
                        ui.label(f"‘{st['query']}’ 제목의 매물이 없습니다.").classes("text-sm " + theme.MUTED)
                    elif st["filter"] == "all" and not st["error"]:
                        with ui.column().classes("items-center gap-1"):
                            ui.label("아직 등록한 매물이 없습니다").classes("font-medium")
                            ui.label("새 매물을 만들거나 가상 샘플로 화면을 먼저 살펴보세요.").classes("text-sm " + theme.MUTED)
                        with ui.row().classes("justify-center gap-2"):
                            new_button()
                            sample_menu()
                    else:
                        label = (
                            "표시할 매물이 없습니다."
                            if st["filter"] == "all"
                            else f"‘{WORKFLOW_LABEL[st['filter']]}’ 상태의 매물이 없습니다."
                        )
                        ui.label(label).classes("text-sm " + theme.MUTED)

            def _row(p: ProjectSummary) -> None:
                with ui.element("tr").classes("border-t border-[#e0e3e7] align-middle").mark(f"project-{p.id}"):
                    with ui.element("td").classes("py-3 pl-4 pr-3"):
                        if p.thumbnail:
                            ui.image(photo_url(p.thumbnail)).classes("size-12 rounded-md border border-[#e0e3e7] bg-[#eff2f5]").props(
                                "fit=cover loading=lazy"
                            )
                        else:
                            with (
                                ui.element("div")
                                .classes(
                                    "flex size-12 items-center justify-center rounded-md border border-[#e0e3e7] bg-[#eff2f5] "
                                    + theme.MUTED
                                )
                                .props('aria-label="대표 사진 없음"')
                            ):
                                ui.icon("hide_image").classes("text-base")
                    with ui.element("td").classes("max-w-[16rem] min-w-40 px-3 py-3"):
                        ui.link(p.title or "(제목 없음)", f"/projects/{p.id}").classes(
                            "font-medium underline-offset-4 hover:underline"
                        ).mark(f"open-{p.id}")
                        ui.label(p.priceText).classes("mt-1 text-xs lg:hidden " + theme.MUTED)
                        if p.isTestData:
                            with ui.element("div").classes("mt-1"):
                                badge("테스트 데이터", "warning", icon="science")
                    with ui.element("td").classes("hidden px-3 py-3 lg:table-cell"):
                        ui.label(p.priceText)
                    with ui.element("td").classes("hidden px-3 py-3 text-right tabular-nums md:table-cell"):
                        ui.label(f"{p.photoCount}장")
                    with ui.element("td").classes("hidden px-3 py-3 sm:table-cell"):
                        if p.approved:
                            badge("승인됨", "success", icon="verified_user")
                        else:
                            badge("미승인", "muted")
                    with ui.element("td").classes("hidden px-3 py-3 md:table-cell " + theme.MUTED):
                        ui.label(format_date(p.updatedAt))
                    with ui.element("td").classes("px-3 py-3"):
                        workflow_select(p.workflowStatus, lambda s, p=p: change_status(p, s), label=f"{p.title} 작업 상태")
                    with ui.element("td").classes("py-3 pl-3 pr-4"):
                        with (
                            ui.button(icon="more_horiz")
                            .props(f'flat round dense color=grey-8 aria-label="{p.title} 동작 메뉴"')
                            .mark(f"menu-{p.id}")
                        ):
                            with ui.menu().props("anchor=bottom\\ right self=top\\ right"):
                                ui.menu_item("열기", on_click=lambda _=None, i=p.id: go_editor(i))
                                if p.workflowStatus == "deleted":
                                    ui.menu_item("복원", on_click=lambda _=None, p=p: change_status(p, "saved")).mark(f"restore-{p.id}")
                                    ui.separator()
                                    ui.menu_item("영구 삭제", on_click=lambda _=None, p=p: purge(p)).classes("text-[#de2024]").mark(
                                        f"purge-{p.id}"
                                    )
                                else:
                                    ui.menu_item("삭제 상태로 이동", on_click=lambda _=None, p=p: change_status(p, "deleted")).mark(
                                        f"trash-{p.id}"
                                    )

            list_view()

        load()
        if new:
            open_new()
