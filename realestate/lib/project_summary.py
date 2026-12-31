"""목록 화면용 요약. 매물 내용 전체가 아니라 목록에 필요한 값만 담는다."""

from __future__ import annotations

from collections.abc import Mapping

from .app_types import ProjectSummary
from .approval import changed_versions
from .format import DEAL_LABEL, format_area, format_manwon
from .jsutil import js_trim
from .property import area_short
from .schema import Project


def project_title(project: Project) -> str:
    listing = project.listing
    name = (
        js_trim(listing.location.complexName)
        or " ".join(x for x in (listing.location.sigungu, listing.location.legalDong) if x)
        or listing.listingId
    )
    return f"{name} · {area_short(listing.propertyType)} {format_area(listing.exclusiveAreaM2)}" if listing.exclusiveAreaM2 else name


def price_text(project: Project) -> str:
    listing = project.listing
    if listing.dealType == "SALE":
        return f"{DEAL_LABEL['SALE']} {format_manwon(listing.salePriceManwon)}"
    if listing.dealType == "JEONSE":
        return f"{DEAL_LABEL['JEONSE']} {format_manwon(listing.jeonseDepositManwon)}"
    return (
        f"{DEAL_LABEL['MONTHLY_RENT']} 보증금 {format_manwon(listing.monthlyDepositManwon)} / 월 {format_manwon(listing.monthlyRentManwon)}"
    )


def summarize_project(id: str, project: Project, meta: Mapping[str, str]) -> ProjectSummary:
    """meta: workflowStatus, createdAt, updatedAt"""
    photos = sorted(project.photos, key=lambda p: p.order)
    cover = next((p for p in photos if p.useInVideo), photos[0] if photos else None)
    return ProjectSummary(
        id=id,
        title=project_title(project),
        workflowStatus=meta["workflowStatus"],
        createdAt=meta["createdAt"],
        updatedAt=meta["updatedAt"],
        dealType=project.listing.dealType,
        priceText=price_text(project),
        photoCount=len(photos),
        thumbnail=cover.src if cover else None,
        approved=project.approval is not None and len(changed_versions(project)) == 0,
        isTestData=project.listing.isTestData,
    )
