"""화면 공용 위젯 (shadcn 풍). 모든 화면 모듈이 같은 모양을 쓰도록 여기에 모은다.

═══ 다른 화면 모듈(listings·editor)이 쓰는 계약 ═══

    async confirm(message, *, title='확인', confirm_label='확인', cancel_label='취소', danger=False) -> bool
        확인창(AlertDialog). 확인 True / 취소·닫기 False. 예) `if not await confirm('삭제할까요?', danger=True): return`
        (테스트 표식: 확인 버튼 marker='confirm-ok', 취소 버튼 marker='confirm-cancel')

    status_badge(status: WorkflowStatus) -> ui.label        작업 상태 배지(저장·진행중·완료·삭제; WorkflowBadge)
    workflow_select(value, on_change, *, label, disabled=False, classes='w-28') -> ui.select
        작업 상태 선택(WorkflowSelect). on_change(status: WorkflowStatus) 를 값이 바뀔 때 부른다.
    badge(text, variant='default', *, icon=None) -> ui.label
        variant: default|secondary|destructive|danger|outline|success|warning|info|muted. icon 은 Quasar 아이콘 이름.

    issue_cards(blocking_errors: list[Issue], warnings: list[Issue], on_goto: Callable[[str], None]) -> ui.dialog
        게시 차단 사유를 카드로 보여 주는 창(IssueCardsDialog). 만들기만 하고 열지 않는다 → `dlg = issue_cards(...); dlg.open()`.
        on_goto(tab) 는 ‘고치러 가기’ 를 눌렀을 때 창을 닫고 호출된다. tab 은 EditorTab 값 'listing'|'photos'|'compare'|'approval'|'preview'.
    issue_card_groups(blocking_errors, warnings, on_goto) -> None   창 없이 현재 컨테이너에 같은 카드 묶음을 그린다
    tab_of_issue(issue) -> str | None,  TAB_LABEL: dict[str, str]   (IssueCards.tsx 의 같은 이름)

    photo_attestation(project: Project, mutate: Callable[[Callable[[Project], Project]], None]) -> Callable[[Project], None]
        ‘사진 확인 (한 번만 체크)’ 카드(PhotoAttestation.tsx)를 현재 컨테이너에 그린다. 체크하면 mutate(fn) 을 부른다 —
        fn 은 Project → Project 변환(confirm_all_photos / clear_photo_confirmation)이며 적용은 편집 화면이 한다.
        돌려주는 함수 update(project) 를 편집 화면이 프로젝트가 바뀔 때마다 부르면 카드의 숫자·체크 상태가 갱신된다.
        (테스트 표식: 체크박스 marker='photo-attestation-check')

═══ 그 밖의 도우미 ═══
    alert(kind, title=None, message=None, *, icon=None) -> ui.column      kind: default|info|success|warning|destructive. `with alert(...)` 로 본문을 더 넣을 수 있다.
    card(classes='') / card_header(title, description=None, *, icon=None) / card_content(classes='')   Card·CardHeader·CardContent
    dialog_frame(title, description=None, *, width='max-w-md') -> 컨텍스트(ui.dialog)    `with dialog_frame('제목') as dlg:` 안에 본문을 넣고 dlg.open()
    field(label) -> ui.column,  hint(text),  text_input(...) -> ui.input,  button(...) -> ui.button,  set_busy(btn, busy)
    skeleton(classes), format_date_time(iso), format_date(iso), change_password_form(...)
"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Literal

from nicegui import ui

from realestate.lib.app_types import PASSWORD_MIN_LENGTH, WORKFLOW_LABEL, WORKFLOW_STATUSES, SessionUser, WorkflowStatus, password_problem
from realestate.lib.issues import APPROVAL_STEP_CODES, split_issues
from realestate.lib.photo_attestation import PHOTO_ATTESTATION_ITEMS, attestation_state, clear_photo_confirmation, confirm_all_photos
from realestate.lib.schema import Project
from realestate.lib.validate import Issue
from realestate.ui import theme
from realestate.ui.session import error_message, get_ctx, page_request, session_token, toast

__all__ = [
    "APPROVAL_STEP_CODES",
    "TAB_LABEL",
    "WORKFLOW_VARIANT",
    "alert",
    "badge",
    "button",
    "card",
    "card_content",
    "card_header",
    "change_password_form",
    "confirm",
    "dialog_frame",
    "field",
    "format_date",
    "format_date_time",
    "hint",
    "issue_card_groups",
    "issue_cards",
    "photo_attestation",
    "set_busy",
    "skeleton",
    "split_issues",
    "status_badge",
    "tab_of_issue",
    "text_input",
    "workflow_select",
]

BadgeVariant = Literal["default", "secondary", "destructive", "danger", "outline", "success", "warning", "info", "muted"]
ButtonVariant = Literal["default", "outline", "ghost", "destructive"]
AlertKind = Literal["default", "info", "success", "warning", "destructive"]
EditorTab = Literal["listing", "photos", "compare", "approval", "preview"]

_BADGE_BASE = "inline-flex w-fit shrink-0 items-center justify-center gap-1 overflow-hidden rounded-md border px-2 py-0.5 text-xs font-medium whitespace-nowrap"
_BADGE: dict[str, str] = {
    "default": "border-transparent bg-[#2256bb] text-white",
    "secondary": "border-transparent bg-[#eff2f5] text-[#182846]",
    "destructive": "border-transparent bg-[#de2024] text-white",
    "danger": "border-transparent bg-[#de2024]/10 text-[#de2024]",
    "outline": "border-[#e0e3e7] text-[#131922]",
    "success": "border-transparent bg-[#007e46]/15 text-[#007e46]",
    "warning": "border-transparent bg-[#b07100]/20 text-[#7a4f00]",
    "info": "border-transparent bg-[#2256bb]/10 text-[#2256bb]",
    "muted": "border-transparent bg-[#eff2f5] text-[#5c646f]",
}


def badge(text: str, variant: BadgeVariant = "default", *, icon: str | None = None) -> ui.label:
    el = ui.label().classes(f"{_BADGE_BASE} {_BADGE[variant]}")
    with el:
        if icon:
            ui.icon(icon).classes("text-xs")
        ui.label(text).classes("contents")
    return el


WORKFLOW_VARIANT: dict[str, BadgeVariant] = {"saved": "muted", "in_progress": "info", "completed": "success", "deleted": "danger"}


def status_badge(status: WorkflowStatus) -> ui.label:
    return badge(WORKFLOW_LABEL[status], WORKFLOW_VARIANT[status])


def workflow_select(
    value: WorkflowStatus,
    on_change: Callable[[WorkflowStatus], Any],
    *,
    label: str,
    disabled: bool = False,
    classes: str = "w-28",
) -> ui.select:
    options = {s: WORKFLOW_LABEL[s] for s in WORKFLOW_STATUSES}
    sel = (
        ui.select(options, value=value, on_change=lambda e: on_change(e.value))
        .props(f'dense outlined options-dense aria-label="{label}"')
        .classes(classes)
    )
    sel.enabled = not disabled
    sel.mark("workflow-select")
    return sel


# ---------- 기본 부품 ----------
_ALERT: dict[str, tuple[str, str]] = {
    "default": ("border-[#e0e3e7] bg-white text-[#131922]", "info"),
    "info": ("border-[#2256bb]/30 bg-[#2256bb]/5 text-[#182846]", "info"),
    "success": ("border-[#007e46]/30 bg-[#007e46]/5 text-[#005a32]", "check_circle"),
    "warning": ("border-[#b07100]/40 bg-[#b07100]/10 text-[#6b4500]", "error_outline"),
    "destructive": ("border-[#de2024]/30 bg-[#de2024]/5 text-[#b4181b]", "error_outline"),
}


def alert(kind: AlertKind = "default", title: str | None = None, message: str | None = None, *, icon: str | None = None) -> ui.column:
    """shadcn Alert. 돌려주는 컬럼(본문 영역)에 `with` 로 내용을 더 넣을 수 있다."""
    cls, default_icon = _ALERT[kind]
    row = ui.row().classes(f"w-full flex-nowrap items-start gap-3 rounded-lg border px-4 py-3 text-sm {cls}")
    row.props('role="alert"')
    with row:
        if icon or kind != "default":
            ui.icon(icon or default_icon).classes("mt-0.5 text-base shrink-0")
        body = ui.column().classes("min-w-0 flex-1 gap-1")
        with body:
            if title:
                ui.label(title).classes("font-medium leading-snug")
            if message:
                ui.label(message).classes("leading-relaxed whitespace-pre-wrap")
    return body


def card(classes: str = "") -> ui.column:
    return ui.column().classes(f"w-full gap-0 {theme.CARD} {classes}")


def card_header(title: str, description: str | None = None, *, icon: str | None = None) -> ui.row:
    """카드 머리말. 제목 줄(ui.row)을 돌려주므로 `with` 로 배지를 덧붙일 수 있다."""
    with ui.column().classes("w-full gap-1.5 px-6 pt-6 pb-0"):
        row = ui.row().classes("items-center gap-2")
        with row:
            if icon:
                ui.icon(icon).classes("text-xl")
            ui.label(title).classes("font-semibold leading-none")
        if description:
            ui.label(description).classes(theme.MUTED + " text-sm leading-relaxed")
    return row


def card_content(classes: str = "") -> ui.column:
    return ui.column().classes(f"w-full gap-4 px-6 py-6 {classes}")


def field(label: str) -> ui.column:
    """라벨이 위에 있는 입력 묶음. `with field('아이디'): text_input(...); hint('설명')`"""
    col = ui.column().classes("w-full gap-1.5")
    with col:
        ui.label(label).classes(theme.LABEL)
    return col


def hint(text: str) -> ui.label:
    return ui.label(text).classes(theme.HINT)


def text_input(
    value: str = "",
    *,
    placeholder: str | None = None,
    password: bool = False,
    marker: str | None = None,
    classes: str = "w-full",
    autocomplete: str | None = None,
    on_enter: Callable[[], Any] | None = None,
) -> ui.input:
    el = ui.input(value=value, placeholder=placeholder, password=password).props("outlined dense").classes(classes)
    if autocomplete:
        el.props(f'autocomplete="{autocomplete}"')
    if marker:
        el.mark(marker)
    if on_enter:
        el.on("keydown.enter", lambda _: on_enter())
    return el


def button(
    text: str = "",
    *,
    on_click: Callable[..., Any] | None = None,
    variant: ButtonVariant = "default",
    icon: str | None = None,
    marker: str | None = None,
    classes: str = "",
    small: bool = False,
) -> ui.button:
    b = (
        ui.button(text, icon=icon, on_click=on_click)
        .props("no-caps unelevated" + (" dense" if small else ""))
        .classes(f"h-9 px-4 {classes}")
    )
    if variant == "outline":
        b.props("color=white text-color=dark").classes("re-btn-outline")
    elif variant == "ghost":
        b.props("flat color=dark").classes("re-btn-ghost")
    elif variant == "destructive":
        b.props("color=negative")
    if marker:
        b.mark(marker)
    return b


def set_busy(btn: ui.button, busy: bool) -> None:
    """Quasar 의 loading 상태: 스피너를 보이고 클릭을 막는다."""
    if busy:
        btn.props(add="loading")
    else:
        btn.props(remove="loading")


def skeleton(classes: str = "h-10 w-full") -> ui.skeleton:
    return ui.skeleton().classes(f"rounded-md {classes}")


@contextmanager
def dialog_frame(title: str, description: str | None = None, *, width: str = "max-w-md", persistent: bool = False) -> Iterator[ui.dialog]:
    """Dialog + 머리말. with 블록 안에서 만든 요소가 본문이 된다."""
    dlg = ui.dialog()
    if persistent:
        dlg.props("persistent")
    with dlg, ui.card().classes(f"w-full {width} gap-4 p-6 rounded-xl"):
        with ui.column().classes("w-full gap-1.5"):
            ui.label(title).classes("text-lg font-semibold leading-none")
            if description:
                ui.label(description).classes(theme.MUTED + " text-sm leading-relaxed")
        yield dlg


async def confirm(
    message: str, *, title: str = "확인", confirm_label: str = "확인", cancel_label: str = "취소", danger: bool = False
) -> bool:
    dlg = ui.dialog()
    with dlg, ui.card().classes("w-full max-w-md gap-4 p-6 rounded-xl"):
        ui.label(title).classes("text-lg font-semibold leading-none")
        ui.label(message).classes(theme.MUTED + " text-sm leading-relaxed whitespace-pre-wrap")
        with ui.row().classes("w-full justify-end gap-2"):
            button(cancel_label, variant="outline", on_click=lambda: dlg.submit(False), marker="confirm-cancel")
            button(confirm_label, variant="destructive" if danger else "default", on_click=lambda: dlg.submit(True), marker="confirm-ok")
    dlg.open()
    result = await dlg
    dlg.delete()
    return result is True


# ---------- 날짜 ----------
def _parse(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return d.astimezone() if d.tzinfo else d


def format_date_time(iso: str | None) -> str:
    """ko-KR 형식(2026. 12. 31. 22:31). 없으면 '-', 해석할 수 없으면 원문."""
    if not iso:
        return "-"
    d = _parse(iso)
    return f"{d.year}. {d.month:02d}. {d.day:02d}. {d.hour:02d}:{d.minute:02d}" if d else iso


def format_date(iso: str | None) -> str:
    if not iso:
        return "-"
    d = _parse(iso)
    return f"{d.year}. {d.month:02d}. {d.day:02d}." if d else iso


# ---------- 비밀번호 변경 ----------
async def _maybe_await(r: object) -> None:
    if inspect.isawaitable(r):
        await r


def change_password_form(
    on_changed: Callable[[SessionUser], Awaitable[None] | None],
    on_cancel: Callable[[], Any] | None = None,
    submit_label: str = "비밀번호 변경",
    marker_prefix: str = "pw",
) -> None:
    """현재/새/확인 비밀번호 입력 (ChangePasswordForm.tsx). Enter 로 제출한다. 성공하면 on_changed(바뀐 사용자) 를 부른다.
    테스트 표식: {marker_prefix}-current / -new / -confirm / -submit / -cancel (사용자 메뉴의 대화상자는 'menu-pw')"""
    busy = False

    async def submit() -> None:
        nonlocal busy
        if busy:
            return
        current, nxt, confirm_pw = cur.value or "", new.value or "", again.value or ""
        problem = password_problem(nxt)
        if not current:
            return show("현재 비밀번호를 입력하세요")
        if problem:
            return show(problem)
        if nxt != confirm_pw:
            return show("새 비밀번호와 확인 입력이 다릅니다")
        if nxt == current:
            return show("새 비밀번호는 현재 비밀번호와 달라야 합니다")
        busy = True
        set_busy(submit_btn, True)
        show("")
        try:
            req = page_request()
            user = get_ctx().auth.get_session(session_token(req))
            if user is None:
                return show("로그인이 필요합니다")
            changed = await asyncio.to_thread(get_ctx().auth.change_password, user.id, current, nxt, session_token(req))
        except Exception as e:  # noqa: BLE001 - AuthError(약한 비밀번호·현재 비밀번호 불일치 등)의 메시지를 그대로 보인다
            show(error_message(e))
            return
        finally:
            busy = False
            set_busy(submit_btn, False)
        toast("비밀번호를 변경했습니다", "success")
        for el in (cur, new, again):
            el.set_value("")
        await _maybe_await(on_changed(changed))

    def show(msg: str) -> None:
        error_box.set_visibility(bool(msg))
        error_label.set_text(msg)

    with ui.column().classes("w-full gap-4"):
        with field("현재 비밀번호"):
            cur = text_input(password=True, marker=f"{marker_prefix}-current", autocomplete="current-password", on_enter=submit)
        with field("새 비밀번호"):
            new = text_input(password=True, marker=f"{marker_prefix}-new", autocomplete="new-password", on_enter=submit)
            hint(f"영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상 입력하세요.")
        with field("새 비밀번호 확인"):
            again = text_input(password=True, marker=f"{marker_prefix}-confirm", autocomplete="new-password", on_enter=submit)
        with ui.column().classes("w-full") as error_box:
            with alert("destructive"):
                error_label = ui.label().classes("leading-relaxed")
        error_box.set_visibility(False)
        with ui.row().classes("w-full justify-end gap-2"):
            if on_cancel:
                button("취소", variant="outline", on_click=on_cancel, marker=f"{marker_prefix}-cancel")
            submit_btn = button(submit_label, on_click=submit, marker=f"{marker_prefix}-submit")


# ---------- 검증 항목 카드 ----------
TAB_LABEL: dict[str, str] = {
    "listing": "매물·사무소",
    "photos": "사진",
    "compare": "주변 매물 비교",
    "approval": "검증·승인·내보내기",
    "preview": "미리보기",
}


def tab_of_issue(issue: Issue) -> str | None:
    """검증 항목의 field 경로로 고칠 수 있는 탭을 찾는다"""
    f = issue.field or ""
    if f.startswith(("listing", "office")):
        return "listing"
    if f.startswith("photos"):
        return "photos"
    if f.startswith("comparison"):
        return "compare"
    if f.startswith("approval"):
        return "approval"
    return None


_TONE = {
    "error": ("border-[#de2024]/40 bg-[#de2024]/5", "text-[#de2024]", "report"),
    "approval": ("border-[#2256bb]/30 bg-[#2256bb]/5", "text-[#2256bb]", "fact_check"),
    "warn": ("border-[#b07100]/40 bg-[#b07100]/10", "text-[#b07100]", "warning"),
}


def _issue_card(issue: Issue, kind: str, on_goto: Callable[[str], None]) -> None:
    tab = tab_of_issue(issue)
    tone, icon_tone, icon = _TONE[kind]
    with (
        ui.row()
        .classes(f"w-full flex-nowrap items-start gap-3 rounded-lg border p-3 {tone}")
        .props(f'data-testid="issue-card" data-code="{issue.code}"')
    ):
        ui.icon(icon).classes(f"mt-0.5 text-xl shrink-0 {icon_tone}")
        with ui.column().classes("min-w-0 flex-1 gap-1.5"):
            ui.label(issue.message).classes("text-sm font-medium leading-relaxed")
            with ui.row().classes(f"items-center gap-2 text-xs {theme.MUTED}"):
                if tab:
                    badge(TAB_LABEL[tab], "muted")
                if issue.manualReview:
                    badge("수동 검토 필요", "warning")
                ui.label(issue.code).classes("font-mono rounded bg-[#eff2f5] px-1 py-0.5")
        if tab:
            button("고치러 가기", variant="outline", small=True, on_click=lambda t=tab: on_goto(t), classes="shrink-0 self-center").props(
                "icon-right=arrow_forward"
            )


def _group(title: str, issues: list[Issue], kind: str, on_goto: Callable[[str], None], note: str | None = None) -> None:
    if not issues:
        return
    with ui.column().classes("w-full gap-2"):
        with ui.row().classes("items-baseline gap-1.5"):
            ui.label(title).classes("text-sm font-semibold")
            ui.label(f"({len(issues)})").classes("text-sm " + theme.MUTED)
        if note:
            ui.label(note).classes(theme.HINT)
        for i in issues:
            _issue_card(i, kind, on_goto)


def issue_card_groups(blocking_errors: list[Issue], warnings: list[Issue], on_goto: Callable[[str], None]) -> None:
    sp = split_issues(blocking_errors)
    _group("차단 사유", sp.blocking, "error", on_goto)
    _group(
        "승인 단계에서 해결",
        sp.approval,
        "approval",
        on_goto,
        "다른 차단 사유를 모두 해결한 뒤 ‘검증·승인·내보내기’ 탭에서 담당 개업공인중개사가 승인합니다.",
    )
    _group("경고·수동 검토", warnings, "warn", on_goto, "게시를 막지는 않지만 담당자가 직접 확인해야 하는 항목입니다.")


def issue_cards(blocking_errors: list[Issue], warnings: list[Issue], on_goto: Callable[[str], None]) -> ui.dialog:
    sp = split_issues(blocking_errors)
    dlg = ui.dialog()

    def goto(tab: str) -> None:
        dlg.close()
        on_goto(tab)

    with dlg, ui.card().classes("w-full max-w-3xl gap-4 p-6 rounded-xl").style("max-height: 85vh; overflow-y: auto"):
        with ui.column().classes("w-full gap-1.5"):
            ui.label(f"게시 전 차단 사유 {len(sp.blocking)}건").classes("text-lg font-semibold leading-none")
            ui.label(
                "아래 항목을 해결해야 게시용 MP4를 만들 수 있습니다. 검토용(워터마크) 미리보기는 차단과 상관없이 만들 수 있습니다. 이 검증은 적법성이나 적정 가격을 보증하지 않습니다."
            ).classes(theme.MUTED + " text-sm leading-relaxed")
        if not sp.blocking:
            ui.label("데이터 수정이 필요한 차단 사유가 없습니다.").classes("text-sm text-[#007e46]")
        issue_card_groups(blocking_errors, warnings, goto)
    return dlg


# ---------- 사진 확인 ----------
def photo_attestation(project: Project, mutate: Callable[[Callable[[Project], Project]], None]) -> Callable[[Project], None]:
    def by_name(p: Project) -> str:
        return p.office.brokerName.strip()

    state: dict[str, Project] = {"project": project}

    def on_toggle(e: Any) -> None:
        p = state["project"]
        s = attestation_state(p)
        if e.value == s.checked:
            return
        if e.value:
            mutate(lambda cur: confirm_all_photos(cur, by_name(cur), date.today().isoformat()))
        else:
            mutate(clear_photo_confirmation)

    with (
        ui.column()
        .classes("w-full my-3 gap-3 rounded-lg border-2 border-[#2256bb]/40 bg-[#2256bb]/5 p-4")
        .props('data-testid="photo-attestation"')
    ):
        with ui.row().classes("items-center gap-2 font-semibold"):
            ui.icon("verified_user").classes("text-xl text-[#2256bb]")
            ui.label("사진 확인 (한 번만 체크)")
        ui.label(
            "영상에 쓰는 사진 전체에 대해 아래 내용을 확인해야 게시용 영상을 만들 수 있습니다. 앱이 사진을 대신 검토하지 않으며 확인 책임은 담당 개업공인중개사에게 있습니다."
        ).classes("text-sm " + theme.MUTED)
        with ui.element("ul").classes("list-disc space-y-1 pl-5 text-sm leading-relaxed"):
            for t in PHOTO_ATTESTATION_ITEMS:
                with ui.element("li"):
                    ui.label(t)
        warn_box = ui.column().classes("w-full")
        with warn_box:
            warn_body = alert("warning")
            with warn_body:
                warn_label = ui.label().classes("leading-relaxed")
        with ui.row().classes("w-full flex-nowrap items-start gap-3"):
            check = ui.checkbox(on_change=on_toggle).props('aria-label="위 내용을 모두 확인했습니다" dense').classes("mt-0.5")
            check.mark("photo-attestation-check")
            with ui.row().classes("items-baseline gap-0 text-sm font-medium"):
                summary = ui.label().classes("")
                status = ui.label().classes("ml-2")

    def update(p: Project) -> None:
        state["project"] = p
        s = attestation_state(p)
        disabled = s.total == 0 or (len(s.blocked) > 0 and not s.checked)
        warn_box.set_visibility(bool(s.blocked))
        warn_label.set_text(
            f"‘개인정보 노출 있음’ 또는 생성형 보정으로 표시된 사진 {len(s.blocked)}장({', '.join(x.photoId for x in s.blocked)})이 있어 확인할 수 없습니다. "
            "해당 사진의 ‘영상에 사용’을 해제하거나 사진을 교체하세요."
        )
        check.set_enabled(not disabled)
        check.set_value(s.checked)
        summary.set_text(f"위 내용을 영상용 사진 {s.total}장 모두에 대해 확인했습니다.")
        status.set_text(
            "영상에 사용할 사진이 없습니다"
            if s.total == 0
            else f"확인 완료 ({s.confirmed}/{s.total}장)"
            if s.checked
            else f"확인 전 ({s.confirmed}/{s.total}장)"
        )
        status.classes(replace="ml-2 " + ("text-emerald-600" if s.checked else "text-amber-600"))

    update(project)
    return update
