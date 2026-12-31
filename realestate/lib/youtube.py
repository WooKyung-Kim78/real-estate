from __future__ import annotations

from dataclasses import dataclass, field

from .ad_phrases import scan_ad_text
from .compare.cards import ComparisonCard, build_comparison_cards
from .facts import condition_rows, detail_rows, location_text, office_rows, region_text
from .format import DEAL_LABEL, format_area
from .jsutil import js_len, js_slice
from .property import area_short, property_short_label
from .schema import Project

AD_NOTICE = [
    "이 영상은 개업공인중개사가 의뢰받은 중개대상물 광고입니다.",
    "표시된 내용은 게시 시점 기준이며, 계약 체결 등으로 변경되거나 광고가 내려갈 수 있습니다.",
    "비교 자료는 참고용이며 가격의 적정성이나 시세를 보증하지 않습니다.",
]


def _card_block(c: ComparisonCard) -> list[str]:
    return [
        f"■ {c.title}",
        f"{c.subjectLabel}: {c.subjectValue}",
        *[
            f"{g.label}: {f'{g.lead} · ' if g.lead else ''}{g.rangeText} ({g.countText}){f' — {g.note}' if g.note else ''}"
            for g in c.groups
        ],
        f"비교 범위: {c.scopeText}",
        f"비교 기간: {c.periodText}",
        c.queryDateText,
        c.sourceText,
        *c.notes,
        c.disclaimer,
    ]


@dataclass
class YoutubeCopy:
    title: str
    description: str
    warnings: list[str] = field(default_factory=list)


def _section(head: str, rows: list[tuple[str, str]]) -> list[str]:
    return [f"[{head}]", *[f"{k}: {v.replace(chr(10), ' / ')}" for k, v in rows]]


def generate_youtube_copy(project: Project) -> YoutubeCopy:
    """승인된 같은 데이터로 YouTube 제목·설명란 초안을 만든다. 우위 문구는 생성하지 않는다."""
    listing = project.listing
    o = project.office
    base = " ".join(
        x
        for x in (
            region_text(listing),
            listing.location.complexName,
            property_short_label(listing.propertyType),
            DEAL_LABEL[listing.dealType],
            f"{area_short(listing.propertyType)} {format_area(listing.exclusiveAreaM2)}",
        )
        if x
    )
    title = f"{base} | {o.name}"
    if js_len(title) > 100:
        title = js_slice(base, 0, 100)

    cards = build_comparison_cards(project).cards
    lines = [
        *_section(
            "매물 정보",
            [("소재지", location_text(listing)), *condition_rows(listing), *[r for r in detail_rows(listing) if r[0] != "소재지"]],
        ),
        "",
        *(["[주변 비교 참고]", *[line for c in cards for line in [*_card_block(c), ""]]] if cards else []),
        *_section("중개사무소", office_rows(project)),
        "",
        *AD_NOTICE,
    ]
    description = "\n".join(lines)
    warnings = [
        f"자동 생성 문구에 금지 표현이 포함되었습니다: {h.match}" for h in scan_ad_text(f"{title}\n{description}", listing.verifiedClaims)
    ]
    return YoutubeCopy(title, description, warnings)
