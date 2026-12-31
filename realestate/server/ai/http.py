"""공급자 HTTP 호출 공통부: 타임아웃, 네트워크 오류 분류, JSON 파싱, HTTP 오류 분류.

공급자 원문 오류 메시지에는 키 조각이 섞일 수 있으므로 어떤 경우에도 사용자 안내·로그에 쓰지 않는다.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from realestate.lib.ai.types import CaptionError
from realestate.server.ai.network import FetchInit, FetchLike, to_network_error

_SAFE_CODE = re.compile(r"[A-Za-z0-9_.-]{1,60}")


def safe_code(v: Any) -> str | None:
    return v if isinstance(v, str) and _SAFE_CODE.fullmatch(v) else None


def url_host(url: str) -> str:
    """URL.host 와 같다: 호스트[:포트] (기본 포트는 생략)"""
    u = urlsplit(url)
    if not u.hostname:
        raise ValueError("invalid url")
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    default = {"http": 80, "https": 443}.get(u.scheme)
    return host if u.port is None or u.port == default else f"{host}:{u.port}"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def to_json_bytes(body: Any) -> bytes:
    """JSON.stringify 와 같은 형태(공백 없음, 비ASCII 그대로)로 직렬화한다."""
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


async def post_json(
    fetch: FetchLike,
    url: str,
    headers: dict[str, str],
    body: Any,
    timeout_ms: float,
    classify: Callable[[int, Any], CaptionError],
) -> dict[str, Any]:
    cm = asyncio.timeout(timeout_ms / 1000)
    try:
        async with cm:
            try:
                res = await fetch(
                    url, FetchInit(method="POST", headers={"content-type": "application/json", **headers}, body=to_json_bytes(body))
                )
            except Exception as e:
                raise to_network_error(e) from e
            try:
                parsed: Any = res.json()
            except ValueError:
                parsed = None
            if not res.is_success:
                raise classify(res.status_code, parsed)
            if not isinstance(parsed, dict):
                raise CaptionError("INVALID_RESPONSE", "not-json")
            return parsed
    except CaptionError:
        raise
    except Exception as e:
        if cm.expired():
            raise CaptionError("TIMEOUT") from e
        raise to_network_error(e) from e
