"""매물 유형별 표시·검증 프로필.

근거: 국토교통부고시 제2024-748호 「중개대상물의 표시·광고 명시사항 세부기준」 제5조(토지)·제6조(건축물). docs/kr-listing-ad-rules.md §3-1 참고.
고시가 유형별로 다르게 정한 항목(지번·건물 동·방 수·관리비·방향 기준·용도·지목)만 프로필로 구분하고,
앱이 구분하지 못하는 예외(단독주택 여부, 건축법상 용도 분류, 입목·공장재단 등)는 ‘수동 검토 필요’ 경고로 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from .format import is_valid_date
from .schema import Listing, PropertyType

PROPERTY_LABEL: dict[PropertyType, str] = {
    "APARTMENT": "아파트",
    "OFFICETEL": "오피스텔",
    "VILLA": "빌라·다세대",
    "COMMERCIAL": "상가",
    "LAND": "토지",
    "OTHER": "기타",
}


def property_short_label(t: PropertyType) -> str:
    """제목·영상 칩에 쓰는 짧은 이름 (기타는 ‘매물’)"""
    return "매물" if t == "OTHER" else "빌라" if t == "VILLA" else PROPERTY_LABEL[t]


def area_word(t: PropertyType) -> str:
    """토지는 ‘전용’ 개념이 없어 ‘면적’으로 쓴다"""
    return "면적" if t == "LAND" else "전용면적"


def area_short(t: PropertyType) -> str:
    return "면적" if t == "LAND" else "전용"


@dataclass(frozen=True)
class PropertyProfile:
    # 단지·건물명을 요구하는가 ([앱 기준] 주택만. 고시는 건물명을 요구하지 않는다)
    complexName: bool
    # 소재지에 지번을 요구하는가 (고시 제6조제1호 가·나목: 주택. 상가 등은 읍·면·동·리까지 표시 가능)
    jibun: bool
    # 소재지에 건물의 동을 요구하는가 (고시 제6조제1호 나목: 단독주택을 제외한 주택·준주택)
    buildingDong: bool
    # 해당 층·총 층수 (고시 제6조제1호 나·다목, 제6호)
    floors: bool
    # 방 수 (제8호: 주택이 아닌 건축물은 생략 가능)
    rooms: bool
    # 욕실(또는 화장실) 수 (제8호: 주택이 아니어도 표시)
    bathrooms: bool
    # 방향 (제12호: 주거용은 주실, 그 밖의 건축물은 주된 출입구 기준)
    direction: bool
    directionBasis: Literal["MAIN_ROOM", "MAIN_ENTRANCE"]
    # 입주가능일 (제7호, 건축물만)
    moveIn: bool
    useApprovalDate: bool
    parking: bool
    # 관리비 필수 여부 (제11호: 주택·준주택 이외 건축물은 표시하지 않을 수 있음). 입력했다면 유형과 관계없이 검증한다
    maintenance: bool
    # 건축물대장·등기(위반건축물·미등기) 확인 (제4호)
    registry: bool
    # 건축물 용도(건축법 시행령 별표 1)를 직접 적어야 하는가 (제4호). 아파트·오피스텔·빌라는 유형 자체가 용도다
    buildingUse: bool
    # 토지대장의 지목을 적어야 하는가 (제5조제4호)
    landCategory: bool
    # 같은 단지 신고 실거래·호가 비교 카드 (국토교통부 아파트 실거래 기준)
    comparison: bool


_HOUSING = PropertyProfile(
    complexName=True, jibun=True, buildingDong=True, floors=True, rooms=True, bathrooms=True, direction=True, directionBasis="MAIN_ROOM", moveIn=True,
    useApprovalDate=True, parking=True, maintenance=True, registry=True, buildingUse=False, landCategory=False, comparison=False,
)  # fmt: skip
_NONE = PropertyProfile(
    complexName=False, jibun=False, buildingDong=False, floors=False, rooms=False, bathrooms=False, direction=False, directionBasis="MAIN_ENTRANCE", moveIn=False,
    useApprovalDate=False, parking=False, maintenance=False, registry=False, buildingUse=False, landCategory=False, comparison=False,
)  # fmt: skip

PROPERTY_PROFILE: dict[PropertyType, PropertyProfile] = {
    "APARTMENT": replace(_HOUSING, comparison=True),
    "OFFICETEL": _HOUSING,
    "VILLA": _HOUSING,
    "COMMERCIAL": replace(
        _HOUSING,
        complexName=False,
        jibun=False,
        buildingDong=False,
        rooms=False,
        maintenance=False,
        directionBasis="MAIN_ENTRANCE",
        buildingUse=True,
    ),
    "LAND": replace(_NONE, landCategory=True),
    "OTHER": _NONE,
}


def profile_of(t: PropertyType) -> PropertyProfile:
    return PROPERTY_PROFILE.get(t) or PROPERTY_PROFILE["OTHER"]


def required_items_text(t: PropertyType) -> list[str]:
    """유형별 필수 표시 항목 요약 (화면 안내용). 근거는 docs/kr-listing-ad-rules.md §3-1"""
    p = profile_of(t)
    loc = ("(지번·건물의 동)" if p.buildingDong else "(지번)") if p.jibun else "(시·군·구·법정동)"
    items = [f"소재지{loc}", f"{area_word(t)}(㎡)", "가격", "거래 형태"]
    if p.landCategory:
        items.append("지목")
    if p.buildingUse:
        items.append("건축물 용도")
    if p.floors:
        items.append("해당 층·총 층수")
    if p.rooms:
        items.append("방 수")
    if p.bathrooms:
        items.append("욕실(화장실) 수" if t == "COMMERCIAL" else "욕실 수")
    if p.useApprovalDate:
        items.append("사용승인일")
    if p.parking:
        items.append("주차대수")
    if p.maintenance:
        items.append("관리비")
    if p.direction:
        items.append("방향(주된 출입구 기준)" if p.directionBasis == "MAIN_ENTRANCE" else "방향(거실·안방 등 주실 기준)")
    if p.registry:
        items.append("위반건축물·미등기 여부")
    if p.moveIn:
        items.append("입주가능일")
    return items


def move_in_missing(listing: Listing) -> bool:
    """입주가능일이 필수인 유형(건축물)인데 비었거나 ‘미확인’인가 (날짜 구분인데 날짜가 없는 경우 포함)"""
    if not profile_of(listing.propertyType).moveIn:
        return False
    m = listing.moveIn
    if m.type == "UNKNOWN":
        return True
    if m.type == "DATE":
        return not is_valid_date(m.date)
    if m.type == "NEGOTIABLE_PERIOD":
        return not (m.period and m.periodMonth)
    return False


def direction_basis_label(t: PropertyType) -> str:
    """방향 표시에 붙는 기준 (고시 제6조제12호: 주거용은 주실, 그 밖의 건축물은 주된 출입구)"""
    return "주된 출입구" if profile_of(t).directionBasis == "MAIN_ENTRANCE" else "거실·안방 등 주실"
