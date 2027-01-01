"""게시용 내보내기 검증. 앱(서버)과 CLI 의 게시용 렌더 진입점이 모두 이 함수를 호출한다.

이 함수는 적법성이나 적정 가격을 보증하지 않는다. 확인하지 못한 예외는 manualReview 경고로 남긴다.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from .ad_phrases import scan_ad_text
from .approval import VERSION_LABEL, changed_versions
from .compare.cards import build_comparison_cards, compute_results
from .compare.engine import CompareResult
from .facts import OTHER_TERM_LABEL
from .format import days_between, is_valid_date
from .jsutil import js_trim, to_iso_string
from .links import parse_allowed_external_url
from .property import PROPERTY_LABEL, area_word, profile_of
from .schema import Listing, Num, Project


@dataclass
class Issue:
    code: str
    message: str
    field: str | None = None
    # 앱이 판단할 수 없어 사람이 확인해야 하는 항목 (경고에만 채워진다)
    manualReview: bool | None = None


@dataclass
class ValidationResult:
    blockingErrors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)


Err = Callable[[str, str, str | None], None]
Warn = Callable[..., None]

_PHOTO_FORMAT = re.compile(r"\.(jpe?g|png)\Z", re.IGNORECASE | re.ASCII)
_REG_NO = re.compile(r"[0-9]{5}-[0-9]{4}-[0-9]{5}")
_YEAR_MONTH = re.compile(r"[0-9]{4}-[0-9]{2}")


def _is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _pos_int(v: Num | None) -> bool:
    return _is_number(v) and math.isfinite(v) and float(v).is_integer() and v > 0


def _pos_num(v: Num | None) -> bool:
    return _is_number(v) and math.isfinite(v) and v > 0


def _blank(s: str | None) -> bool:
    return not s or not js_trim(s)


def validate_listing_for_export(project: Project, now: datetime | None = None) -> ValidationResult:
    blocking_errors: list[Issue] = []
    warnings: list[Issue] = []

    def err(code: str, message: str, field: str | None = None) -> None:
        blocking_errors.append(Issue(code, message, field))

    def warn(code: str, message: str, field: str | None = None, manual_review: bool = False) -> None:
        warnings.append(Issue(code, message, field, manual_review))

    listing = project.listing
    office = project.office
    photos = project.photos

    # 지원 범위: 유형별 규칙은 고시 제5조(토지)·제6조(건축물) 기준(property.py). 앱이 구분하지 못하는 예외는 수동 검토로 남긴다
    if listing.propertyType != "APARTMENT":
        article = "5" if listing.propertyType == "LAND" else "6"
        unchecked = (
            "입목·공장재단·광업재단 등 유형별 표시사항(입목내역 등)"
            if listing.propertyType == "OTHER"
            else "단독주택 여부, 건축법상 용도 분류 등 앱이 구분하지 못하는 예외"
        )
        warn(
            "PROPERTY_TYPE_MANUAL_REVIEW",
            f"매물 유형이 ‘{PROPERTY_LABEL[listing.propertyType]}’입니다. 고시 제{article}조 기준으로 필수 항목을 검증했지만, {unchecked}는 확인하지 못했습니다. 담당 개업공인중개사가 직접 확인해야 합니다 (수동 검토 필요)",
            "listing.propertyType",
            True,
        )
    if listing.engagement == "DIRECT_DEAL":
        err("UNSUPPORTED_DIRECT_DEAL", "직거래는 지원하지 않습니다. 개업공인중개사가 의뢰받은 매물만 가능합니다", "listing.engagement")
    if listing.isTestData:
        err("TEST_DATA", "테스트 데이터는 승인과 무관하게 게시용으로 내보낼 수 없습니다 (‘테스트용 · 게시 금지’)", "listing.isTestData")

    # 중개의뢰·거래 상태
    if not listing.brokerageRequest.confirmed:
        err("NO_BROKERAGE_REQUEST", "중개의뢰 확인이 되지 않았습니다", "listing.brokerageRequest")
    if listing.status == "CONTRACT_COMPLETED":
        err(
            "CONTRACT_COMPLETED",
            "계약이 완료된 매물입니다. 게시용 내보내기가 차단됩니다. 이미 게시한 영상·설명란이 있다면 수정 또는 삭제 여부를 담당자가 확인하세요",
            "listing.status",
        )
    elif listing.status == "REQUEST_WITHDRAWN":
        err(
            "REQUEST_WITHDRAWN",
            "중개의뢰가 철회된 매물입니다. 게시용 내보내기가 차단됩니다. 이미 게시한 영상·설명란이 있다면 수정 또는 삭제 여부를 담당자가 확인하세요",
            "listing.status",
        )
    elif listing.status != "AVAILABLE":
        err("STATUS_UNCONFIRMED", "거래 가능 상태가 확인되지 않았습니다", "listing.status")
    if listing.status == "AVAILABLE" and not is_valid_date(listing.statusCheckedAt):
        err("STATUS_CHECK_DATE_MISSING", "거래 가능 상태 확인일이 없습니다", "listing.statusCheckedAt")
    if now and is_valid_date(listing.statusCheckedAt) and days_between(listing.statusCheckedAt, to_iso_string(now)[:10]) > 3:
        warn("STATUS_CHECK_STALE", "거래 가능 상태 확인일이 3일 넘게 지났습니다. 게시 직전에 다시 확인하세요", "listing.statusCheckedAt")

    # 중개사무소·개업공인중개사 (시행령 제17조의2제1항)
    if _blank(office.name):
        err("OFFICE_NAME", "중개사무소 명칭이 없습니다", "office.name")
    if _blank(office.address):
        err("OFFICE_ADDRESS", "중개사무소 소재지가 없습니다", "office.address")
    if _blank(office.phone):
        err("OFFICE_PHONE", "연락처가 없습니다", "office.phone")
    elif not office.phoneReported:
        err("OFFICE_PHONE_UNREPORTED", "신고된 전화번호로 확인되지 않았습니다", "office.phoneReported")
    if _blank(office.registrationNumber):
        err("OFFICE_REG_NO", "중개사무소 등록번호가 없습니다", "office.registrationNumber")
    elif not _REG_NO.fullmatch(js_trim(office.registrationNumber)):
        warn(
            "OFFICE_REG_NO_FORMAT",
            "등록번호가 일반적인 형식(00000-0000-00000)과 다릅니다. 등록증과 대조하세요",
            "office.registrationNumber",
            True,
        )
    if _blank(office.brokerName):
        err("BROKER_NAME", "개업공인중개사 성명(법인은 대표자 성명)이 없습니다", "office.brokerName")

    _validate_listing_fields(project, err, warn)

    # 사진
    used = [p for p in photos if p.useInVideo]
    if len(photos) > 10:
        err("PHOTO_COUNT", f"사진은 최대 10장입니다 (현재 {len(photos)}장)", "photos")
    if len(used) == 0:
        err("NO_PHOTOS", "영상에 사용할 실제 사진이 없습니다", "photos")
    elif len(used) < 5:
        warn("FEW_PHOTOS", f"사진이 {len(used)}장이라 영상 길이(45~55초)를 채우기 어렵습니다. 5장 이상을 권장합니다", "photos")
    ids: set[str] = set()
    for p in photos:
        if p.photoId in ids:
            err("PHOTO_ID_DUP", f"photoId 가 중복되었습니다: {p.photoId}", "photos")
        ids.add(p.photoId)
        if not _PHOTO_FORMAT.search(p.src):
            err("PHOTO_FORMAT", f"JPG/PNG 만 사용할 수 있습니다: {p.photoId}", f"photos.{p.photoId}")
    for p in used:
        tag = f"사진 {p.photoId}({p.spaceLabel})"
        fld = f"photos.{p.photoId}"
        if not p.isActualPhotoOfListing:
            err("PHOTO_NOT_ACTUAL", f"{tag}: 해당 매물(호실)의 실제 사진으로 확인되지 않았습니다", fld)
        if p.generativeEdited:
            err("PHOTO_GENERATIVE_EDIT", f"{tag}: 구조·전망을 바꾸는 생성형 보정 사진은 사용할 수 없습니다", fld)
        if p.rights.status != "CONFIRMED":
            err("PHOTO_RIGHTS", f"{tag}: 사용 권한이 확인되지 않았습니다", fld)
        if p.privacy.status == "ISSUES_FOUND":
            err("PHOTO_PRIVACY_ISSUE", f"{tag}: 개인정보 노출 문제가 표시되어 있습니다 (얼굴·우편물·차량번호·도어락)", fld)
        elif p.privacy.status != "CLEARED":
            err("PHOTO_PRIVACY_PENDING", f"{tag}: 개인정보 검토가 끝나지 않았습니다", fld)
        elif not (p.privacy.checked.faces and p.privacy.checked.mail and p.privacy.checked.vehiclePlate and p.privacy.checked.doorLock):
            err("PHOTO_PRIVACY_INCOMPLETE", f"{tag}: 얼굴·우편물·차량번호·도어락 검토 항목이 모두 체크되지 않았습니다", fld)
    orders = [p.order for p in used]
    for p in used:
        if p.caption and p.ai.captionSource == "ai":
            warn(
                "AI_CAPTION",
                f"사진 {p.photoId}: AI 가 작성한 자막이 적용되어 있습니다. 사진 내용과 일치하는지, 면적·방향·수리·옵션 등을 단정하지 않았는지 확인하세요",
                f"photos.{p.photoId}.caption",
                True,
            )
        if len(p.caption) > 30:
            warn(
                "CAPTION_LONG",
                f"사진 {p.photoId}: 자막이 30자를 넘어 휴대폰 화면에서 읽기 어려울 수 있습니다",
                f"photos.{p.photoId}.caption",
            )
    if len(set(orders)) != len(orders):
        warn("PHOTO_ORDER_DUP", "사진 순서 값이 중복되어 입력 순서로 정렬됩니다", "photos")

    # 자막·문구
    texts = (
        [(t, f"listing.highlights.{i}") for i, t in enumerate(listing.highlights)]
        + [(t.note, f"listing.otherTerms.{i}.note") for i, t in enumerate(listing.otherTerms or []) if t.note]
        + [(p.caption, f"photos.{p.photoId}.caption") for p in photos if p.useInVideo]
    )
    for t, f in texts:
        for h in scan_ad_text(t, listing.verifiedClaims):
            if h.code == "SUPERIORITY_CLAIM":
                err("SUPERIORITY_CLAIM", f'우위·확정 표현은 사용할 수 없습니다: "{h.match}"', f)
            elif h.code == "ASSISTANT_INFO":
                err("ASSISTANT_INFO", f'중개보조원 관련 표시는 광고에 쓸 수 없습니다: "{h.match}"', f)
            else:
                err("UNVERIFIED_CLAIM", f'확인되지 않은 문구입니다(즉시입주·도보시간·옵션): "{h.match}"', f)
    for name, v in (("office.name", office.name), ("office.brokerName", office.brokerName)):
        if any(h.code == "ASSISTANT_INFO" for h in scan_ad_text(v)):
            err("ASSISTANT_INFO", "중개보조원 관련 표시는 광고에 쓸 수 없습니다", name)

    _validate_comparison(project, err, warn)

    # 승인 (담당 개업공인중개사 최종 승인)
    if not project.approval:
        err("NOT_APPROVED", "담당 개업공인중개사의 최종 승인이 없습니다", "approval")
    else:
        changed = changed_versions(project)
        if changed:
            err("APPROVAL_INVALIDATED", f"승인 이후 변경되어 승인이 무효입니다: {', '.join(VERSION_LABEL[k] for k in changed)}", "approval")
        if _blank(office.brokerName) or js_trim(project.approval.approvedBy) != js_trim(office.brokerName):
            err("APPROVER_MISMATCH", "승인자가 담당 개업공인중개사 성명과 일치하지 않습니다", "approval.approvedBy")
    return ValidationResult(blocking_errors, warnings)


def _validate_listing_fields(project: Project, err: Err, warn: Warn) -> None:
    listing = project.listing
    loc = listing.location
    prof = profile_of(listing.propertyType)
    type_word = PROPERTY_LABEL[listing.propertyType]
    if _blank(loc.sigungu) or _blank(loc.legalDong):
        err("LOCATION_REGION", "소재지(시군구·법정동)가 없습니다", "listing.location")
    if prof.complexName and _blank(loc.complexName):
        err(
            "LOCATION_COMPLEX",
            "단지명이 없습니다" if listing.propertyType == "APARTMENT" else "단지·건물명이 없습니다",
            "listing.location.complexName",
        )
    if loc.exception.applied:
        if _blank(loc.exception.reason):
            err("LOCATION_EXCEPTION_REASON", "소재지 표기 예외를 적용하려면 사유를 기록해야 합니다", "listing.location.exception")
        warn(
            "LOCATION_EXCEPTION",
            "소재지(지번·건물 동) 표기 예외를 적용했습니다. 고시상 예외 요건을 담당자가 직접 확인하세요",
            "listing.location.exception",
            True,
        )
    else:
        if prof.jibun and _blank(loc.jibun):
            err("LOCATION_JIBUN", f"{type_word} 소재지에는 지번이 필요합니다 (예외 적용 시 사유 기록)", "listing.location.jibun")
        if prof.buildingDong and _blank(loc.buildingDong):
            err(
                "LOCATION_DONG",
                f"{type_word} 소재지에는 건물의 동 표기가 필요합니다. 동 구분이 없는 건물이면 예외 적용 + 사유 기록",
                "listing.location.buildingDong",
            )

    if prof.landCategory and _blank(listing.landCategory):
        err("LAND_CATEGORY", "토지의 지목(토지대장 기준)이 없습니다", "listing.landCategory")
    if prof.buildingUse and _blank(listing.buildingUse):
        err("BUILDING_USE", "건축물 용도(근린생활시설·판매시설 등, 건축법 시행령 별표 1)가 없습니다", "listing.buildingUse")

    if not _pos_num(listing.exclusiveAreaM2):
        err("AREA_MISSING", f"{area_word(listing.propertyType)}(㎡)이 없거나 0 이하입니다", "listing.exclusiveAreaM2")

    sale, jeonse, dep, rent = listing.salePriceManwon, listing.jeonseDepositManwon, listing.monthlyDepositManwon, listing.monthlyRentManwon
    if listing.dealType == "SALE":
        if not _pos_int(sale):
            err("PRICE_SALE", "매매가(만원)가 없거나 올바르지 않습니다", "listing.salePriceManwon")
        if jeonse is not None or dep is not None or rent is not None:
            err("PRICE_FIELD_MISMATCH", "매매 매물에 전세·월세 금액 필드가 입력되어 있습니다", "listing")
    elif listing.dealType == "JEONSE":
        if not _pos_int(jeonse):
            err("PRICE_JEONSE", "전세보증금(만원)이 없거나 올바르지 않습니다", "listing.jeonseDepositManwon")
        if sale is not None or dep is not None or rent is not None:
            err("PRICE_FIELD_MISMATCH", "전세 매물에 매매가·월세 금액 필드가 입력되어 있습니다", "listing")
    else:
        if not _pos_int(dep):
            err("PRICE_MONTHLY_DEPOSIT", "월세 보증금(만원)이 없거나 올바르지 않습니다", "listing.monthlyDepositManwon")
        if not _pos_int(rent):
            err("PRICE_MONTHLY_RENT", "월 차임(만원)이 없거나 0 이하입니다 (월세는 월 차임 필수)", "listing.monthlyRentManwon")
        if sale is not None or jeonse is not None:
            err("PRICE_FIELD_MISMATCH", "월세 매물에 매매가·전세보증금 필드가 입력되어 있습니다", "listing")

    _validate_other_terms(listing, err, warn)

    # 층 (시행령: 총 층수 / 고시: 해당 층수, 의뢰인 요청 시 저·중·고 대체) — 건물이 있는 유형만
    fl = listing.floor
    if prof.floors:
        if not _pos_int(fl.totalFloors):
            err("FLOOR_TOTAL", "건축물 총 층수가 없습니다", "listing.floor.totalFloors")
        if fl.exception.applied:
            if _blank(fl.exception.reason):
                err(
                    "FLOOR_EXCEPTION_REASON",
                    "해당 층 표기 예외를 적용하려면 사유(의뢰인 요청 등)를 기록해야 합니다",
                    "listing.floor.exception",
                )
            if not fl.band:
                err("FLOOR_BAND", "해당 층을 저·중·고층으로 대체하려면 구분을 선택해야 합니다", "listing.floor.band")
            warn(
                "FLOOR_EXCEPTION", "해당 층을 저·중·고층으로 대체했습니다. 예외 요건을 담당자가 확인하세요", "listing.floor.exception", True
            )
        elif not _is_number(fl.currentFloor) or not float(fl.currentFloor).is_integer() or fl.currentFloor == 0:
            err("FLOOR_CURRENT", "해당 층이 없습니다 (의뢰인이 원하지 않는 경우 예외 적용 + 사유 기록)", "listing.floor.currentFloor")
        elif _pos_int(fl.totalFloors) and fl.currentFloor > fl.totalFloors:
            err("FLOOR_RANGE", "해당 층이 총 층수보다 큽니다", "listing.floor")

    # 입주가능일 (제7호: 건축물만). 토지·기타는 입주가능일을 요구하지 않는다
    mi = listing.moveIn
    if prof.moveIn:
        if mi.type == "DATE":
            if not is_valid_date(mi.date):
                err("MOVE_IN_DATE", "입주가능일 날짜가 올바르지 않습니다", "listing.moveIn.date")
        elif mi.type == "IMMEDIATE":
            if not mi.immediateConfirmed:
                err(
                    "MOVE_IN_IMMEDIATE_UNCONFIRMED",
                    "‘즉시입주’는 실제 입주 가능 여부를 확인한 경우에만 표시할 수 있습니다",
                    "listing.moveIn",
                )
        elif mi.type == "NEGOTIABLE_PERIOD":
            if not mi.period or not _YEAR_MONTH.fullmatch(mi.periodMonth or ""):
                err("MOVE_IN_PERIOD", "초·중·하순 표시에는 월(YYYY-MM)과 순기가 필요합니다", "listing.moveIn")
            else:
                warn(
                    "MOVE_IN_PERIOD",
                    "초·중·하순 표시는 당사자 합의로 조정 가능한 경우에만 쓸 수 있습니다. 확인하세요",
                    "listing.moveIn",
                    True,
                )
        else:
            err("MOVE_IN_UNKNOWN", "입주가능일이 확인되지 않았습니다", "listing.moveIn")

    if prof.rooms and not _pos_int(listing.rooms):
        err("ROOMS", "방 수가 없거나 올바르지 않습니다", "listing.rooms")
    if prof.bathrooms and not _pos_int(listing.bathrooms):
        err("BATHROOMS", "욕실 수가 없거나 올바르지 않습니다", "listing.bathrooms")
    if prof.useApprovalDate and not is_valid_date(listing.useApprovalDate):
        err("USE_APPROVAL_DATE", "사용승인일(사용검사·준공 등)이 없거나 형식이 올바르지 않습니다", "listing.useApprovalDate")

    # 주차
    if prof.parking:
        if listing.parking.status == "UNKNOWN":
            err("PARKING_UNKNOWN", "주차 여부가 확인되지 않았습니다", "listing.parking")
        elif listing.parking.status == "AVAILABLE" and not _pos_int(listing.parking.spaces):
            err("PARKING_SPACES", "주차 가능이면 주차대수(1 이상)를 입력해야 합니다", "listing.parking.spaces")

    # 관리비는 주택·준주택 외 건축물은 생략 가능하지만, 입력했다면 같은 기준으로 검증한다 (0원 처리 금지 등)
    if prof.maintenance or listing.maintenanceFee.status != "UNKNOWN" or listing.maintenanceFee.monthlyKrw is not None:
        _validate_maintenance(listing, err, warn)

    # 방향 기준은 입력받지 않고 유형별로 고시가 정한 기준(주실/주된 출입구)을 표시에 자동으로 붙인다
    if (prof.direction or listing.direction.value) and not listing.direction.value:
        err("DIRECTION", "방향이 없습니다", "listing.direction.value")

    reg = listing.buildingRegistry
    if reg.violationBuilding == "YES":
        warn("VIOLATION_BUILDING", "위반건축물입니다. 영상 상세 카드에 ‘위반건축물’이 자동 표시됩니다", "listing.buildingRegistry")
    if reg.unregistered == "YES":
        warn("UNREGISTERED", "미등기 건물입니다. 영상 상세 카드에 ‘미등기건물’이 자동 표시됩니다", "listing.buildingRegistry")
    if prof.registry and (reg.violationBuilding == "UNKNOWN" or reg.unregistered == "UNKNOWN"):
        warn(
            "REGISTRY_UNKNOWN",
            "건축물대장·등기 기준 위반건축물/미등기 여부가 확인되지 않았습니다. 확인 후 입력하세요",
            "listing.buildingRegistry",
            True,
        )


def _validate_other_terms(listing: Listing, err: Err, warn: Warn) -> None:
    """대표 거래 형태 외에 함께 표시하는 다른 금액 조건: 표시되는 금액이 ‘확인 불가’로 나가지 않도록 필요한 값을 요구한다"""
    terms = listing.otherTerms or []
    if not terms and not listing.priceNegotiable:
        return
    needs = {
        "SALE": (("priceManwon", "매매가"),),
        "JEONSE": (("depositManwon", "보증금"),),
        "MONTHLY_RENT": (("depositManwon", "보증금"), ("monthlyRentManwon", "월 차임")),
        "YEARLY_RENT": (("priceManwon", "연세"),),
    }
    for i, t in enumerate(terms, 1):
        tag = f"다른 금액 조건 {i}({OTHER_TERM_LABEL[t.kind]})"
        if t.kind == "OTHER":
            if _blank(t.note):
                err("OTHER_TERM_INVALID", f"{tag}: 내용을 입력하세요", "listing.otherTerms")
            continue
        for key, word in needs[t.kind]:
            if not _pos_int(getattr(t, key)):
                err("OTHER_TERM_INVALID", f"{tag}: {word}(만원)이 없거나 올바르지 않습니다", "listing.otherTerms")
    warn(
        "PRICE_TERMS_REVIEW",
        "가격 조정(협의) 가능 표시나 다른 금액 조건이 있습니다. 중개의뢰인이 의뢰한 조건과 같은지 담당자가 확인하세요",
        "listing.otherTerms",
        True,
    )


def _validate_maintenance(listing: Listing, err: Err, warn: Warn) -> None:
    m = listing.maintenanceFee
    amt = m.monthlyKrw
    if m.status == "UNKNOWN":
        if amt == 0:
            err(
                "MAINTENANCE_UNKNOWN_AS_ZERO",
                "관리비가 확인되지 않았는데 0원으로 입력되었습니다. 미확인을 0원으로 처리할 수 없습니다",
                "listing.maintenanceFee",
            )
        elif amt is not None:
            err(
                "MAINTENANCE_STATUS",
                "관리비 금액이 있는데 상태가 ‘미확인’입니다. 상태를 확인(CONFIRMED)으로 바꾸세요",
                "listing.maintenanceFee",
            )
        elif not m.itemsUnverifiable.applied or _blank(m.itemsUnverifiable.reason):
            err(
                "MAINTENANCE_UNCONFIRMED",
                "관리비가 확인되지 않았습니다 (확인 불가 사유를 기록하지 않으면 게시할 수 없습니다)",
                "listing.maintenanceFee",
            )
        else:
            warn(
                "MAINTENANCE_UNVERIFIABLE",
                "관리비를 ‘확인 불가’로 표시합니다. 사유가 고시상 예외에 해당하는지 담당자가 확인하세요",
                "listing.maintenanceFee",
                True,
            )
        return
    if m.status == "NONE":
        if amt is not None and amt != 0:
            err("MAINTENANCE_NONE_AMOUNT", "관리비 ‘없음’인데 금액이 입력되어 있습니다", "listing.maintenanceFee")
        return
    if not _pos_int(amt):
        err(
            "MAINTENANCE_AMOUNT",
            "관리비 금액(원)이 없거나 0 이하입니다. 관리비가 없으면 상태를 ‘없음’으로 선택하세요",
            "listing.maintenanceFee.monthlyKrw",
        )
        return
    for it in m.items:
        if _blank(it.name) or not _pos_int(it.amountKrw):
            err("MAINTENANCE_ITEM", f"관리비 비목이 올바르지 않습니다: {it.name or '(이름 없음)'}", "listing.maintenanceFee.items")
    if m.isFixed and amt >= 100_000:
        # 월 10만 원 이상 정액 관리비는 비목별 금액 표시 (확인 불가 시 예외)
        if len(m.items) == 0:
            if not m.itemsUnverifiable.applied or _blank(m.itemsUnverifiable.reason):
                err(
                    "MAINTENANCE_ITEMS_REQUIRED",
                    "월 10만 원 이상 정액 관리비는 비목별 금액을 표시해야 합니다 (확인 불가 시 예외 적용 + 사유 기록)",
                    "listing.maintenanceFee.items",
                )
            else:
                warn(
                    "MAINTENANCE_ITEMS_EXCEPTION",
                    "관리비 비목별 금액 확인 불가 예외를 적용했습니다. 요건을 담당자가 확인하세요",
                    "listing.maintenanceFee",
                    True,
                )
        elif sum((i.amountKrw if math.isfinite(i.amountKrw) else 0) for i in m.items) != amt:
            err("MAINTENANCE_ITEMS_SUM", "비목별 금액의 합계가 관리비 총액과 다릅니다", "listing.maintenanceFee.items")
    elif _blank(m.includedItemsNote):
        warn(
            "MAINTENANCE_INCLUDED_ITEMS",
            "월평균액 또는 10만 원 미만 관리비는 포함 비목 설명을 함께 적는 것을 권장합니다",
            "listing.maintenanceFee.includedItemsNote",
            True,
        )


def _validate_comparison(project: Project, err: Err, warn: Warn) -> None:
    c = project.comparison
    for r in c.reportedRows:
        if r.kind != "REPORTED_TRANSACTION":
            err("MIXED_KIND", f"신고 실거래 목록에 호가 행이 섞여 있습니다: {r.rowId}", "comparison.reportedRows")
    for r in c.askingRows:
        if r.kind != "ASKING":
            err("MIXED_KIND", f"호가 목록에 신고 실거래 행이 섞여 있습니다: {r.rowId}", "comparison.askingRows")
    if not _blank(c.naverUrl):
        p = parse_allowed_external_url(c.naverUrl)
        if not p.ok:
            warn("NAVER_URL", f"네이버 부동산 링크: {p.reason}", "comparison.naverUrl")
    sel = c.cardSelection
    if not sel.reported and not sel.asking:
        return
    if not profile_of(project.listing.propertyType).comparison:
        warn(
            "COMPARISON_APARTMENT_ONLY",
            "주변 매물 비교 카드는 아파트(같은 단지 기준)만 지원합니다. 이 매물 유형에서는 카드를 생략하고 매물·중개사무소 필수 표시는 유지합니다",
            "comparison",
        )
        return
    if not is_valid_date(c.queryDate):
        warn("QUERY_DATE_MISSING", "조회일이 없어 비교 카드를 만들 수 없습니다 (기본 영상에서 카드 생략)", "comparison.queryDate")
        return
    results = compute_results(project)

    def check(label: str, groups: CompareResult | None) -> None:
        if not groups:
            return
        lists = [groups.same, *([groups.nearby] if sel.nearby and groups.nearby else [])]
        for g in lists:
            for r in g.included:
                if not r.usage.videoReuseAllowed:
                    err(
                        "COMPARISON_NO_VIDEO_RIGHT",
                        f"{label}: 영상 재사용 권한이 확인되지 않은 자료가 비교 표본에 있습니다 ({r.rowId})",
                        "comparison",
                    )
                if _blank(r.source.name) or not is_valid_date(r.verifiedAt):
                    err("COMPARISON_NO_SOURCE", f"{label}: 출처 또는 확인일이 없는 자료가 비교 표본에 있습니다 ({r.rowId})", "comparison")
        if groups.review:
            warn(
                "COMPARISON_REVIEW",
                f"{label}: 단지 매칭·중복·본인 매물 여부가 모호한 {len(groups.review)}건은 자동 집계에서 제외되었습니다. 검토하세요",
                "comparison",
                True,
            )

    if sel.reported:
        check("신고 실거래", results.reported)
    if sel.asking:
        check("현재 호가", results.asking)
    for o in build_comparison_cards(project).omitted:
        if o.reason != "NOT_SELECTED":
            warn(f"CARD_OMITTED_{o.id}", f"{'신고 실거래' if o.id == 'REPORTED' else '현재 호가'} 카드 생략: {o.message}", "comparison")
