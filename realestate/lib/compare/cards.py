"""영상 카드·설명란에 쓰는 비교 데이터. 우위 표현(최저가·저렴 등)은 생성하지 않는다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from ..format import DEAL_LABEL, format_area, format_date_ko, format_manwon
from ..jsutil import js_number
from ..property import profile_of
from ..schema import CompareKind, Listing, Project
from .engine import CompareResult, GroupResult, compare_rows, subject_price_fields

CardId = Literal["REPORTED", "ASKING"]


@dataclass
class CardGroup:
    label: str
    rangeText: str
    countText: str
    # 범위 위에 붙는 한 줄 조건 (예: 월세는 같은 보증금 거래만)
    lead: str | None = None
    note: str | None = None


@dataclass
class ComparisonCard:
    id: CardId
    kind: CompareKind
    title: str
    subjectLabel: str
    subjectValue: str
    groups: list[CardGroup]
    scopeText: str
    periodText: str
    queryDateText: str
    sourceText: str
    notes: list[str] = field(default_factory=list)
    disclaimer: str = ""


OmittedReason = Literal["INSUFFICIENT", "NO_QUERY_DATE", "NOT_SELECTED", "NO_VIDEO_RIGHT", "NO_SUBJECT_PRICE", "UNSUPPORTED_TYPE"]


@dataclass
class OmittedCard:
    id: CardId
    reason: OmittedReason
    message: str


COMPARISON_DISCLAIMER = "참고 자료이며 가격의 적정성이나 시세를 보증하지 않습니다."

_UNKNOWN_VALUE = re.compile("확인 불가")


def subject_price_text(l: Listing) -> str:
    p = subject_price_fields(l)
    if l.dealType == "SALE":
        return format_manwon(p.price)
    if l.dealType == "JEONSE":
        return f"전세 {format_manwon(p.deposit)}"
    return f"보증금 {format_manwon(p.deposit)} / 월 {format_manwon(p.rent)}"


def _range_text(l: Listing, g: GroupResult) -> str:
    s = g.summary
    assert s is not None
    text = f"{format_manwon(s.minManwon)} ~ {format_manwon(s.maxManwon)}"
    return f"월 {text}" if l.dealType == "MONTHLY_RENT" else text


class ComputedResults(NamedTuple):
    reported: CompareResult | None
    asking: CompareResult | None


def compute_results(project: Project) -> ComputedResults:
    c = project.comparison
    if not c.queryDate:
        return ComputedResults(None, None)
    return ComputedResults(
        compare_rows("REPORTED_TRANSACTION", project.listing, c.reportedRows, c.queryDate, c.options),
        compare_rows("ASKING", project.listing, c.askingRows, c.queryDate, c.options),
    )


def _build_card(project: Project, result: CompareResult) -> ComparisonCard | None:
    l = project.listing
    o = result.options
    asking = result.kind == "ASKING"
    groups: list[CardGroup] = []
    used: list[GroupResult] = []

    def add(g: GroupResult | None, label: str, selected: bool) -> None:
        if g is None or not selected or g.insufficient:
            return
        assert g.summary is not None
        used.append(g)
        groups.append(
            CardGroup(
                label=label,
                lead=f"보증금 {format_manwon(g.summary.depositManwon)}이 같은 거래만" if l.dealType == "MONTHLY_RENT" else None,
                rangeText=_range_text(l, g),
                countText=f"유효 {len(g.comparable)}건",
                note=g.summaryOmittedReason,
            )
        )

    add(result.same, "같은 단지", True)
    if not groups:
        return None
    add(result.nearby, "인근 단지 (별도 집계)", project.comparison.cardSelection.nearby)

    rows = [r for g in used for r in g.comparable]
    names = list(dict.fromkeys(r.source.name for r in rows))
    verified = max((r.verifiedAt or "" for r in rows), default=None)
    period = (
        f"호가 확인일 기준 최근 {js_number(o.askingMaxAgeDays)}일 이내"
        if asking
        else f"계약일 {result.queryDate} 기준 최근 {js_number(o.recentDays)}일"
    )
    near = "같은 단지 + 인근 단지(별도)" if o.nearby.enabled and project.comparison.cardSelection.nearby else "같은 단지"
    return ComparisonCard(
        id="ASKING" if asking else "REPORTED",
        kind=result.kind,
        title="현재 유사 매물 호가" if asking else "최근 신고 실거래 참고",
        subjectLabel="이 매물 호가",
        subjectValue=subject_price_text(l),
        groups=groups,
        scopeText=f"{DEAL_LABEL[l.dealType]} · 전용 {format_area(l.exclusiveAreaM2)} ±{js_number(o.areaToleranceM2)}㎡ · {near}",
        periodText=period,
        queryDateText=f"조회일 {format_date_ko(result.queryDate)}{f' · 자료 확인일 {format_date_ko(verified)}' if verified else ''}",
        sourceText=f"출처: {', '.join(names)}",
        notes=[*result.notes, "층·수리 상태·입주 조건이 같다는 의미가 아닙니다."],
        disclaimer=COMPARISON_DISCLAIMER,
    )


class CardsResult(NamedTuple):
    cards: list[ComparisonCard]
    omitted: list[OmittedCard]


def build_comparison_cards(project: Project) -> CardsResult:
    """선택된 비교 카드를 만든다. 표본 3건 미만·권한 미확인·조회일 없음이면 카드를 생략하고 사유를 돌려준다."""
    cards: list[ComparisonCard] = []
    omitted: list[OmittedCard] = []
    sel = project.comparison.cardSelection
    ids: tuple[CardId, CardId] = ("REPORTED", "ASKING")

    def selected(card_id: CardId) -> bool:
        return sel.reported if card_id == "REPORTED" else sel.asking

    if not profile_of(project.listing.propertyType).comparison:
        # 비교 카드는 국토교통부 아파트 실거래·같은 단지 기준이라 다른 매물 유형에는 만들지 않는다
        for card_id in ids:
            if selected(card_id):
                omitted.append(
                    OmittedCard(
                        card_id,
                        "UNSUPPORTED_TYPE",
                        "주변 매물 비교 카드는 아파트(같은 단지 기준)만 지원합니다 — 이 매물 유형에서는 카드를 생략합니다",
                    )
                )
        return CardsResult(cards, omitted)
    reported, asking = compute_results(project)
    if reported is None or asking is None:
        for card_id in ids:
            if selected(card_id):
                omitted.append(OmittedCard(card_id, "NO_QUERY_DATE", "조회일이 없어 비교 카드를 만들 수 없습니다"))
        return CardsResult(cards, omitted)
    subject_text = subject_price_text(project.listing)
    subject_ok = bool(subject_text) and not _UNKNOWN_VALUE.search(subject_text)

    def handle(card_id: CardId, is_selected: bool, result: CompareResult) -> None:
        if not is_selected:
            omitted.append(OmittedCard(card_id, "NOT_SELECTED", "카드로 선택되지 않았습니다"))
            return
        if not subject_ok:
            omitted.append(OmittedCard(card_id, "NO_SUBJECT_PRICE", "홍보 대상 매물 가격이 없어 카드를 만들 수 없습니다"))
            return
        if card_id == "ASKING":
            groups = [result.same, *([result.nearby] if sel.nearby and result.nearby else [])]
            if any(not r.usage.videoReuseAllowed for g in groups for r in g.included):
                omitted.append(
                    OmittedCard(card_id, "NO_VIDEO_RIGHT", "영상 재사용 권한이 확인되지 않은 호가가 표본에 있어 카드를 생략했습니다")
                )
                return
        card = _build_card(project, result)
        if card:
            cards.append(card)
        else:
            omitted.append(OmittedCard(card_id, "INSUFFICIENT", "비교 자료 부족 (유효 표본 3건 미만) — 기본 영상에서 카드를 생략합니다"))

    handle("REPORTED", sel.reported, reported)
    handle("ASKING", sel.asking, asking)
    return CardsResult(cards, omitted)
