"""승인 대상 데이터의 버전. 하나라도 바뀌면 기존 승인은 무효가 된다."""

from __future__ import annotations

import dataclasses
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from .compare.cards import build_comparison_cards
from .hash import hash_of
from .jsutil import to_iso_string
from .schema import Approval, ApprovalVersions, Project

VersionKey = Literal["listing", "price", "status", "photos", "comparison", "terms"]

VERSION_LABEL: dict[VersionKey, str] = {
    "listing": "매물 정보",
    "price": "가격·거래조건 금액",
    "status": "거래 상태·중개의뢰",
    "photos": "사진",
    "comparison": "비교 자료·조건",
    "terms": "표시 조건·중개사무소",
}

_VERSION_KEYS: tuple[VersionKey, ...] = ("listing", "price", "status", "photos", "comparison", "terms")

# terms 해시에서 빼는 listing 필드 (가격·거래 상태는 따로 해시한다)
_TERMS_EXCLUDED = (
    "salePriceManwon",
    "jeonseDepositManwon",
    "monthlyDepositManwon",
    "monthlyRentManwon",
    "priceNegotiable",
    "otherTerms",
    "status",
    "statusCheckedAt",
    "brokerageRequest",
)


def _plain(v: Any) -> Any:
    if isinstance(v, BaseModel):
        return v.model_dump(mode="json")
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {f.name: _plain(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return v


def compute_versions(project: Project) -> ApprovalVersions:
    listing = project.listing
    price = {
        "dealType": listing.dealType,
        "sale": listing.salePriceManwon,
        "jeonse": listing.jeonseDepositManwon,
        "monthlyDeposit": listing.monthlyDepositManwon,
        "monthlyRent": listing.monthlyRentManwon,
        # 값이 없으면 해시에서 빠지므로(None) 이 항목이 없던 기존 승인은 그대로 유효하다
        "negotiable": listing.priceNegotiable,
        "otherTerms": listing.otherTerms,
    }
    status = {
        "status": listing.status,
        "checkedAt": listing.statusCheckedAt,
        "request": listing.brokerageRequest,
        "engagement": listing.engagement,
    }
    terms = {k: v for k, v in listing.model_dump(mode="json").items() if k not in _TERMS_EXCLUDED}
    comparison_core = {k: v for k, v in project.comparison.model_dump(mode="json").items() if k != "naverUrl"}
    cards = _plain(build_comparison_cards(project).cards)
    photos = [
        {k: v for k, v in p.model_dump(mode="json").items() if k not in ("ai", "description")}
        for p in sorted(project.photos, key=lambda p: p.order)
    ]
    return ApprovalVersions(
        listing=hash_of(listing),
        price=hash_of(price),
        status=hash_of(status),
        # AI 초안·전송 설정은 영상에 쓰이지 않으므로 승인 버전에서 제외한다. 자막(caption)이 바뀌면 해시가 달라져 승인이 무효가 된다.
        photos=hash_of(photos),
        comparison=hash_of({"comparisonCore": comparison_core, "cards": cards}),
        terms=hash_of({"terms": terms, "office": project.office}),
    )


def changed_versions(project: Project) -> list[VersionKey]:
    if not project.approval:
        return []
    now = compute_versions(project)
    approved = project.approval.versions
    return [k for k in _VERSION_KEYS if getattr(now, k) != getattr(approved, k)]


def create_approval(project: Project, approved_by: str, note: str = "", at: datetime | None = None) -> Approval:
    """현재 데이터로 새 승인 기록을 만든다. 승인자 확인(이름 일치)은 호출 측과 validate 가 함께 검사한다."""
    return Approval(
        approvedBy=approved_by,
        approvedAt=to_iso_string(at),
        versions=compute_versions(project.model_copy(update={"approval": None})),
        note=note,
    )


def invalidate_approval_if_changed(project: Project) -> Project:
    """가격·사진·거래 상태·비교 자료·조건이 바뀌었으면 승인을 제거한다 (편집 화면에서 호출)"""
    return project.model_copy(update={"approval": None}) if project.approval and changed_versions(project) else project
