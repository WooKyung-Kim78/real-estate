"""서버 모듈이 함께 쓰는 작은 도구 (base64 처리)."""

from __future__ import annotations

import base64
import binascii


def b64encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def b64decode(s: str) -> bytes | None:
    """표준 base64 를 복호화한다. 형식이 틀리면 None. 끝의 '=' 패딩은 없어도 받아들인다."""
    try:
        body = s.rstrip("=")
        return base64.b64decode(body + "=" * (-len(body) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None
