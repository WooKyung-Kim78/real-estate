"""렌더 진입점 공통 가드. 앱(서버)·CLI·렌더러가 모두 이 로직을 거친다.

승인 전/테스트 데이터는 워터마크가 있는 검토용 미리보기만 만들 수 있다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .compare.cards import ComparisonCard, build_comparison_cards
from .schema import Project
from .storyboard import Storyboard, build_storyboard
from .validate import ValidationResult, validate_listing_for_export

ExportMode = Literal["review", "publish"]

WATERMARK_REVIEW = "검토용 · 게시 금지"
WATERMARK_TEST = "테스트용 · 게시 금지"


@dataclass
class RenderPlan:
    requestedMode: ExportMode
    # 실제로 적용되는 모드. publish 요청이라도 검증을 통과하지 못하면 allowed=False 로 렌더하지 않는다
    effectiveMode: ExportMode
    allowed: bool
    watermark: str | None
    validation: ValidationResult
    cards: list[ComparisonCard]
    storyboard: Storyboard
    blockedReason: str | None = None


def plan_render(project: Project, requested_mode: ExportMode, now: datetime | None = None) -> RenderPlan:
    validation = validate_listing_for_export(project, now)
    cards = build_comparison_cards(project).cards
    storyboard = build_storyboard(project, cards)
    publishable = len(validation.blockingErrors) == 0

    def plan(effective: ExportMode, allowed: bool, watermark: str | None, blocked_reason: str | None = None) -> RenderPlan:
        return RenderPlan(requested_mode, effective, allowed, watermark, validation, cards, storyboard, blocked_reason)

    if project.listing.isTestData:
        # 테스트 데이터는 승인 버튼과 무관하게 항상 ‘테스트용 · 게시 금지’
        return plan(
            "review",
            requested_mode == "review",
            WATERMARK_TEST,
            "테스트 데이터는 게시용으로 내보낼 수 없습니다" if requested_mode == "publish" else None,
        )
    if requested_mode == "publish":
        if not publishable:
            codes = ", ".join(e.code for e in validation.blockingErrors)
            return plan("review", False, WATERMARK_REVIEW, f"검증 실패 {len(validation.blockingErrors)}건: {codes}")
        return plan("publish", True, None)
    return plan("review", True, WATERMARK_REVIEW)


class ExportBlockedError(Exception):
    def __init__(self, plan: RenderPlan) -> None:
        super().__init__(plan.blockedReason or "게시용 내보내기가 차단되었습니다")
        self.plan = plan


def assert_publishable(project: Project, now: datetime | None = None) -> RenderPlan:
    """게시용 렌더 직전에 호출한다. 차단 사유가 있으면 예외를 던진다."""
    plan = plan_render(project, "publish", now)
    if not plan.allowed:
        raise ExportBlockedError(plan)
    return plan
