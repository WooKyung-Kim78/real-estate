"""신고 실거래 데이터 공급부.

이번 단계는 국토교통부 실거래가 공개시스템 CSV 만 구현한다. 공공데이터포털 API 는
같은 ImportResult 를 돌려주는 어댑터로 교체할 수 있으며, API 키 없이도 CSV 로 동작한다.

주의: CSV 열 이름은 공식 문서에서 확인하지 못했다. 알려진 열 이름(접두어)으로 방어적으로 읽고,
필수 열이 없으면 파일 전체를 오류로 보고한다.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from ..csv import ImportRowError, decode_csv_bytes, parse_csv, parse_decimal, parse_integer_amount
from ..format import is_valid_date
from ..hash import sha256
from ..jsutil import js_regex, js_slice, js_trim
from ..schema import ComparisonRow, ComplexRef, DealType, Num, RowSource, RowUsage


@dataclass
class ImportResult:
    batchId: str
    rows: list[ComparisonRow] = field(default_factory=list)
    errors: list[ImportRowError] = field(default_factory=list)
    # 파일 단위 문제 (열 누락·단위 불일치 등). 있으면 rows 는 비어 있다.
    fileErrors: list[str] = field(default_factory=list)
    encoding: str | None = None
    detected: Literal["SALE", "RENTAL"] | None = None


@dataclass
class CsvProviderInput:
    fileName: str
    bytes: bytes
    verifiedAt: str


_WHITESPACE = js_regex(r"\s+")
_SQUARE_METER = re.compile("[㎡m²]", re.IGNORECASE)
_NON_MANWON_UNIT = re.compile(r"\((?!만원)[^)]*원[^)]*\)")
_SIX_DIGITS = re.compile(r"[0-9]{6}")


def _norm(s: str) -> str:
    return _SQUARE_METER.sub("㎡", _WHITESPACE.sub("", s))


def _find_col(header: list[str], prefix: str) -> int:
    p = _norm(prefix)
    return next((i for i, h in enumerate(header) if _norm(h).startswith(p)), -1)


def split_region(full: str) -> dict[str, str]:
    t = [x for x in _WHITESPACE.split(js_trim(full)) if x]
    if len(t) < 3:
        return {"sido": t[0] if t else "", "sigungu": " ".join(t[1:-1]), "legalDong": t[-1] if len(t) > 1 else ""}
    return {"sido": t[0], "sigungu": " ".join(t[1:-1]), "legalDong": t[-1]}


_RANGE_SALE = (1_000, 5_000_000)
_RANGE_DEPOSIT = (100, 5_000_000)
_RANGE_RENT = (1, 10_000)


def parse_molit_csv(input: CsvProviderInput) -> ImportResult:
    text, encoding = decode_csv_bytes(input.bytes)
    batch_id = sha256(text)[:8]
    base = ImportResult(batchId=batch_id, encoding=encoding)
    lines = parse_csv(text)
    header_idx = next(
        (
            i
            for i, ln in enumerate(lines)
            if any(c.startswith("단지명") for c in map(_norm, ln.cells))
            and any(c.startswith(("거래금액", "보증금")) for c in map(_norm, ln.cells))
        ),
        -1,
    )
    if header_idx < 0:
        base.fileErrors.append("헤더 행을 찾지 못했습니다. ‘단지명’과 ‘거래금액’(매매) 또는 ‘보증금’(전월세) 열이 필요합니다.")
        return base
    header = [js_trim(c) for c in lines[header_idx].cells]
    is_sale = _find_col(header, "거래금액") >= 0
    base.detected = "SALE" if is_sale else "RENTAL"

    col_region = _find_col(header, "시군구")
    col_bunji = _find_col(header, "번지")
    col_bon = _find_col(header, "본번")
    col_bu = _find_col(header, "부번")
    col_name = _find_col(header, "단지명")
    col_kind = _find_col(header, "전월세구분")
    col_area = _find_col(header, "전용면적")
    col_ym = _find_col(header, "계약년월")
    col_day = _find_col(header, "계약일")
    col_price = _find_col(header, "거래금액")
    col_deposit = _find_col(header, "보증금")
    col_rent = _find_col(header, "월세금")
    col_floor = _find_col(header, "층")
    col_cancel = _find_col(header, "해제사유발생일")

    required = [
        ("시군구", col_region),
        ("단지명", col_name),
        ("전용면적", col_area),
        ("계약년월", col_ym),
        ("계약일", col_day),
        ("층", col_floor),
    ]
    required += [("거래금액", col_price)] if is_sale else [("보증금", col_deposit), ("월세금", col_rent), ("전월세구분", col_kind)]
    missing = [n for n, i in required if i < 0]
    if missing:
        base.fileErrors.append(f"필수 열이 없습니다: {', '.join(missing)}")
        return base
    # 금액 열 단위 표기가 있다면 만원이어야 한다
    for i in (col_price, col_deposit, col_rent):
        if i >= 0 and _NON_MANWON_UNIT.search(header[i]):
            base.fileErrors.append(f"금액 열 단위가 만원이 아닙니다: {header[i]}")
            return base

    def get(cells: list[str], i: int) -> str:
        return js_trim(cells[i] if i < len(cells) else "") if i >= 0 else ""

    for line in lines[header_idx + 1 :]:
        c = line.cells

        def fail(reason: str) -> None:
            base.errors.append(ImportRowError(lineNumber=line.lineNumber, reason=reason, raw=js_slice(line.raw, 0, 160)))  # noqa: B023

        if len(c) < len(header) - 2:
            fail(f"열 개수가 맞지 않습니다 (헤더 {len(header)}개, 행 {len(c)}개)")
            continue
        region = split_region(get(c, col_region))
        name = get(c, col_name)
        if not name:
            fail("단지명이 비어 있습니다")
            continue
        if not region["legalDong"]:
            fail("시군구(법정동) 정보를 읽을 수 없습니다")
            continue
        area = parse_decimal(get(c, col_area))
        if area is None or area <= 0:
            fail(f'전용면적을 읽을 수 없습니다: "{get(c, col_area)}"')
            continue
        ym = get(c, col_ym)
        day_n = parse_integer_amount(get(c, col_day))
        if not _SIX_DIGITS.fullmatch(ym) or day_n is None:
            fail(f'계약년월/계약일을 읽을 수 없습니다: "{ym}" "{get(c, col_day)}"')
            continue
        contract_date = f"{ym[:4]}-{ym[4:]}-{str(day_n).rjust(2, '0')}"
        if not is_valid_date(contract_date):
            fail(f"존재하지 않는 계약일입니다: {contract_date}")
            continue
        floor = parse_integer_amount(get(c, col_floor))
        if floor is None:
            fail(f'층을 읽을 수 없습니다: "{get(c, col_floor)}"')
            continue

        deal_type: DealType
        price: Num | None = None
        deposit: Num | None = None
        rent: Num | None = None
        if is_sale:
            deal_type = "SALE"
            p = parse_integer_amount(get(c, col_price))
            if p is None:
                fail(f'거래금액을 읽을 수 없습니다: "{get(c, col_price)}"')
                continue
            if p < _RANGE_SALE[0] or p > _RANGE_SALE[1]:
                fail(f"거래금액이 만원 단위 범위를 벗어났습니다: {p}")
                continue
            price = p
        else:
            kind = get(c, col_kind)
            dep = parse_integer_amount(get(c, col_deposit))
            if dep is None or dep < _RANGE_DEPOSIT[0] or dep > _RANGE_DEPOSIT[1]:
                fail(f'보증금을 읽을 수 없거나 만원 단위 범위를 벗어났습니다: "{get(c, col_deposit)}"')
                continue
            deposit = dep
            if kind == "전세":
                deal_type = "JEONSE"
                r = parse_integer_amount(get(c, col_rent))
                if r is not None and r != 0:
                    fail(f"전세인데 월세금이 있습니다: {r} — 거래 구분을 확인하세요")
                    continue
                # 전세의 월세금 0 은 '월세 없음'이라는 값이므로 필드를 비워 둔다
            elif kind == "월세":
                deal_type = "MONTHLY_RENT"
                r = parse_integer_amount(get(c, col_rent))
                if r is None or r < _RANGE_RENT[0] or r > _RANGE_RENT[1]:
                    fail(f'월세 거래의 월세금이 비었거나 범위를 벗어났습니다: "{get(c, col_rent)}"')
                    continue
                rent = r
            else:
                fail(f'전월세구분을 알 수 없습니다: "{kind}"')
                continue

        jibun = get(c, col_bunji) or "-".join(s for s in (get(c, col_bon), get(c, col_bu)) if s and s != "0")
        cancel_raw = get(c, col_cancel) if col_cancel >= 0 else None
        cancelled = "UNKNOWN" if cancel_raw is None else "YES" if cancel_raw else "NO"

        base.rows.append(
            ComparisonRow(
                rowId=f"molit-{batch_id}-{line.lineNumber}",
                kind="REPORTED_TRANSACTION",
                dealType=deal_type,
                complex=ComplexRef(name=name, **region, jibun=jibun),
                exclusiveAreaM2=area,
                floor=floor,
                priceManwon=price,
                depositManwon=deposit,
                monthlyRentManwon=rent,
                source=RowSource(name=molit_csv_provider.label, kind="MOLIT_CSV", fileName=input.fileName),
                verifiedAt=input.verifiedAt,
                contractDate=contract_date,
                cancelled=cancelled,
                usage=RowUsage(appViewAllowed=True, videoReuseAllowed=True, basis="공공 공개자료(국토교통부 실거래가 공개시스템)"),
                rawHash=sha256(js_trim(line.raw))[:16],
                importBatchId=batch_id,
                sourceRowNumber=line.lineNumber,
            )
        )
    return base


@dataclass(frozen=True)
class CsvProvider:
    id: str
    label: str
    parse: Callable[[CsvProviderInput], ImportResult]


molit_csv_provider = CsvProvider(id="MOLIT_CSV", label="국토교통부 실거래가 공개시스템 CSV", parse=parse_molit_csv)


class MolitApiProvider:
    """추후 공공데이터포털 API 어댑터 자리. 키가 없어도 앱의 나머지 기능은 CSV 로 동작한다."""

    id = "MOLIT_API"
    label = "공공데이터포털 API (미구현)"

    async def fetch_rows(self, api_key: str | None) -> ImportResult:
        raise NotImplementedError("공공데이터포털 API 연동은 이번 버전에서 구현되지 않았습니다. 국토교통부 CSV 를 사용하세요.")


molit_api_provider = MolitApiProvider()


class MergeResult(NamedTuple):
    rows: list[ComparisonRow]
    skipped: bool


def merge_imported_rows(existing: list[ComparisonRow], incoming: ImportResult) -> MergeResult:
    """이미 가져온 파일(같은 배치)이면 건너뛴다"""
    if incoming.rows and any(r.importBatchId == incoming.batchId for r in existing):
        return MergeResult(existing, True)
    return MergeResult([*existing, *incoming.rows], False)
