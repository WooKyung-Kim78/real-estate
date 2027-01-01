"""영상 카드와 YouTube 설명란이 함께 쓰는 표시 사실. 확인되지 않은 값은 ‘확인 불가’로 표시하고 0 으로 바꾸지 않는다."""

from __future__ import annotations

from typing import NamedTuple

from .format import DEAL_LABEL, format_area, format_date_ko, format_krw, format_manwon
from .jsutil import js_number, js_number_text, js_trim
from .property import area_word, direction_basis_label, profile_of
from .schema import Listing, OtherTerm, Project

FactRow = tuple[str, str]


class MaintenanceText(NamedTuple):
    total: str
    items: str | None = None


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def location_text(listing: Listing) -> str:
    loc = listing.location
    parts = (
        [loc.sido, loc.sigungu, loc.legalDong, loc.complexName]
        if loc.exception.applied
        else [loc.sido, loc.sigungu, loc.legalDong, loc.jibun, loc.complexName, loc.buildingDong]
    )
    return " ".join(p for p in parts if p)


def region_text(listing: Listing) -> str:
    return " ".join(p for p in (listing.location.sigungu, listing.location.legalDong) if p)


def floor_text(listing: Listing) -> str:
    f = listing.floor
    total = f"총 {js_number(f.totalFloors)}층" if _is_num(f.totalFloors) else "총 층수 확인 불가"
    if f.exception.applied:
        return f"{f.band or '확인 불가'} / {total}"
    if not _is_num(f.currentFloor):
        return f"확인 불가 / {total}"
    cur = f.currentFloor
    return f"{'지하 ' + js_number(-cur) if cur < 0 else js_number(cur)}층 / {total}"


def move_in_text(listing: Listing) -> str:
    m = listing.moveIn
    if m.type == "DATE":
        return format_date_ko(m.date)
    if m.type == "IMMEDIATE":
        return "즉시입주" if m.immediateConfirmed else "확인 불가"
    if m.type == "NEGOTIABLE_PERIOD" and m.periodMonth and m.period:
        pieces = m.periodMonth.split("-")
        mo = pieces[1] if len(pieces) > 1 else None
        return f"{pieces[0]}년 {js_number_text(mo)}월 {m.period} (협의 가능)"
    return "확인 불가"


def maintenance_text(listing: Listing) -> MaintenanceText:
    m = listing.maintenanceFee
    if m.status == "UNKNOWN":
        return MaintenanceText("확인 불가")
    if m.status == "NONE":
        return MaintenanceText("없음")
    total = f"월 {format_krw(m.monthlyKrw)}{' (정액)' if m.isFixed else ' (월평균)'}"
    lines: list[str] = []
    if m.items:
        lines.append(" · ".join(f"{i.name} {format_krw(i.amountKrw)}" for i in m.items))
    if m.includedItemsNote and js_trim(m.includedItemsNote):
        lines.append(("포함 비목: " if m.items else "") + js_trim(m.includedItemsNote))
    return MaintenanceText(total, "\n".join(lines) or None)


def parking_text(listing: Listing) -> str:
    p = listing.parking
    if p.status == "AVAILABLE":
        return f"{js_number(p.spaces)}대{f' ({p.note})' if p.note else ''}" if _is_num(p.spaces) else "확인 불가"
    return "없음" if p.status == "NONE" else "확인 불가"


def direction_text(listing: Listing) -> str:
    d = listing.direction
    return f"{d.value}향 ({direction_basis_label(listing.propertyType)} 기준)" if d.value else "확인 불가"


def price_rows(listing: Listing) -> list[FactRow]:
    if listing.dealType == "SALE":
        return [("매매가", format_manwon(listing.salePriceManwon))]
    if listing.dealType == "JEONSE":
        return [("전세보증금", format_manwon(listing.jeonseDepositManwon))]
    return [("보증금", format_manwon(listing.monthlyDepositManwon)), ("월 차임", format_manwon(listing.monthlyRentManwon))]


OTHER_TERM_LABEL: dict[str, str] = {"SALE": "매매", "JEONSE": "전세", "MONTHLY_RENT": "월세", "YEARLY_RENT": "연세", "OTHER": "기타"}


