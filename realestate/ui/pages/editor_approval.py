"""편집 화면 ‘검증·승인·내보내기’ 탭 (ApprovalTab.tsx). MP4 렌더 작업은 서비스(ctx.jobs)를 직접 부른다."""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from nicegui import ui

from realestate.lib.approval import VERSION_LABEL, changed_versions, create_approval
from realestate.lib.export_guard import ExportBlockedError, ExportMode, plan_render
from realestate.lib.photo_attestation import attestation_state
from realestate.lib.validate import Issue
from realestate.server.render_jobs import issue_json
from realestate.ui.components import alert, badge, button
from realestate.ui.pages._widgets import grid, labeled, link, note, ok_text, row, section, warn_text
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.pages.editor_youtube import build_youtube_section
from realestate.ui.session import error_message

APPROVABLE_WITH = ("NOT_APPROVED", "APPROVAL_INVALIDATED", "TEST_DATA", "APPROVER_MISMATCH")
POLL_SEC = 1.0
MAX_POLL_FAILURES = 10


def issue_list(title: str, issues: list[Issue], kind: str) -> None:
    """차단 사유·경고 목록 (IssueList)"""
    if not issues:
        return
    with alert("destructive" if kind == "error" else "warning", f"{title} ({len(issues)})"):
        for i in issues:
            with ui.row().classes("items-center gap-2 leading-relaxed"):
                ui.label(i.code).classes("font-mono text-xs rounded bg-black/5 px-1 py-0.5")
                ui.label(i.message).classes("text-sm" + (" whitespace-pre-wrap" if kind == "error" else ""))
                if i.manualReview:
                    badge("수동 검토 필요", "warning")


async def run_render(state: EditorState, mode: ExportMode) -> None:
    """저장 → 렌더 작업 시작 → 끝날 때까지 진행률을 갱신한다 (화면이 바뀌어도 계속 돈다)"""
    s = state.ui
    s["blocked"] = None
    _notify_job(state)
    saved = await state.save()
    if saved is None:
        return
    project = await state.saved_project()
    if project is None:
        return
    try:
        job = state.ctx.jobs.start(state.user.id, state.id, project, mode)
    except ExportBlockedError as e:
        v = e.plan.validation
        lines = "\n".join(f"- [{b['code']}] {b['message']}" for b in (issue_json(i) for i in v.blockingErrors))
        s["blocked"] = f"{e.plan.blockedReason or '내보내기가 차단되었습니다'}" + (f"\n{lines}" if lines else "")
        s["job"] = None
        _notify_job(state)
        return
    except Exception as e:  # noqa: BLE001 - 429 TOO_MANY_JOBS 등 서비스 오류는 그대로 보여 준다
        s["blocked"] = error_message(e)
        s["job"] = None
        _notify_job(state)
        return
    s["job"] = {"mode": mode, "status": "running", "progress": 0}
    _notify_job(state)
    failures = 0
    while True:
        await asyncio.sleep(POLL_SEC)
        j = state.ctx.jobs.get(state.user.id, job.id)
        if j is None:
            failures += 1
            if failures >= MAX_POLL_FAILURES:
                s["blocked"] = "작업이 없습니다"
                s["job"] = None
                _notify_job(state)
                return
            continue
        s["job"] = {"mode": mode, "status": j.status, "progress": j.progress, "file": j.file, "error": j.error}
        _notify_job(state)
        if j.status not in ("running", "queued"):
            reload = s.get("yt_reload")
            if reload:
                reload()
            return


def _notify_job(state: EditorState) -> None:
    cb = state.ui.get("job_refresh")
    if cb:
        try:
            cb()
        except Exception:  # noqa: BLE001, S110 - 이미 닫힌 화면의 갱신 실패는 무시한다
            pass


