"""안정적 JSON 직렬화와 SHA-256 (승인 대상 버전 기록용).

기존 TypeScript 구현(src/lib/hash.ts)과 **같은 문자열·같은 해시**를 만들어야 한다. 이미 저장된 승인 기록의 버전 값과 비교하기 때문이다.
- 키는 UTF-16 코드 단위 순서로 정렬한다 (JavaScript 기본 sort 와 같다).
- 값이 None 인 키는 빠진 것으로 본다 (TS 의 undefined). 배열 안의 None 은 null 이다.
- 숫자는 JavaScript 의 Number→문자열 규칙으로 쓴다 (1.0 → 1, 1e21 → 1e+21).
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def js_number(x: int | float) -> str:
    if isinstance(x, int):
        return str(x)
    if math.isnan(x) or math.isinf(x):
        return "null"
    if x == 0:
        return "0"
    if x.is_integer() and abs(x) < 2**53:
        return str(int(x))
    sign = "-" if x < 0 else ""
    tup = Decimal(repr(abs(x))).as_tuple()
    digits = "".join(str(d) for d in tup.digits).rstrip("0") or "0"
    exp = tup.exponent + (len("".join(str(d) for d in tup.digits)) - len(digits))
    k = len(digits)
    n = k + exp  # 값 = 0.digits × 10^n
    if k <= n <= 21:
        body = digits + "0" * (n - k)
    elif 0 < n <= 21:
        body = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        body = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        es = ("+" if e >= 0 else "-") + str(abs(e))
        body = digits + "e" + es if k == 1 else digits[0] + "." + digits[1:] + "e" + es
    return sign + body


def stable_stringify(value: Any) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return js_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(stable_stringify(v) for v in value) + "]"
    if isinstance(value, dict):
        keys = sorted((k for k, v in value.items() if v is not None), key=lambda k: str(k).encode("utf-16-be"))
        return "{" + ",".join(f"{json.dumps(str(k), ensure_ascii=False)}:{stable_stringify(value[k])}" for k in keys) + "}"
    raise TypeError(f"직렬화할 수 없는 값: {type(value).__name__}")


def hash_of(value: Any) -> str:
    return sha256(stable_stringify(value))[:16]
