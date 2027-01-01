"""도메인 스키마.

편집 중인 초안도 표현할 수 있도록 구조 검증은 느슨하게 두고, 게시 가능 여부는 validate.validate_listing_for_export() 가 판단한다.
금액은 만원 단위(…Manwon)로만 보관하며, 누락 값은 None 으로 남기고 0 으로 바꾸지 않는다.

필드 이름은 기존 프로젝트 JSON(data/projects/*.json)과 같은 camelCase 를 그대로 쓴다 (저장 파일·승인 해시 호환).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator

from .ai.types import SPACE_LABELS, AiDraft, SpaceLabel
from .fonts import DEFAULT_FONT, FontId

Num = int | float

DateStr = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]

DealType = Literal["SALE", "JEONSE", "MONTHLY_RENT"]
PropertyType = Literal["APARTMENT", "OFFICETEL", "VILLA", "COMMERCIAL", "LAND", "OTHER"]
CompareKind = Literal["ASKING", "REPORTED_TRANSACTION"]
YesNoUnknown = Literal["YES", "NO", "UNKNOWN"]

__all__ = ["SPACE_LABELS"]


class ExceptionRecord(BaseModel):
    applied: bool = False
    reason: str = ""


class PhotoRights(BaseModel):
    status: Literal["CONFIRMED", "UNCONFIRMED"] = "UNCONFIRMED"
    basis: str = ""


class PhotoPrivacyChecked(BaseModel):
    # 얼굴·우편물·차량번호·도어락 노출 여부를 각각 검토했는지
    faces: bool = False
    mail: bool = False
    vehiclePlate: bool = False
    doorLock: bool = False


class PhotoPrivacy(BaseModel):
    status: Literal["PENDING", "CLEARED", "ISSUES_FOUND"] = "PENDING"
    checked: PhotoPrivacyChecked = Field(default_factory=PhotoPrivacyChecked)
    reviewedBy: str = ""


class PhotoAi(BaseModel):
    # 이 사진을 외부 AI 공급자에 전송해도 되는지 (기본 불허)
    sendAllowed: bool = False
    # 얼굴·우편물·차량번호·도어락 등을 가린 사본 (원본은 변경하지 않음)
    maskedSrc: str | None = None
    maskedSha256: str | None = None
    maskedReviewed: bool = False
    captionSource: Literal["manual", "ai"] = "manual"
    draft: AiDraft | None = None


class Photo(BaseModel):
    photoId: str = Field(min_length=1)
    # public/ 기준 상대 경로 (예: local-media/abc.jpg)
    src: str = Field(min_length=1)
    spaceLabel: SpaceLabel = "기타 실내"
    order: int
    useInVideo: bool = True
    # 해당 매물(호실)의 실제 사진인지
    isActualPhotoOfListing: bool = False
    # 구조·전망 등을 바꾸는 생성형 보정 여부
    generativeEdited: bool = False
    rights: PhotoRights = Field(default_factory=PhotoRights)
    privacy: PhotoPrivacy = Field(default_factory=PhotoPrivacy)
    width: Num | None = None
    height: Num | None = None
    sha256: str | None = None
    caption: str = ""
    # 편집 화면 전용 직접 작성 설명 (AI 가 자동으로 덮어쓰지 않는다)
    description: str = ""
    ai: PhotoAi = Field(default_factory=PhotoAi)


class OfficeProfile(BaseModel):
    name: str = ""
    address: str = ""
    # 개설등록·변경신고 등으로 신고된 전화번호
    phone: str = ""
    phoneReported: bool = False
    registrationNumber: str = ""
    # 개업공인중개사 성명(법인은 대표자 성명). 중개보조원 정보는 보관·표시하지 않는다.
    brokerName: str = ""


class BrokerageRequest(BaseModel):
    confirmed: bool = False
    requestedAt: DateStr | None = None
    evidenceNote: str = ""


class Location(BaseModel):
    sido: str = ""
    sigungu: str = ""
    legalDong: str = ""
    # 지번 (예: 123-4)
    jibun: str = ""
    complexName: str = ""
    complexId: str | None = None
    # 건물의 동 (예: 101동). 호수는 광고에 쓰지 않으므로 보관하지 않는다.
    buildingDong: str = ""
    # 아파트 소재지 표기 예외(지번·건물 동 생략). 적용 시 사유 기록 필수
    exception: ExceptionRecord = Field(default_factory=ExceptionRecord)


class Floor(BaseModel):
    currentFloor: Num | None = None
    totalFloors: Num | None = None
    # 의뢰인이 원하지 않는 경우 해당 층을 저·중·고로 대체하는 예외
    exception: ExceptionRecord = Field(default_factory=ExceptionRecord)
    band: Literal["저층", "중층", "고층"] | None = None


class MoveIn(BaseModel):
    type: Literal["DATE", "IMMEDIATE", "NEGOTIABLE_PERIOD", "UNKNOWN"] = "UNKNOWN"
    date: DateStr | None = None
    # NEGOTIABLE_PERIOD: 당사자 합의로 조정 가능한 경우 초·중·하순
    period: Literal["초순", "중순", "하순"] | None = None
    periodMonth: str | None = None
    # 즉시입주는 실제로 확인된 경우에만
    immediateConfirmed: bool = False


class Parking(BaseModel):
    status: Literal["AVAILABLE", "NONE", "UNKNOWN"] = "UNKNOWN"
    spaces: Num | None = None
    note: str = ""


class MaintenanceItem(BaseModel):
    name: str
    amountKrw: Num


class MaintenanceFee(BaseModel):
    status: Literal["CONFIRMED", "NONE", "UNKNOWN"] = "UNKNOWN"
    monthlyKrw: Num | None = None
    isFixed: bool = True
    items: list[MaintenanceItem] = Field(default_factory=list)
    # 정액 10만원 이상이나 의뢰인이 세부내역을 제시하지 않아 비목별 금액을 확인할 수 없는 경우
    itemsUnverifiable: ExceptionRecord = Field(default_factory=ExceptionRecord)
    # 월평균액 표시 시 포함 비목 설명
    includedItemsNote: str = ""


OtherTermKind = Literal["SALE", "JEONSE", "MONTHLY_RENT", "YEARLY_RENT", "OTHER"]


class OtherTerm(BaseModel):
    """대표 거래 형태 외에 함께 제시하는 다른 금액 조건 (예: 월세 매물의 전세·연세 조건). 영상 ‘거래 조건’ 카드와 설명란에 모두 표시된다."""

    kind: OtherTermKind = "MONTHLY_RENT"
    # SALE: 매매가, YEARLY_RENT: 연세(만원)
    priceManwon: Num | None = None
    # JEONSE·MONTHLY_RENT: 보증금(만원)
    depositManwon: Num | None = None
    monthlyRentManwon: Num | None = None
    # 보충 설명(선납·협의 등). OTHER 는 이 문구가 곧 조건이다
    note: str = Field(default="", max_length=60)


class Direction(BaseModel):
    value: Literal["동", "서", "남", "북", "북동", "북서", "남동", "남서"] | None = None
    # 거실·안방 등 기준
    basis: str = ""


class BuildingRegistry(BaseModel):
    violationBuilding: YesNoUnknown = "UNKNOWN"
    unregistered: YesNoUnknown = "UNKNOWN"


class Listing(BaseModel):
    listingId: str = Field(min_length=1)
    # 개발·시연용 가상 데이터. True 이면 승인과 무관하게 게시용 내보내기 불가
    isTestData: bool = False
    propertyType: PropertyType = "APARTMENT"
    dealType: DealType
    engagement: Literal["BROKER_COMMISSION", "DIRECT_DEAL"] = "BROKER_COMMISSION"
    brokerageRequest: BrokerageRequest = Field(default_factory=BrokerageRequest)
    status: Literal["AVAILABLE", "CONTRACT_COMPLETED", "REQUEST_WITHDRAWN", "UNKNOWN"] = "UNKNOWN"
    statusCheckedAt: DateStr | None = None
    location: Location = Field(default_factory=Location)
    exclusiveAreaM2: Num | None = None
    # 건축물 용도(건축법 시행령 별표 1). 상가는 필수 (고시 제6조제4호). 기본값을 두지 않아 기존 승인 해시가 바뀌지 않는다
    buildingUse: str | None = None
    # 토지대장의 지목 (전·답·대 등). 토지는 필수 (고시 제5조제4호)
    landCategory: str | None = None
    salePriceManwon: Num | None = None
    jeonseDepositManwon: Num | None = None
    monthlyDepositManwon: Num | None = None
    monthlyRentManwon: Num | None = None
    # 가격 조정(협의) 가능 표시와 다른 금액 조건. 기본값(None)은 저장·승인 해시에서 빠져 기존 승인이 바뀌지 않는다 (가격 항목이라 ‘가격’ 버전에 포함)
    priceNegotiable: bool | None = None
    otherTerms: list[OtherTerm] | None = Field(default=None, max_length=5)
    floor: Floor = Field(default_factory=Floor)
    moveIn: MoveIn = Field(default_factory=MoveIn)
    rooms: Num | None = None
    bathrooms: Num | None = None
    useApprovalDate: DateStr | None = None
    parking: Parking = Field(default_factory=Parking)
    maintenanceFee: MaintenanceFee = Field(default_factory=MaintenanceFee)
    direction: Direction = Field(default_factory=Direction)
    buildingRegistry: BuildingRegistry = Field(default_factory=BuildingRegistry)
    # 영상 자막에 쓸 수 있는 사용자 문구 (공간별 소개 등). 우위·미확인 문구 검사 대상
    highlights: list[str] = Field(default_factory=list)
    # 사실 확인을 마친 문구 종류 (즉시입주·도보·옵션)
    verifiedClaims: list[Literal["IMMEDIATE_MOVE_IN", "WALK_TIME", "OPTIONS"]] = Field(default_factory=list)

    @field_validator("priceNegotiable")
    @classmethod
    def _negotiable_true_or_none(cls, v: bool | None) -> bool | None:
        return True if v else None

    @field_validator("otherTerms")
    @classmethod
    def _no_empty_terms(cls, v: list[OtherTerm] | None) -> list[OtherTerm] | None:
        return v or None


class ComplexRef(BaseModel):
    name: str = ""
    sido: str = ""
    sigungu: str = ""
    legalDong: str = ""
    jibun: str = ""
    complexId: str | None = None


class RowSource(BaseModel):
    name: str = ""
    kind: Literal["MOLIT_CSV", "MOLIT_API", "MANUAL", "PARTNER_CSV", "OWN_DATA"]
    fileName: str | None = None


class RowUsage(BaseModel):
    # 호가: 앱 조회 허용 / 영상 재사용 허용을 별도로 기록
    appViewAllowed: bool = False
    videoReuseAllowed: bool = False
    basis: str = ""


class ComparisonRow(BaseModel):
    rowId: str = Field(min_length=1)
    kind: CompareKind
    dealType: DealType
    complex: ComplexRef
    exclusiveAreaM2: Num | None = None
    floor: Num | None = None
    priceManwon: Num | None = None
    depositManwon: Num | None = None
    monthlyRentManwon: Num | None = None
    source: RowSource
    # 자료를 확인(조회·가져오기)한 날
    verifiedAt: DateStr | None = None
    # 신고 실거래: 계약일
    contractDate: DateStr | None = None
    # 신고 실거래: 취소(해제) 여부. 자료에 정보가 없으면 UNKNOWN
    cancelled: YesNoUnknown = "UNKNOWN"
    usage: RowUsage = Field(default_factory=RowUsage)
    # 호가 행이 홍보 대상 매물 자체임을 확인할 수 있는 식별자
    listingRef: str | None = None
    # 동일 레코드 판별용: 같은 값이 다른 가져오기 배치에서 다시 나타나면 확정 중복
    rawHash: str | None = None
    importBatchId: str | None = None
    sourceRowNumber: Num | None = None


class NearbyOptions(BaseModel):
    enabled: bool = False
    scope: Literal["SAME_LEGAL_DONG", "LISTED_COMPLEXES"] = "SAME_LEGAL_DONG"
    complexNames: list[str] = Field(default_factory=list)


class CompareOptions(BaseModel):
    # 앱 기본값(법정 기준 아님)
    areaToleranceM2: Num = 5
    recentDays: Num = 90
    minSample: Num = 3
    askingMaxAgeDays: Num = 7
    nearby: NearbyOptions = Field(default_factory=NearbyOptions)


class CardSelection(BaseModel):
    reported: bool = True
    asking: bool = False
    nearby: bool = False


class ComparisonConfig(BaseModel):
    # 조회일 (비교 기준일)
    queryDate: DateStr | None = None
    options: CompareOptions = Field(default_factory=CompareOptions)
    askingRows: list[ComparisonRow] = Field(default_factory=list)
    reportedRows: list[ComparisonRow] = Field(default_factory=list)
    cardSelection: CardSelection = Field(default_factory=CardSelection)
    # 사용자가 직접 입력한 네이버 부동산 원문 링크 (새 탭 열기 전용)
    naverUrl: str = ""


class ApprovalVersions(BaseModel):
    listing: str
    price: str
    status: str
    photos: str
    comparison: str
    terms: str


class Approval(BaseModel):
    approvedBy: str
    approvedAt: str
    # 승인 시점 대상 버전 (approval.compute_versions)
    versions: ApprovalVersions
    note: str = ""


class PhotoFact(BaseModel):
    space: SpaceLabel
    text: str = Field(min_length=1, max_length=60)


class Intake(BaseModel):
    """매물 메모(AI 정리)에서 가져온 사진 관련 사실. 원문 메모는 보관하지 않는다.

    사진 자막 초안의 참고 자료로만 쓰이며 승인 버전에는 포함되지 않는다.
    """

    analyzedAt: str = ""
    provider: str = ""
    model: str = ""
    photoFacts: list[PhotoFact] = Field(default_factory=list, max_length=20)
    # 항목으로 옮기지 못한 메모(연세·렌트 조건 등)와 사용자가 적은 내부 메모. 영상·설명란에는 쓰이지 않으며 승인 버전에도 포함되지 않는다
    notes: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=12)


# 영상 소리: 배경 음악(public/music 의 파일)과 아나운서 음성(장면별로 미리 만들어 저장한 클립). 승인 대상 버전에는 포함되지 않는다.
MUSIC_FILE_PATTERN = r"(?i)^[A-Za-z0-9_.-]{1,80}\.(?:mp3|wav|m4a|ogg)$"
DEFAULT_MUSIC = "bright-morning.wav"
MusicId = Annotated[str, StringConstraints(pattern=MUSIC_FILE_PATTERN)]


class NarrationClip(BaseModel):
    # 장면 낭독 문장의 해시. 문장이 바뀌면 이 클립은 쓰이지 않는다
    textHash: str = Field(min_length=1, max_length=40)
    src: str = Field(min_length=1, max_length=100)
    seconds: float = Field(gt=0, le=120)


class MusicConfig(BaseModel):
    id: MusicId | None = DEFAULT_MUSIC
    volume: float = Field(default=0.18, ge=0, le=1)


class NarrationConfig(BaseModel):
    enabled: bool = False
    voice: str = Field(default="", max_length=100)
    generatedAt: str = ""
    clips: list[NarrationClip] = Field(default_factory=list, max_length=40)


class AudioConfig(BaseModel):
    music: MusicConfig = Field(default_factory=MusicConfig)
    narration: NarrationConfig = Field(default_factory=NarrationConfig)


class Project(BaseModel):
    schemaVersion: Literal[1] = 1
    listing: Listing
    office: OfficeProfile
    photos: list[Photo] = Field(default_factory=list)
    comparison: ComparisonConfig = Field(default_factory=ComparisonConfig)
    approval: Approval | None = None
    intake: Intake | None = None
    # 영상 글씨체 (표시 방식이며 승인 대상 버전에는 포함되지 않는다)
    videoFont: FontId = DEFAULT_FONT
    audio: AudioConfig = Field(default_factory=AudioConfig)

    def to_json_dict(self) -> dict[str, Any]:
        """저장용 dict. 값이 없는 선택 항목은 키를 빼고(JSON 에 null 을 쓰지 않음), 의미 있는 null(음악 없음 등)만 남긴다."""
        d = self.model_dump(mode="json", exclude_none=True)
        d.setdefault("audio", {}).setdefault("music", {})["id"] = self.audio.music.id
        return d


def parse_project(data: Any) -> tuple[Project | None, list[str]]:
    """프로젝트 JSON 을 검증한다. 성공하면 (project, []), 실패하면 (None, ["경로: 메시지", ...])."""
    try:
        return Project.model_validate(data), []
    except ValidationError as e:
        return None, [f"{'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}" for err in e.errors()]