def build_approval_tab(state: EditorState, rerender: Callable[[], None]) -> None:
    project = state.project
    ls = project.listing
    ui_state: dict[str, Any] = state.ui.setdefault(
        "approval", {"typed": "", "note": "", "facts": False, "compare": False, "noGuarantee": False}
    )
    plan = plan_render(project, "publish", datetime.now(UTC))
    photo_state = attestation_state(project)
    blocking, warnings = plan.validation.blockingErrors, plan.validation.warnings
    changed = changed_versions(project)
    closed = ls.status in ("CONTRACT_COMPLETED", "REQUEST_WITHDRAWN")

    if closed:
        with alert("destructive"):
            with ui.row().classes("items-baseline gap-1"):
                ui.label(
                    f"이 매물은 {'계약이 완료' if ls.status == 'CONTRACT_COMPLETED' else '중개의뢰가 철회'}되었습니다. 게시용 내보내기는 차단됩니다."
                )
                ui.label("이미 게시한 영상·설명란이 있다면 담당자가 수정 또는 삭제 여부를 확인하세요.").classes("font-bold")

    with section(
        "게시 전 검증",
        "이 검증은 적법성이나 적정 가격을 보증하지 않습니다. 확인하지 못한 예외는 ‘수동 검토 필요’로 표시되며 담당 개업공인중개사가 직접 확인해야 합니다.",
    ):
        if not blocking:
            ok_text("차단 사유가 없습니다.")
        issue_list("차단 사유", blocking, "error")
        issue_list("경고·수동 검토", warnings, "warn")

    with section(
        "담당 개업공인중개사 최종 승인",
        "승인은 현재 매물 정보·사진·비교 자료·조건의 버전에 대해서만 유효합니다. 가격·사진·거래 상태·비교 자료·조건이 바뀌면 자동으로 무효가 됩니다. "
        "(승인자 확인은 성명 입력으로 갈음하며 본인 확인은 사람이 해야 합니다.)",
    ):
        if project.approval:
            rec = f"승인 기록: {project.approval.approvedBy} · {project.approval.approvedAt} "
            if changed:
                warn_text(rec + f"— 변경됨({', '.join(VERSION_LABEL[k] for k in changed)}): 무효")
            else:
                ok_text(rec + "— 유효")
        else:
            warn_text("승인 전입니다. 승인 전에는 ‘검토용 · 게시 금지’ 워터마크가 있는 미리보기만 만들 수 있습니다.")
        if ls.isTestData:
            note("테스트 데이터는 승인해도 항상 ‘테스트용 · 게시 금지’가 유지됩니다.")

        def can_approve() -> bool:
            only_approvable = all(e.code in APPROVABLE_WITH for e in blocking)
            typed = ui_state["typed"].strip()
            return (
                only_approvable
                and typed == project.office.brokerName.strip()
                and bool(typed)
                and ui_state["facts"]
                and ui_state["compare"]
                and ui_state["noGuarantee"]
            )

        def sync_button() -> None:
            approve_btn.set_enabled(can_approve())

        def check(label: str, key: str) -> None:
            def changed_(e: Any) -> None:
                ui_state[key] = bool(e.value)
                sync_button()

            ui.checkbox(label, value=ui_state[key], on_change=changed_).props("dense").classes("text-sm leading-snug").mark(f"ack-{key}")

        with ui.column().classes("w-full gap-3"):
            check("매물 정보와 중개사무소 정보가 사실과 같음을 확인했습니다", "facts")
            if photo_state.checked:
                ok_text(f"사진 확인 완료 ({photo_state.confirmed}/{photo_state.total}장, 사진 탭에서 한 번에 확인)")
            else:
                warn_text("사진 확인이 끝나지 않았습니다. 사진 탭 위쪽의 ‘사진 확인’을 체크하세요.")
            check("비교 자료의 출처·권한·조건을 확인했으며 우위 표현을 쓰지 않습니다", "compare")
            check("이 앱이 적법성이나 적정 가격을 보증하지 않음을 이해합니다", "noGuarantee")
        with grid("sm:grid-cols-2"):
            with labeled(f"승인자 성명 (개업공인중개사 {project.office.brokerName or '(미입력)'} 와 일치)"):

                def typed_changed(e: Any) -> None:
                    ui_state["typed"] = e.value or ""
                    sync_button()

                ui.input(value=ui_state["typed"], on_change=typed_changed).props('outlined dense aria-label="승인자 성명"').classes(
                    "w-full"
                ).mark("approver-name")
            with labeled("메모(선택)"):
                ui.input(value=ui_state["note"], on_change=lambda e: ui_state.__setitem__("note", e.value or "")).props(
                    'outlined dense aria-label="승인 메모"'
                ).classes("w-full")

        def approve() -> None:
            base = project.model_copy(update={"approval": None})
            state.replace(project.model_copy(update={"approval": create_approval(base, ui_state["typed"].strip(), ui_state["note"])}))
            rerender()

        def cancel_approval() -> None:
            state.replace(project.model_copy(update={"approval": None}))
            rerender()

        with row():
            approve_btn = button("승인", on_click=approve, marker="approve")
            if project.approval:
                button("승인 취소", variant="destructive", on_click=cancel_approval, marker="approval-cancel")
        sync_button()
        if not can_approve() and any(e.code not in APPROVABLE_WITH for e in blocking):
            note("승인 외의 차단 사유를 먼저 해결해야 승인할 수 있습니다.")

    with section("MP4 내보내기 (1080×1920 · 30fps · H.264 · 배경 음악·아나운서 음성 선택 가능)"):
        with row():
            button("검토용 MP4 (워터마크 포함)", variant="outline", on_click=lambda: run_render(state, "review"), marker="render-review")
            pub = button("게시용 MP4 내보내기", on_click=lambda: run_render(state, "publish"), marker="render-publish")
            pub.set_enabled(plan.allowed)
            if not plan.allowed:
                pub.tooltip("차단 사유가 있어 게시용으로 내보낼 수 없습니다")
            note(f"예상 길이 {plan.storyboard.seconds:.1f}초")
        for w in plan.storyboard.warnings:
            warn_text(w)

        @ui.refreshable
        def job_view() -> None:
            blocked = state.ui.get("blocked")
            job = state.ui.get("job")
            if blocked:
                with alert("destructive").classes("whitespace-pre-wrap"):
                    ui.label(blocked).classes("text-sm whitespace-pre-wrap").mark("render-blocked")
            if job:
                label = "게시용" if job["mode"] == "publish" else "검토용"
                st = job["status"]
                pct = round(job["progress"] * 100)
                text = (
                    "대기 중 (앞선 렌더가 끝나면 시작합니다)"
                    if st == "queued"
                    else f"진행 중 {pct}%"
                    if st == "running"
                    else "완료"
                    if st == "done"
                    else f"실패 — {job.get('error')}"
                )
                with ui.column().classes("w-full gap-2 my-1").props('role="status"'):
                    with ui.row().classes("items-center gap-2 text-sm"):
                        ui.label(f"{label} 렌더: {text}").mark("render-status")
                        if job.get("file"):
                            link(f"{job['file']} 열기", f"/api/out/{job['file']}", new_tab=True).mark("render-file")
                    if st == "running":
                        ui.linear_progress(value=job["progress"], show_value=False).classes("w-full max-w-md").props("rounded size=8px")

        job_view()
        state.ui["job_refresh"] = job_view.refresh

    build_youtube_section(state)
