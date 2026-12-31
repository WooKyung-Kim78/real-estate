"""비교 엔진. 호가(ASKING)와 신고 실거래(REPORTED_TRANSACTION)는 항상 별도로 계산하며 섞지 않는다.

기본값(±5㎡, 90일, 3건)은 법정 기준이 아닌 변경 가능한 앱 기본값이다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Generic, Literal, NamedTuple, TypeVar

from ..format import days_between, is_valid_date
from ..jsutil import js_number, js_regex, js_round
from ..schema import CompareKind, CompareOptions, ComparisonRow, ComplexRef, Listing, Location, Num

ExclusionReason = Literal[
    "KIND_MISMATCH",
    "DEAL_TYPE_MISMATCH",
    "CANCELLED",
    "MISSING_FIELD",
    "INVALID_DATE",
    "NO_APP_USE_RIGHT",
    "SUBJECT_SELF",
    "FUTURE_DATE",
    "OUT_OF_PERIOD",
    "STALE_ASKING",
    "AREA_OUT_OF_RANGE",
    "DIFFERENT_COMPLEX",
    "CONFIRMED_DUPLICATE",
]

ReviewReason = Literal["COMPLEX_MATCH_UNCERTAIN", "POSSIBLE_DUPLICATE", "POSSIBLE_SUBJECT"]

REASON_LABEL: dict[str, str] = {
    "KIND_MISMATCH": "호가·실거래 종류가 달라 제외",
    "DEAL_TYPE_MISMATCH": "거래 유형이 달라 제외",
    "CANCELLED": "취소(해제) 거래 제외",
    "MISSING_FIELD": "필수 값 누락으로 제외",
    "INVALID_DATE": "날짜를 읽을 수 없어 제외",
    "NO_APP_USE_RIGHT": "앱 사용 권한 미확인으로 제외",
    "SUBJECT_SELF": "홍보 대상 매물 자체라 제외",
    "FUTURE_DATE": "조회일 이후 날짜라 제외",
    "OUT_OF_PERIOD": "비교 기간 밖이라 제외",
    "STALE_ASKING": "호가 확인일이 오래되어 제외",
    "AREA_OUT_OF_RANGE": "전용면적 범위 밖이라 제외",
    "DIFFERENT_COMPLEX": "다른 단지라 제외",
    "CONFIRMED_DUPLICATE": "확인된 중복이라 제외",
    "COMPLEX_MATCH_UNCERTAIN": "동일 단지 여부가 모호해 검토 필요",
    "POSSIBLE_DUPLICATE": "중복 여부가 모호해 검토 필요",
    "POSSIBLE_SUBJECT": "홍보 대상 매물일 수 있어 검토 필요",
}

R = TypeVar("R", bound=str)


@dataclass
class Verdict(Generic[R]):
    row: ComparisonRow
    reason: R
    detail: str


@dataclass
class Summary:
    n: int
    minManwon: Num
    medianManwon: Num
    maxManwon: Num
    # 월세 요약일 때만: 요약에 쓰인 공통 보증금
    depositManwon: Num | None = None


GroupName = Literal["SAME_COMPLEX", "NEARBY"]


@dataclass
class GroupResult:
    group: GroupName
    # 앱에서 유효 표본으로 인정된 행
    included: list[ComparisonRow]
    # 요약 대상 행 (월세는 보증금이 같은 행만)
    comparable: list[ComparisonRow]
    # 유효 표본 minSample 이상일 때만 생성되는 가격 범위
    summary: Summary | None
    insufficient: bool
    summaryOmittedReason: str | None = None


@dataclass
class CompareResult:
    kind: CompareKind
    queryDate: str
    options: CompareOptions
    same: GroupResult
    nearby: GroupResult | None
    excluded: list[Verdict[ExclusionReason]] = field(default_factory=list)
    review: list[Verdict[ReviewReason]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


_PAREN = js_regex(r"\([^)]*\)")
_SPACES = js_regex(r"\s+")


def normalize_complex_name(s: str) -> str:
    return _SPACES.sub("", _PAREN.sub("", s)).removesuffix("아파트").lower()


def _norm_place(s: str | None) -> str:
    return _SPACES.sub("", s or "")


ComplexMatch = Literal["SAME", "NEARBY", "DIFFERENT", "UNCERTAIN"]


def match_complex(subject: Location, row: ComplexRef, options: CompareOptions) -> ComplexMatch:
    s_name = normalize_complex_name(subject.complexName)
    r_name = normalize_complex_name(row.name)
    location_known = bool(subject.sigungu and subject.legalDong and row.sigungu and row.legalDong)
    same_dong = (
        location_known
        and _norm_place(subject.sigungu) == _norm_place(row.sigungu)
        and _norm_place(subject.legalDong) == _norm_place(row.legalDong)
    )

    def nearby() -> ComplexMatch:
        if not options.nearby.enabled or not same_dong:
            return "DIFFERENT"
        if options.nearby.scope == "SAME_LEGAL_DONG":
            return "NEARBY"
        return "NEARBY" if r_name in [normalize_complex_name(n) for n in options.nearby.complexNames] else "DIFFERENT"

    if subject.complexId and row.complexId:
        return "SAME" if subject.complexId == row.complexId else nearby()
    if not s_name or not r_name:
        return "UNCERTAIN"
    if s_name == r_name:
        if not location_known:
            return "UNCERTAIN"
        if not same_dong:
            return "DIFFERENT"
        if subject.jibun and row.jibun and _norm_place(subject.jibun) != _norm_place(row.jibun):
            return "DIFFERENT"
        return "SAME"
    # 이름이 서로 포함 관계이면(예: 1단지 표기 차이) 자동 매칭하지 않고 검토로 돌린다
    if min(len(s_name), len(r_name)) >= 3 and (r_name in s_name or s_name in r_name):
        return "UNCERTAIN"
    return nearby()


@dataclass
class SubjectPrice:
    price: Num | None
    deposit: Num | None
    rent: Num | None


def subject_price_fields(l: Listing) -> SubjectPrice:
    return SubjectPrice(l.salePriceManwon, l.jeonseDepositManwon if l.dealType == "JEONSE" else l.monthlyDepositManwon, l.monthlyRentManwon)


def _positive(v: Num | None) -> bool:
    return v is not None and math.isfinite(v) and v > 0


def _row_has_price(r: ComparisonRow) -> bool:
    if r.dealType == "SALE":
        return _positive(r.priceManwon)
    if r.dealType == "JEONSE":
        return _positive(r.depositManwon)
    return _positive(r.depositManwon) and _positive(r.monthlyRentManwon)


def _median(xs: list[Num]) -> Num:
    s = sorted(xs)
    m = len(s) // 2
    return s[m] if len(s) % 2 else js_round((s[m - 1] + s[m]) / 2)


def _join_text(v: Num | str | None) -> str:
    if v is None:
        return ""
    return v if isinstance(v, str) else js_number(v)


def _dup_key(r: ComparisonRow, group: str) -> str:
    parts = [
        group,
        r.dealType,
        r.exclusiveAreaM2,
        r.floor,
        r.priceManwon,
        r.depositManwon,
        r.monthlyRentManwon,
        r.contractDate if r.contractDate is not None else r.verifiedAt,
        r.complex.name,
        r.complex.jibun,
    ]
    return "|".join(_join_text(p) for p in parts)


def _value_of(r: ComparisonRow, deal_type: str) -> Num:
    v = r.priceManwon if deal_type == "SALE" else r.depositManwon if deal_type == "JEONSE" else r.monthlyRentManwon
    assert v is not None
    return v


def _summarize(group: GroupName, included: list[ComparisonRow], subject: Listing, options: CompareOptions) -> GroupResult:
    comparable = included
    omitted: str | None = None
    deposit: Num | None = None
    if subject.dealType == "MONTHLY_RENT":
        # 보증금이 다른 월세는 월 차임만으로 비교·순위화하지 않는다
        deposit = subject.monthlyDepositManwon
        comparable = [r for r in included if r.depositManwon == deposit] if _positive(deposit) else []
        if not _positive(deposit):
            omitted = "홍보 대상 매물의 보증금이 없어 월세를 비교할 수 없습니다"
        elif included and len(comparable) < len(included):
            omitted = (
                f"보증금이 같은 {len(comparable)}건만 월 차임 요약에 사용합니다 (보증금이 다른 {len(included) - len(comparable)}건 제외)"
            )
    insufficient = len(comparable) < options.minSample
    summary: Summary | None = None
    if not insufficient:
        values = [_value_of(r, subject.dealType) for r in comparable]
        summary = Summary(
            n=len(values),
            minManwon=min(values),
            medianManwon=_median(values),
            maxManwon=max(values),
            depositManwon=deposit if subject.dealType == "MONTHLY_RENT" else None,
        )
    return GroupResult(group, included, comparable, summary, insufficient, omitted)


def _same_amounts(row: ComparisonRow, s: Listing) -> bool:
    if s.dealType == "SALE":
        return row.priceManwon == s.salePriceManwon
    if s.dealType == "JEONSE":
        return row.depositManwon == s.jeonseDepositManwon
    return row.depositManwon == s.monthlyDepositManwon and row.monthlyRentManwon == s.monthlyRentManwon


@dataclass
class _Candidate:
    row: ComparisonRow
    group: GroupName


def compare_rows(kind: CompareKind, subject: Listing, rows: list[ComparisonRow], query_date: str, options: CompareOptions) -> CompareResult:
    excluded: list[Verdict[ExclusionReason]] = []
    review: list[Verdict[ReviewReason]] = []
    notes: list[str] = []

    def ex(row: ComparisonRow, reason: ExclusionReason, detail: str = "") -> None:
        excluded.append(Verdict(row, reason, detail or REASON_LABEL[reason]))

    def rv(row: ComparisonRow, reason: ReviewReason, detail: str = "") -> None:
        review.append(Verdict(row, reason, detail or REASON_LABEL[reason]))

    candidates: list[_Candidate] = []
    for row in rows:
        if row.kind != kind:
            ex(row, "KIND_MISMATCH", "호가와 신고 실거래는 서로 섞어 집계하지 않습니다")
            continue
        if row.dealType != subject.dealType:
            ex(row, "DEAL_TYPE_MISMATCH")
            continue
        if row.cancelled == "YES":
            ex(row, "CANCELLED")
            continue
        if not _positive(row.exclusiveAreaM2) or not _row_has_price(row):
            ex(row, "MISSING_FIELD", "전용면적 또는 금액이 없어 제외 (0원으로 대체하지 않음)")
            continue
        assert row.exclusiveAreaM2 is not None
        if kind == "ASKING":
            if not row.usage.appViewAllowed:
                ex(row, "NO_APP_USE_RIGHT")
                continue
            if row.listingRef and row.listingRef == subject.listingId:
                ex(row, "SUBJECT_SELF")
                continue
            if not is_valid_date(row.verifiedAt):
                ex(row, "INVALID_DATE", "호가 확인일이 없거나 형식이 잘못되었습니다")
                continue
            assert row.verifiedAt is not None
            age = days_between(row.verifiedAt, query_date)
            if age < 0:
                ex(row, "FUTURE_DATE")
                continue
            if age > options.askingMaxAgeDays:
                ex(row, "STALE_ASKING", f"확인일 {row.verifiedAt} ({js_number(age)}일 경과, 기본 {js_number(options.askingMaxAgeDays)}일)")
                continue
        else:
            if not is_valid_date(row.contractDate):
                ex(row, "INVALID_DATE", "계약일이 없거나 형식이 잘못되었습니다")
                continue
            assert row.contractDate is not None
            age = days_between(row.contractDate, query_date)
            if age < 0:
                ex(row, "FUTURE_DATE")
                continue
            if age > options.recentDays:
                ex(row, "OUT_OF_PERIOD", f"계약일 {row.contractDate} ({js_number(age)}일 전, 기본 {js_number(options.recentDays)}일)")
                continue
        if subject.exclusiveAreaM2 is None or abs(row.exclusiveAreaM2 - subject.exclusiveAreaM2) > options.areaToleranceM2 + 1e-9:
            base = "미입력" if subject.exclusiveAreaM2 is None else js_number(subject.exclusiveAreaM2)
            ex(
                row,
                "AREA_OUT_OF_RANGE",
                f"전용 {js_number(row.exclusiveAreaM2)}㎡ (기준 {base}㎡ ±{js_number(options.areaToleranceM2)}㎡ 밖)",
            )
            continue
        m = match_complex(subject.location, row.complex, options)
        if m == "DIFFERENT":
            ex(row, "DIFFERENT_COMPLEX", f"{row.complex.name} ({row.complex.sigungu} {row.complex.legalDong} {row.complex.jibun})".strip())
            continue
        if m == "UNCERTAIN":
            rv(
                row,
                "COMPLEX_MATCH_UNCERTAIN",
                f'단지명 "{row.complex.name}" 의 소재지·단지 식별 정보가 부족하거나 표기가 달라 자동 매칭하지 않았습니다',
            )
            continue
        if (
            kind == "ASKING"
            and m == "SAME"
            and not row.listingRef
            and row.floor is not None
            and row.floor == subject.floor.currentFloor
            and row.dealType == subject.dealType
            and abs(row.exclusiveAreaM2 - (-1 if subject.exclusiveAreaM2 is None else subject.exclusiveAreaM2)) < 0.005
            and _same_amounts(row, subject)
        ):
            rv(row, "POSSIBLE_SUBJECT", "동일 단지·면적·층·금액이라 홍보 대상 매물과 같은 물건일 수 있습니다")
            continue
        candidates.append(_Candidate(row, "SAME_COMPLEX" if m == "SAME" else "NEARBY"))

    # 중복 처리: 같은 레코드(동일 rowId, 다른 배치의 동일 원본 행)는 확정 중복 → 제외, 그 외 동일 조건은 모호 → 검토
    seen_ids: set[str] = set()
    seen_raw: dict[str, str | None] = {}
    after_confirmed: list[_Candidate] = []
    for c in candidates:
        raw = c.row.rawHash or None
        if c.row.rowId in seen_ids:
            ex(c.row, "CONFIRMED_DUPLICATE", "같은 행 ID 가 중복 입력되었습니다")
            continue
        seen_ids.add(c.row.rowId)
        if raw and raw in seen_raw and seen_raw[raw] != c.row.importBatchId:
            ex(c.row, "CONFIRMED_DUPLICATE", "다른 가져오기 파일에 동일한 원본 행이 있습니다")
            continue
        if raw and raw not in seen_raw:
            seen_raw[raw] = c.row.importBatchId
        after_confirmed.append(c)
    by_key: dict[str, list[_Candidate]] = {}
    for c in after_confirmed:
        by_key.setdefault(_dup_key(c.row, c.group), []).append(c)
    counted: list[_Candidate] = []
    for lst in by_key.values():
        if len(lst) == 1:
            counted.append(lst[0])
        else:
            for c in lst:
                rv(c.row, "POSSIBLE_DUPLICATE", f"동일 조건의 행이 {len(lst)}건 있어 중복인지 별개 거래인지 확인이 필요합니다")

    if kind == "REPORTED_TRANSACTION" and any(c.row.cancelled == "UNKNOWN" for c in counted):
        notes.append("일부 자료에는 취소(해제) 여부 정보가 없어 취소 여부를 확인하지 못했습니다.")

    same_rows = [c.row for c in counted if c.group == "SAME_COMPLEX"]
    near_rows = [c.row for c in counted if c.group == "NEARBY"]
    return CompareResult(
        kind=kind,
        queryDate=query_date,
        options=options,
        same=_summarize("SAME_COMPLEX", same_rows, subject, options),
        nearby=_summarize("NEARBY", near_rows, subject, options) if options.nearby.enabled else None,
        excluded=excluded,
        review=review,
        notes=notes,
    )


class SubjectRank(NamedTuple):
    rank: int
    of: int


def rank_subject_among_asking(subject: Listing, result: CompareResult) -> SubjectRank | None:
    """홍보 대상 매물의 호가가 같은 호가 표본 안에서 몇 번째인지 (앱 화면 참고용, 영상·설명란에는 쓰지 않는다).

    실거래와는 절대 비교하지 않으며, 월세는 보증금이 같은 표본에서만 계산한다.
    """
    if result.kind != "ASKING":
        return None
    group = result.same
    if group.insufficient:
        return None
    s = subject_price_fields(subject)
    mine = s.price if subject.dealType == "SALE" else s.deposit if subject.dealType == "JEONSE" else s.rent
    if mine is None or not _positive(mine):
        return None
    values = [_value_of(r, subject.dealType) for r in group.comparable]
    return SubjectRank(rank=sum(1 for v in values if v < mine) + 1, of=len(values) + 1)
