"""편집 화면의 상태: 편집 중인 매물(Project), 저장 여부, 승인 무효화, 저장 호출.

React 의 EditorPage 상태(project/dirty/saving/workflowStatus)와 같은 규칙이다.
- 입력은 경로(예: 'listing.floor.currentFloor')로 바꾼다. 값이 스키마에 맞지 않으면 바꾸지 않고 오류 문구를 돌려준다.
- 가격·사진·거래 상태·비교 자료·조건이 바뀌어 승인 대상 버전이 달라지면 기존 승인을 즉시 무효화한다.
- 저장은 서버와 같은 검증(ProjectStore.save)을 거치고, 저장 안 된 변경이 있으면 dirty 이다.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from realestate.lib.app_types import SessionUser, WorkflowStatus
from realestate.lib.approval import invalidate_approval_if_changed
from realestate.lib.issues import split_issues
from realestate.lib.schema import Project, parse_project
from realestate.lib.validate import ValidationResult, validate_listing_for_export
from realestate.server.context import AppContext
from realestate.ui.session import error_message

Notify = Callable[[str], None]


def get_in(obj: Any, path: str) -> Any:
    for k in path.split("."):
        if isinstance(obj, dict):
            obj = obj.get(k)
        elif isinstance(obj, list) and k.isdigit() and int(k) < len(obj):
            obj = obj[int(k)]
        else:
            return None
    return obj


def set_in(obj: dict[str, Any], path: str, value: Any) -> None:
    keys = path.split(".")
    cur = obj
    for k in keys[:-1]:
        nxt = cur.get(k)
        if not isinstance(nxt, dict):
            nxt = cur[k] = {}
        cur = nxt
    cur[keys[-1]] = value


def friendly_validation_error(e: ValidationError) -> str:
    err = e.errors()[0]
    if err["type"] == "string_pattern_mismatch":
        return "YYYY-MM-DD 형식이어야 합니다"
    return err["msg"]


class EditorState:
    def __init__(
        self, ctx: AppContext, user: SessionUser, project_id: str, project: Project, workflow_status: WorkflowStatus, notify: Notify
    ) -> None:
        self.ctx = ctx
        self.user = user
        self.id = project_id
        self.project = project
        self.workflow_status: WorkflowStatus = workflow_status
        self.dirty = False
        self.saving = False
        self.alarm_on = False
        self.notify = notify
        # 입력 칸에 적혀 있지만 스키마에 맞지 않아 아직 반영하지 못한 값 (경로 -> 오류 문구). 저장 전에 모두 해결해야 한다.
        self.invalid: dict[str, str] = {}
        self._listeners: list[Callable[[], None]] = []
        self._keyed: dict[str, Callable[[], None]] = {}
        self._validation: tuple[Project, ValidationResult] | None = None
        # 저장 직후 호출자가 할 일 (저장된 매물, 승인 무효화 여부)
        self.on_saved: Callable[[Project, bool], None] | None = None
        # 탭이 다시 그려져도 남아야 하는 화면 상태 (예: 비교 탭의 선택·가져오기 미리보기)
        self.ui: dict[str, Any] = {}

    # ---------- 알림 ----------
    def subscribe(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def listen(self, key: str, fn: Callable[[], None]) -> None:
        """키마다 하나만 두는 구독 (탭을 다시 그릴 때 이전 화면의 구독을 대체한다)"""
        self._keyed[key] = fn

    def emit(self) -> None:
        for fn in list(self._listeners):
            fn()
        for fn in list(self._keyed.values()):
            fn()

    # ---------- 읽기 ----------
    @property
    def validation(self) -> ValidationResult:
        """게시 검증 결과 (프로젝트가 바뀔 때만 다시 계산한다)"""
        cached = self._validation
        if cached is None or cached[0] is not self.project:
            cached = self._validation = (self.project, validate_listing_for_export(self.project, datetime.now(UTC)))
        return cached[1]

    @property
    def issue_count(self) -> int:
        return len(split_issues(self.validation.blockingErrors).blocking)

    def get(self, path: str) -> Any:
        return get_in(self.project.model_dump(mode="python"), path)

    # ---------- 변경 ----------
    def replace(self, nxt: Project) -> None:
        """새 매물로 바꾼다. 승인 대상이 달라지면 승인을 무효화하고 알린다."""
        if nxt == self.project:
            return
        q = invalidate_approval_if_changed(nxt)
        if nxt.approval and not q.approval:
            self.notify("승인 이후 데이터가 변경되어 기존 승인이 무효화되었습니다. 다시 승인하세요.")
        self.project = q
        self.dirty = True
        self.emit()

    def update(self, path: str, value: Any, *, empty_none: bool = False) -> str | None:
        """경로의 값을 바꾼다. 성공하면 None, 스키마에 맞지 않으면 오류 문구(반영하지 않음)."""
        if empty_none and (value is None or (isinstance(value, str) and not value.strip())):
            value = None
        d = self.project.model_dump(mode="python")
        set_in(d, path, copy.deepcopy(value))
        try:
            nxt = Project.model_validate(d)
        except ValidationError as e:
            msg = friendly_validation_error(e)
            self.invalid[path] = msg
            return msg
        self.invalid.pop(path, None)
        self.replace(nxt)
        return None

    def mutate(self, fn: Callable[[Project], Project]) -> None:
        self.replace(fn(self.project))

    # ---------- 저장 ----------
    async def save(self) -> Project | None:
        """저장하고 서버가 돌려준 매물을 반영한다. 실패하면 알리고 None."""
        if self.invalid:
            path, msg = next(iter(self.invalid.items()))
            self.notify(f"저장 실패: 매물 형식 오류: {path}: {msg}")
            return None
        self.saving = True
        self.emit()
        try:
            r = self.ctx.store.save(self.user.id, self.id, self.project.to_json_dict())
            parsed, _ = parse_project(r["project"])
            saved = parsed or self.project
            if parsed is not None:
                self.project = parsed
            rec = self.ctx.repo.get(self.user.id, self.id)
            if rec is not None:
                self.workflow_status = rec.workflowStatus
            self.dirty = False
            self.alarm_on = True
            if self.on_saved:
                self.on_saved(saved, bool(r["approvalInvalidated"]))
            return saved
        except Exception as e:  # noqa: BLE001 - 저장 실패는 화면에 알리고 편집은 계속한다
            self.notify(f"저장 실패: {error_message(e)}")
            return None
        finally:
            self.saving = False
            self.emit()

    async def set_status(self, nxt: WorkflowStatus) -> bool:
        if nxt == self.workflow_status:
            return True
        prev = self.workflow_status
        self.workflow_status = nxt
        self.emit()
        try:
            self.ctx.store.set_status(self.user.id, self.id, nxt)
        except Exception as e:  # noqa: BLE001
            self.workflow_status = prev
            self.emit()
            self.notify(f"작업 상태를 바꾸지 못했습니다: {error_message(e)}")
            return False
        return True

    async def saved_project(self) -> Project | None:
        """서버에 저장된 매물 (렌더·음성·AI 호출은 저장본 기준)"""
        rec = await asyncio.to_thread(self.ctx.repo.get, self.user.id, self.id)
        return rec.project if rec else None
