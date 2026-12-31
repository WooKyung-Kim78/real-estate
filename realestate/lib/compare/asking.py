"""현재 매물 호가(ASKING) CSV 가져오기. 앱에서 사용할 권한이 확인된 자체·제휴 데이터만 대상이다.

네이버 부동산 등 외부 사이트를 조회·파싱하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..csv import ImportRowError, decode_csv_bytes, parse_csv, parse_decimal, parse_integer_amount
from ..format import is_valid_date
from ..hash import sha256
from ..jsutil import js_slice, js_trim
from ..schema import ComparisonRow, ComplexRef, DealType, RowSource, RowUsage
from .molit import ImportResult

ASKING_CSV_HEADERS: tuple[str, ...] = (
    "행ID", "거래유형", "단지명", "시도", "시군구", "법정동", "지번", "전용면적", "층", "매매가(만원)",
    "보증금(만원)", "월차임(만원)", "출처", "출처구분", "확인일", "앱조회허용", "영상재사용허용", "권한근거", "매물참조ID",
)  # fmt: skip

_DEAL: dict[str, DealType] = {"매매": "SALE", "전세": "JEONSE", "월세": "MONTHLY_RENT"}


@dataclass
class AskingCsvInput:
    fileName: str
    bytes: bytes


def _yn(v: str) -> bool | None:
    s = js_trim(v).lower()
    if s in ("y", "yes", "true", "예", "허용", "1"):
        return True
    if s in ("n", "no", "false", "아니오", "불가", "0", ""):
        return False
    return None


def parse_asking_csv(input: AskingCsvInput) -> ImportResult:
    text, encoding = decode_csv_bytes(input.bytes)
    batch_id = sha256(text)[:8]
    res = ImportResult(batchId=batch_id, encoding=encoding)
    lines = parse_csv(text)
    if not lines:
        res.fileErrors.append("빈 파일입니다")
        return res
    header = [js_trim(c) for c in lines[0].cells]

    def idx(n: str) -> int:
        return header.index(n) if n in header else -1

    must = ["거래유형", "단지명", "시군구", "법정동", "전용면적", "출처", "확인일", "앱조회허용", "영상재사용허용"]
    missing = [m for m in must if idx(m) < 0]
    if missing:
        res.fileErrors.append(f"필수 열이 없습니다: {', '.join(missing)}")
        return res

    for line in lines[1:]:
        c = line.cells

        def g(n: str) -> str:
            i = idx(n)
            return js_trim(c[i] if i < len(c) else "") if i >= 0 else ""  # noqa: B023

        def fail(reason: str) -> None:
            res.errors.append(ImportRowError(lineNumber=line.lineNumber, reason=reason, raw=js_slice(line.raw, 0, 160)))  # noqa: B023

        deal_type = _DEAL.get(g("거래유형"))
        if deal_type is None:
            fail(f'거래유형을 알 수 없습니다: "{g("거래유형")}" (매매/전세/월세)')
            continue
        area = parse_decimal(g("전용면적"))
        if area is None or area <= 0:
            fail(f'전용면적을 읽을 수 없습니다: "{g("전용면적")}"')
            continue
        verified_at = g("확인일")
        if not is_valid_date(verified_at):
            fail(f'확인일 형식 오류(YYYY-MM-DD): "{verified_at}"')
            continue
        app = _yn(g("앱조회허용"))
        vid = _yn(g("영상재사용허용"))
        if app is None or vid is None:
            fail("앱조회허용/영상재사용허용 값은 Y 또는 N 이어야 합니다")
            continue
        # 빈 칸은 값 없음(None), 숫자가 아닌 칸은 오류
        floor_raw = g("층")
        floor = None if floor_raw == "" else parse_integer_amount(floor_raw)
        if floor_raw != "" and floor is None:
            fail(f'층을 읽을 수 없습니다: "{floor_raw}"')
            continue
        raws = [g("매매가(만원)"), g("보증금(만원)"), g("월차임(만원)")]
        price, dep, rent = (None if r == "" else parse_integer_amount(r) for r in raws)
        if any(r != "" and v is None for r, v in zip(raws, (price, dep, rent), strict=True)):
            fail("금액 열은 쉼표 외 문자 없이 만원 단위 정수여야 합니다")
            continue
        if deal_type == "SALE" and (price is None or price <= 0):
            fail("매매 거래의 매매가가 비었거나 0 이하입니다")
            continue
        if deal_type == "JEONSE" and (dep is None or dep <= 0):
            fail("전세 거래의 보증금이 비었거나 0 이하입니다")
            continue
        if deal_type == "MONTHLY_RENT" and (dep is None or dep <= 0 or rent is None or rent <= 0):
            fail("월세 거래는 보증금과 월차임이 모두 0보다 커야 합니다")
            continue
        kind_text = g("출처구분")
        res.rows.append(
            ComparisonRow(
                rowId=g("행ID") or f"asking-{batch_id}-{line.lineNumber}",
                kind="ASKING",
                dealType=deal_type,
                complex=ComplexRef(name=g("단지명"), sido=g("시도"), sigungu=g("시군구"), legalDong=g("법정동"), jibun=g("지번")),
                exclusiveAreaM2=area,
                floor=floor,
                priceManwon=price if deal_type == "SALE" else None,
                depositManwon=None if deal_type == "SALE" else dep,
                monthlyRentManwon=rent if deal_type == "MONTHLY_RENT" else None,
                source=RowSource(
                    name=g("출처") or "미상",
                    kind="PARTNER_CSV" if kind_text == "제휴" else "MANUAL" if kind_text == "수동" else "OWN_DATA",
                    fileName=input.fileName,
                ),
                verifiedAt=verified_at,
                cancelled="UNKNOWN",
                usage=RowUsage(appViewAllowed=app, videoReuseAllowed=vid, basis=g("권한근거")),
                listingRef=g("매물참조ID") or None,
                rawHash=sha256(js_trim(line.raw))[:16],
                importBatchId=batch_id,
                sourceRowNumber=line.lineNumber,
            )
        )
    return res
