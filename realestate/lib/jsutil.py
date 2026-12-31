"""JavaScript 와 결과가 같아야 하는 숫자·문자열 처리 도우미.

기존 TypeScript 구현과 화면 글자·계산 결과가 바이트 단위로 같아야 해서, 언어마다 다른 부분(반올림, 나머지, 정규식 \\s·\\d, UTF-16 길이)을 맞춘다.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from .hash import js_number

__all__ = [
    "JS_SPACE",
    "js_len",
    "js_mod",
    "js_number",
    "js_number_text",
    "js_regex",
    "js_round",
    "js_slice",
    "js_to_fixed",
    "js_trim",
    "to_iso_string",
    "to_locale_string",
]

# JavaScript 정규식 \s 와 String.trim() 이 공백으로 보는 문자들 (Python 의 \s·strip() 과 조금 다르다)
JS_SPACE = "\t\n\v\f\r \u00a0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B)) + "\u2028\u2029\u202f\u205f\u3000\ufeff"


def js_trim(s: str) -> str:
    return s.strip(JS_SPACE)


def js_number_text(s: str | None) -> str:
    """`${Number(s)}` : 숫자가 아니면 NaN"""
    if s is None:
        return "NaN"
    t = js_trim(s)
    if t == "":
        return "0"
    if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", t):
        return js_number(float(t))
    return "NaN"


def js_round(x: float) -> int:
    """Math.round: .5 는 항상 위(+∞ 방향)로 올린다. Python round() 는 짝수로 반올림해서 다르다."""
    if isinstance(x, int):
        return x
    f = math.floor(x)
    return f + 1 if x - f >= 0.5 else f


def js_mod(a: float, b: float) -> int | float:
    """JavaScript 의 % : 부호는 나뉘는 수(a)를 따른다."""
    if isinstance(a, int) and isinstance(b, int):
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(a, b)


def js_to_fixed(x: float, digits: int) -> str:
    """Number.prototype.toFixed: 정확한 값 기준으로 동률이면 0 에서 먼 쪽으로 올린다."""
    q = Decimal(1).scaleb(-digits)
    return format(Decimal(x).quantize(q, rounding=ROUND_HALF_UP), "f")


def to_locale_string(x: float) -> str:
    """Number.prototype.toLocaleString('ko-KR'): 천 단위 쉼표, 소수는 최대 3자리."""
    if isinstance(x, int):
        return f"{x:,}"
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "∞" if x > 0 else "-∞"
    d = Decimal(repr(x)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    s = f"{d:,f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def to_iso_string(dt: datetime | None = None) -> str:
    """Date.prototype.toISOString: 항상 UTC, 밀리초 3자리, 끝에 Z (시간대 없는 값은 UTC 로 본다)"""
    d = dt or datetime.now(UTC)
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    d = d.astimezone(UTC)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def js_len(s: str) -> int:
    """String.length (UTF-16 코드 단위 수)"""
    return len(s.encode("utf-16-le")) // 2


def js_slice(s: str, start: int, end: int) -> str:
    """String.slice(start, end) (UTF-16 코드 단위 기준, 음수가 아닌 인덱스만)"""
    b = s.encode("utf-16-le")
    return b[start * 2 : end * 2].decode("utf-16-le", errors="surrogatepass")


_ESCAPE = re.compile(r"\\([sSd])|\\.|(\[)|(\])|(.)", re.DOTALL)


def js_regex(pattern: str, flags: int = 0) -> re.Pattern[str]:
    """JavaScript 정규식과 같은 뜻으로 컴파일한다: \\s 는 JS 공백 집합, \\d 는 ASCII 숫자."""
    out: list[str] = []
    in_class = False
    for m in _ESCAPE.finditer(pattern):
        esc = m.group(1)
        if esc == "s":
            out.append(JS_SPACE if in_class else f"[{JS_SPACE}]")
        elif esc == "S":
            if in_class:
                raise ValueError("문자 집합 안의 \\S 는 지원하지 않는다")
            out.append(f"[^{JS_SPACE}]")
        elif esc == "d":
            out.append("0-9" if in_class else "[0-9]")
        else:
            tok = m.group(0)
            if m.group(2) and not in_class:
                in_class = True
            elif m.group(3) and in_class:
                in_class = False
            out.append(tok)
    return re.compile("".join(out), flags)
