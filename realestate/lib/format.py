from __future__ import annotations

import math
import re
from datetime import UTC, date, datetime, timedelta

from .jsutil import js_mod, js_number, js_number_text, js_round, js_to_fixed, to_locale_string
from .schema import DealType, Num

DEAL_LABEL: dict[DealType, str] = {"SALE": "매매", "JEONSE": "전세", "MONTHLY_RENT": "월세"}

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TRAILING_ZEROS = re.compile(r"0+\Z")


def format_manwon(v: Num | None) -> str:
    """12억 5,000만원 형식. 값이 없으면 '확인 불가' (0원으로 표시하지 않음)"""
    if v is None or not math.isfinite(v):
        return "확인 불가"
    eok = v // 10000 if isinstance(v, int) else math.floor(v / 10000)
    rest = js_mod(v, 10000)
    parts: list[str] = []
    if eok > 0:
        parts.append(f"{js_number(eok)}억")
    if rest > 0:
        parts.append(f"{to_locale_string(rest)}만원")
    elif eok > 0:
        return f"{js_number(eok)}억원"
    return " ".join(parts) or "0만원"


def format_krw(v: Num | None) -> str:
    if v is None or not math.isfinite(v):
        return "확인 불가"
    return f"{to_locale_string(v)}원"


def format_area(v: Num | None) -> str:
    if v is None or not math.isfinite(v):
        return "확인 불가"
    if isinstance(v, int) or v.is_integer():
        text = js_number(v)
    else:
        text = js_to_fixed(v, 2)
        text = _TRAILING_ZEROS.sub("", text)
        text = text.removesuffix(".")
    return f"{text}㎡"


def format_date_ko(d: str | None) -> str:
    if not d:
        return "확인 불가"
    pieces = d.split("-")
    y = pieces[0]
    m = pieces[1] if len(pieces) > 1 else None
    day = pieces[2] if len(pieces) > 2 else None
    return f"{y}년 {js_number_text(m)}월 {js_number_text(day)}일"


def is_valid_date(d: str | None) -> bool:
    if not d or not _DATE_RE.fullmatch(d):
        return False
    y, m, day = (int(x) for x in d.split("-"))
    # JavaScript 의 Date.UTC 는 0~99 년을 1900 년대로 해석하므로 이런 날짜는 같은 값으로 돌아오지 않는다
    if y < 100:
        return False
    try:
        date(y, m, day)
    except ValueError:
        return False
    return True


def _days_from_civil(y: int, m: int, d: int) -> int:
    """1970-01-01 기준 일수 (proleptic 그레고리력, 0000 년 포함). d 가 달의 길이를 넘으면 다음 달로 넘어간다."""
    y -= m <= 2
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _parse_utc_days(s: str) -> float:
    """Date.parse(`${s}T00:00:00Z`) 를 일 단위로. 해석할 수 없으면 NaN (V8 처럼 2월 30일 같은 값은 다음 달로 넘어간다)"""
    if not _DATE_RE.fullmatch(s):
        return math.nan
    y, m, day = (int(x) for x in s.split("-"))
    if not (1 <= m <= 12 and 1 <= day <= 31):
        return math.nan
    return float(_days_from_civil(y, m, day))


def days_between(from_: str, to: str) -> int | float:
    f = _parse_utc_days(from_)
    t = _parse_utc_days(to)
    if math.isnan(f) or math.isnan(t):
        return math.nan
    return js_round(t - f)


def today_kst(now: datetime | None = None) -> str:
    """한국 표준시(UTC+9) 기준 오늘 날짜(YYYY-MM-DD). now 를 주입할 수 있다 (시간대 없는 값은 UTC 로 본다)."""
    n = now or datetime.now(UTC)
    if n.tzinfo is None:
        n = n.replace(tzinfo=UTC)
    return (n.astimezone(UTC) + timedelta(hours=9)).strftime("%Y-%m-%d")
