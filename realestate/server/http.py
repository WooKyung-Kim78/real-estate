"""FastAPI 용 HTTP 보조 계층: JSON 오류 모양, 본문 크기 제한, Host/Origin·CSRF 검사, 보안 헤더.

이 앱은 한 사람의 PC 에서만 돌고 로그인이 없다. 그래서 "이 PC 의 브라우저에서 열린 다른 웹사이트"가 로컬 API 를 부르지 못하게 하는 것이
유일한 접근 통제다. 방어는 세 겹이다.

1. Host 허용 목록 — Host 가 루프백(127.0.0.1·localhost·[::1])이 아니면 거부한다. 공격자의 도메인이 127.0.0.1 로 풀리는 DNS 리바인딩을 막는다.
2. Origin / Sec-Fetch-Site — 브라우저가 붙이는 이 헤더가 같은 출처가 아니면 상태를 바꾸는 요청(POST/PUT/PATCH/DELETE/OPTIONS)을 거부한다.
   웹소켓(NiceGUI 화면 연결)도 Origin 을 검사한다. /api/ 의 GET 도 다른 사이트가 부른 것이면 거부한다(Google 이 돌려보내는 OAuth 콜백만 예외).
3. /api/ 의 상태 변경 요청에는 사용자 정의 헤더 X-Requested-With 가 필요하다 — 다른 사이트는 CORS 사전 요청 없이는 붙일 수 없고, 이 서버는 CORS 를 허용하지 않는다.

모든 응답에는 보안 헤더(nosniff·frame 금지·CORP same-origin 등)가 붙고, JSON API 응답에는 엄격한 CSP 도 붙는다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("realestate.server")

_DEFAULT_PORTS = {"http": 80, "https": 443}
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
# 다른 사이트에서 사용자가 이동해 온 것(Google 로그인 뒤 돌아오는 주소 등)을 받아도 되는 /api/ GET 경로
_CROSS_SITE_NAVIGATION_OK = frozenset({"/api/youtube/callback"})


@dataclass(frozen=True)
class HttpConfig:
    # 루프백 외에 허용할 Host 이름(포트 제외, 소문자). HOST 를 루프백 밖으로 열었을 때만 쓴다(launcher·main 의 비루프백 허용 설정 참고).
    extra_hosts: frozenset[str] = frozenset()

    @classmethod
    def from_env(cls, env: Mapping[str, str | None]) -> HttpConfig:
        names = {n.strip().lower() for n in (env.get("ALLOWED_HOSTS") or "").split(",") if n.strip()}
        host = (env.get("HOST") or "").strip().lower()
        if env.get("ALLOW_NON_LOOPBACK_HOST") == "1" and host and host not in ("0.0.0.0", "::", "[::]"):
            names.add(host)  # 직접 열기로 한 바인딩 주소 자체는 Host 로 받는다
        return cls(extra_hosts=frozenset(names))


class HttpError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


# ---------- 응답 ----------
def send(status: int, body: Any, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={"cache-control": "no-store", **(headers or {})})


def api_error(status: int, code: str, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return send(status, {"error": {"code": code, "message": message}}, headers)


# ---------- 요청 본문 ----------
async def read_body(request: Request, limit: int) -> bytes:
    """본문을 limit 바이트까지만 읽는다. 선언된 길이나 실제 길이가 넘으면 413."""
    try:
        declared = int(request.headers.get("content-length", ""))
    except ValueError:
        declared = -1
    if declared > limit:
        raise HttpError(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HttpError(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다")
        chunks.append(chunk)
    return b"".join(chunks)


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


async def read_json(request: Request, limit: int = 1_000_000) -> dict[str, Any]:
    raw = (await read_body(request, limit)).decode("utf-8", errors="replace")
    if not raw.strip():
        return {}
    try:
        v = json.loads(raw, parse_constant=_reject_constant)
    except ValueError:
        raise HttpError(400, "BAD_JSON", "요청 형식(JSON)이 올바르지 않습니다") from None
    if not isinstance(v, dict):
        raise HttpError(400, "BAD_JSON", "요청 형식(JSON)이 올바르지 않습니다")
    return v


def json_body(limit: int = 10_000) -> Callable[[Request], Awaitable[dict[str, Any]]]:
    """FastAPI 의존성: Depends(json_body(10_000)) 로 크기가 제한된 JSON 객체를 받는다."""

    async def dep(request: Request) -> dict[str, Any]:
        return await read_json(request, limit)

    return dep


# ---------- 주소·출처 검사 ----------
def _host_of(v: str) -> str:
    return v.lower()


def _strip_port(host: str) -> str:
    i = host.rfind(":")
    return host[:i] if i != -1 and host[i + 1 :].isdigit() else host


def _url_host(url: str) -> str | None:
    """JS new URL(url).host (기본 포트 생략) 와 같은 결과. 주소가 아니면 None."""
    try:
        u = urlsplit(url)
        name = u.hostname
        port = u.port
    except ValueError:
        return None
    if not u.scheme or not name:
        return None
    host = f"[{name}]" if ":" in name else name
    return host if port is None or _DEFAULT_PORTS.get(u.scheme) == port else f"{host}:{port}"


def host_allowed(headers: Mapping[str, str], cfg: HttpConfig) -> bool:
    """Host 헤더 검증(DNS 리바인딩 방어). 루프백 이름(과 설정으로 추가한 이름)만 허용하고, 사용자 정보·경로가 섞인 값은 거부한다."""
    host = _host_of(headers.get("host", ""))
    if not host or any(c in host for c in "@/\\?# ,"):
        return False
    name = _strip_port(host)
    return name in LOOPBACK_HOSTS or name in cfg.extra_hosts


def origin_ok(headers: Mapping[str, str]) -> bool:
    """Origin 헤더가 있으면 요청을 받은 Host 와 같은 출처(http)여야 한다. 헤더가 없으면(주소창·curl 등 브라우저의 교차 출처 요청이 아닌 것) 통과."""
    origin = headers.get("origin")
    if origin is None:
        return True
    try:
        scheme = urlsplit(origin).scheme
    except ValueError:
        return False
    o_host = _url_host(origin)  # "null"·"chrome-extension://…" 같은 값은 None 이거나 아래에서 걸러진다
    return scheme == "http" and o_host is not None and _host_of(o_host) == _host_of(headers.get("host", ""))


def fetch_site_ok(headers: Mapping[str, str], *, allow_navigation: bool = False) -> bool:
    """Sec-Fetch-Site(브라우저가 붙이는 요청 출처 표시). 같은 출처이거나 사용자가 주소창으로 연 것(none)만 통과한다.
    다른 포트의 localhost 페이지도 same-site 이므로 거부한다. allow_navigation 이면 다른 사이트에서 이동해 온 최상위 탐색도 허용한다."""
    site = headers.get("sec-fetch-site")
    if site is None or site in ("same-origin", "none"):
        return True
    return allow_navigation and headers.get("sec-fetch-mode") == "navigate" and headers.get("sec-fetch-dest") in (None, "document")


def csrf_ok(headers: Mapping[str, str], *, api: bool = True) -> bool:
    """상태를 바꾸는 요청의 CSRF 방어: Origin·Sec-Fetch-Site 가 같은 출처이고, /api/ 요청이면 X-Requested-With 도 있어야 한다."""
    if api and not headers.get("x-requested-with"):
        return False
    return origin_ok(headers) and fetch_site_ok(headers)


_API_CSP = (
    "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def security_headers(include_csp: bool = True) -> dict[str, str]:
    h = {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "same-origin",
        "permissions-policy": "camera=(), microphone=(), geolocation=()",
        # 다른 사이트가 이 서버의 사진·영상·스크립트를 <img>·<video>·<script> 로 끌어다 쓰지 못하게 한다
        "cross-origin-resource-policy": "same-origin",
    }
    if include_csp:
        h["content-security-policy"] = _API_CSP
    return h


# ---------- FastAPI 연결 ----------
class HttpGuardMiddleware:
    """모든 응답에 보안 헤더를 붙이고, Host·Origin·Sec-Fetch-Site 를 검사하며, /api/ 의 상태 변경 요청에 X-Requested-With 를 요구한다.
    처리되지 않은 예외는 요청 내용 없이 500 INTERNAL 로 바꾼다.

    엄격한 CSP 는 JSON API 응답(csp_prefixes)에만 붙인다. NiceGUI 화면은 인라인 스크립트와 웹소켓을 쓰므로 같은 CSP 로는 동작하지 않는다.
    """

    def __init__(self, app: ASGIApp, cfg: HttpConfig, api_prefix: str = "/api/", csp_prefixes: tuple[str, ...] = ("/api/",)) -> None:
        self.app = app
        self.cfg = cfg
        self.api_prefix = api_prefix
        self.csp_prefixes = csp_prefixes

    async def __call__(self, scope: Scope, receive: Receive, send_: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send_)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        path: str = scope.get("path", "/")
        is_api = path.startswith(self.api_prefix)
        if not host_allowed(headers, self.cfg):
            if scope["type"] == "websocket":
                return await send_({"type": "websocket.close", "code": 1008})
            return await self._respond(scope, receive, send_, path, api_error(403, "BAD_HOST", "허용되지 않은 주소입니다"))
        if scope["type"] == "websocket":
            if not (origin_ok(headers) and fetch_site_ok(headers)):
                return await send_({"type": "websocket.close", "code": 1008})
        else:
            blocked = self._blocked(scope["method"], path, is_api, headers)
            if blocked:
                resp = api_error(403, "CSRF", "요청을 확인할 수 없습니다. 페이지를 새로고침한 뒤 다시 시도하세요")
                if blocked == "cross-site":
                    resp = api_error(403, "CROSS_SITE", "다른 사이트에서 보낸 요청은 처리하지 않습니다")
                return await self._respond(scope, receive, send_, path, resp)
        sec = security_headers(include_csp=path.startswith(self.csp_prefixes))
        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [
                    *message["headers"],
                    *((k.encode("latin-1"), v.encode("latin-1")) for k, v in sec.items() if k.encode("latin-1") not in present),
                ]
            await send_(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as e:
            if started or scope["type"] != "http":
                raise
            log.error("[server] 오류 %s: %s", type(e).__name__, str(e).split("\n")[0])  # 요청 본문·키는 기록하지 않는다
            await self._respond(scope, receive, send_wrapper, path, api_error(500, "INTERNAL", "서버 오류가 발생했습니다"))

    @staticmethod
    def _blocked(method: str, path: str, is_api: bool, headers: Mapping[str, str]) -> str | None:
        """거부해야 하는 요청이면 사유('csrf'|'cross-site'), 아니면 None"""
        if method not in ("GET", "HEAD"):
            # OPTIONS(CORS 사전 요청)도 여기에 걸린다: 이 서버는 CORS 를 허용하지 않는다
            return None if csrf_ok(headers, api=is_api) else "csrf"
        if is_api and not fetch_site_ok(headers, allow_navigation=path in _CROSS_SITE_NAVIGATION_OK):
            return "cross-site"
        return None

    async def _respond(self, scope: Scope, receive: Receive, send_: Send, path: str, resp: Response) -> None:
        for k, v in security_headers(include_csp=path.startswith(self.csp_prefixes)).items():
            resp.headers.setdefault(k, v)
        await resp(scope, receive, send_)


def install_http(app: FastAPI, cfg: HttpConfig) -> None:
    """앱에 설정·가드 미들웨어·JSON 오류 처리기를 연결한다."""
    app.state.http_config = cfg
    app.add_middleware(HttpGuardMiddleware, cfg=cfg)

    @app.exception_handler(HttpError)
    async def _http_error(_: Request, e: HttpError) -> JSONResponse:  # type: ignore[misc]
        return api_error(e.status, e.code, e.message, e.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, __: RequestValidationError) -> JSONResponse:  # type: ignore[misc]
        return api_error(400, "BAD_REQUEST", "요청 형식이 올바르지 않습니다")

    @app.exception_handler(StarletteHTTPException)
    async def _starlette(_: Request, e: StarletteHTTPException) -> JSONResponse:  # type: ignore[misc]
        if e.status_code == 404:
            return api_error(404, "NOT_FOUND", "찾을 수 없습니다")
        return api_error(e.status_code, f"HTTP_{e.status_code}", str(e.detail), dict(e.headers or {}))