def other_term_text(t: OtherTerm) -> str:
    """다른 금액 조건 한 줄 (값이 없으면 ‘확인 불가’, 0원으로 바꾸지 않는다)"""
    if t.kind == "SALE":
        return f"매매가 {format_manwon(t.priceManwon)}"
    if t.kind == "JEONSE":
        return f"보증금 {format_manwon(t.depositManwon)}"
    if t.kind == "MONTHLY_RENT":
        return f"보증금 {format_manwon(t.depositManwon)} / 월 차임 {format_manwon(t.monthlyRentManwon)}"
    if t.kind == "YEARLY_RENT":
        return f"연세 {format_manwon(t.priceManwon)}"
    return js_trim(t.note) or "확인 불가"


def extra_price_rows(listing: Listing) -> list[FactRow]:
    """대표 거래 형태의 금액 외에 함께 보여 줄 금액 조건: 가격 조정(협의) 가능, 다른 거래 형태의 조건"""
    rows: list[FactRow] = []
    if listing.priceNegotiable:
        rows.append(("가격 조정", "협의 가능"))
    terms = listing.otherTerms or []
    for i, t in enumerate(terms, 1):
        label = f"다른 조건{f' {i}' if len(terms) > 1 else ''} · {OTHER_TERM_LABEL[t.kind]}"
        note = js_trim(t.note)
        rows.append((label, other_term_text(t) + (f"\n{note}" if note and t.kind != "OTHER" else "")))
    return rows


def registry_notices(listing: Listing) -> list[str]:
    n: list[str] = []
    if listing.buildingRegistry.violationBuilding == "YES":
        n.append("위반건축물")
    if listing.buildingRegistry.unregistered == "YES":
        n.append("미등기건물")
    return n


def condition_rows(listing: Listing) -> list[FactRow]:
    mt = maintenance_text(listing)
    prof = profile_of(listing.propertyType)
    show_fee = prof.maintenance or listing.maintenanceFee.status != "UNKNOWN"
    rows: list[FactRow] = [("거래 형태", DEAL_LABEL[listing.dealType]), *price_rows(listing), *extra_price_rows(listing)]
    if show_fee:
        rows.append(("관리비", mt.total + (f"\n{mt.items}" if mt.items else "")))
    if prof.moveIn or listing.moveIn.type != "UNKNOWN":
        rows.append(("입주가능일", move_in_text(listing)))
    return rows


def detail_rows(listing: Listing) -> list[FactRow]:
    """매물 유형에 의미가 있는 항목만 보여 준다 (예: 토지에는 층·방·욕실이 없다). 값이 입력되어 있으면 유형과 관계없이 보여 준다."""
    prof = profile_of(listing.propertyType)
    rows: list[FactRow] = [("소재지", location_text(listing)), (area_word(listing.propertyType), format_area(listing.exclusiveAreaM2))]
    if listing.landCategory and js_trim(listing.landCategory):
        rows.append(("지목", js_trim(listing.landCategory)))
    elif prof.landCategory:
        rows.append(("지목", "확인 불가"))
    if listing.buildingUse and js_trim(listing.buildingUse):
        rows.append(("건축물 용도", js_trim(listing.buildingUse)))
    elif prof.buildingUse:
        rows.append(("건축물 용도", "확인 불가"))
    if prof.floors or _is_num(listing.floor.currentFloor) or _is_num(listing.floor.totalFloors):
        rows.append(("층", floor_text(listing)))
    if prof.rooms or prof.bathrooms or listing.rooms is not None or listing.bathrooms is not None:
        rooms = "확인 불가" if listing.rooms is None else js_number(listing.rooms)
        baths = "확인 불가" if listing.bathrooms is None else js_number(listing.bathrooms)
        rows.append(("방 / 욕실", f"{rooms}개 / {baths}개"))
    if prof.direction or listing.direction.value:
        rows.append(("방향", direction_text(listing)))
    if prof.parking or listing.parking.status != "UNKNOWN":
        rows.append(("주차", parking_text(listing)))
    if prof.useApprovalDate or listing.useApprovalDate:
        rows.append(("사용승인일", format_date_ko(listing.useApprovalDate)))
    notices = registry_notices(listing)
    if notices:
        rows.append(("표시 사항", ", ".join(notices)))
    return rows


def office_rows(p: Project) -> list[FactRow]:
    o = p.office
    return [
        ("중개사무소", o.name),
        ("소재지", o.address),
        ("연락처", o.phone),
        ("등록번호", o.registrationNumber),
        ("개업공인중개사", o.brokerName),
    ]
