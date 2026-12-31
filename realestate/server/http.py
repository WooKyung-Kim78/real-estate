"""FastAPI 용 HTTP 보조 계층.

TypeScript 판 server/http.ts 의 기능(JSON 오류 모양, 본문 크기 제한, 쿠키, Host/Origin·CSRF 검사, 보안 헤더, 클라이언트 IP)을
프레임워크 비종속 함수와 FastAPI 연결부(install_http, 의존성)로 나눠 제공한다.
로그인 실패 잠금은 AuthService(auth.py) 안에 있다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote, urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .auth import AuthError, AuthService

if TYPE_CHECKING:
    from realestate.lib.app_types import SessionUser

log = logging.getLogger("realestate.server")

SESSION_COOKIE = "sid"
_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOOPBACK = {"127.0.0.1", "localhost", "[::1]"}
_URI_SAFE = "-_.!~*'()"  # encodeURIComponent 가 그대로 두는 문자


@dataclass(frozen=True)
class HttpConfig:
    production: bool = False
    # 운영에서 사이트의 공개 주소 (예: https://example.com). Host/Origin 검증과 쿠키 Secure 판단에 쓴다.
    app_origin: str | None = None
    # 리버스 프록시(Nginx) 뒤에 있을 때만 X-Forwarded-For 를 신뢰한다
    trust_proxy: bool = False
    cookie_secure: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str | None], production: bool | None = None) -> HttpConfig:
        prod = production if production is not None else env.get("NODE_ENV") == "production"
        origin = (env.get("APP_ORIGIN") or "").strip() or None
        if prod and not origin:
            raise ValueError("운영 환경에서는 APP_ORIGIN(사이트 공개 주소, 예: https://example.com)이 필요합니다")
        return cls(
            production=prod,
            app_origin=origin,
            trust_proxy=env.get("TRUST_PROXY") == "1",
            cookie_secure=(env.get("COOKIE_SECURE") != "0") if prod else False,
        )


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


def auth_error_response(e: AuthError, status: int | None = None) -> JSONResponse:
    headers = {"retry-after": str(e.retry_after_sec)} if e.retry_after_sec else {}
    return api_error(status or e.status, e.code, e.message, headers)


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


# ---------- 쿠키 ----------
def parse_cookies(header: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (header or "").split(";"):
        i = part.find("=")
        if i > 0:
            out[part[:i].strip()] = unquote(part[i + 1 :].strip())
    return out


def session_cookie(token: str, expires: datetime, cfg: HttpConfig) -> str:
    exp = format_datetime(expires.astimezone(UTC), usegmt=True)
    return "; ".join(
        [
            f"{SESSION_COOKIE}={quote(token, safe=_URI_SAFE)}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Expires={exp}",
            *(["Secure"] if cfg.cookie_secure else []),
        ]
    )


def clear_cookie(cfg: HttpConfig) -> str:
    return "; ".join(
        [
            f"{SESSION_COOKIE}=",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            "Expires=Thu, 01 Jan 1970 00:00:00 GMT",
            *(["Secure"] if cfg.cookie_secure else []),
        ]
    )


# ---------- 주소·출처 검사 ----------
def client_ip(headers: Mapping[str, str], peer: str | None, cfg: HttpConfig) -> str:
    """헤더 이름은 소문자 기준(Starlette Headers 는 대소문자 무관)."""
    if cfg.trust_proxy:
        xff = headers.get("x-forwarded-for", "").split(",")[0].strip()
        if xff:
            return xff
    return peer or "unknown"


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
    """Host 헤더 검증(DNS 리바인딩 방어). 운영은 APP_ORIGIN 의 호스트만, 개발은 루프백만 허용한다."""
    host = _host_of(headers.get("host", ""))
    if not host:
        return False
    if cfg.app_origin and host == _host_of(_url_host(cfg.app_origin) or "\0"):
        return True
    return not cfg.production and _strip_port(host) in _LOOPBACK


def csrf_ok(headers: Mapping[str, str], cfg: HttpConfig) -> bool:
    """상태를 바꾸는 요청의 CSRF 방어.

    (1) 사용자 정의 헤더 X-Requested-With 필수 — 다른 사이트의 폼·단순 요청으로는 붙일 수 없다,
    (2) Origin 헤더가 있으면 Host 와 같은 출처여야 한다. 쿠키는 SameSite=Lax 이므로 교차 사이트 POST 에는 실리지도 않는다.
    """
    if not headers.get("x-requested-with"):
        return False
    origin = headers.get("origin")
    if not origin:
        return True
    o_host = _url_host(origin)
    if o_host is None:
        return False
    o = _host_of(o_host)
    host = _host_of(headers.get("host", ""))
    if o == host:
        return True
    # 개발: 프록시가 Host 를 API 포트로 바꾸므로 루프백 출처끼리는 허용한다(운영에서는 적용 안 함)
    if not cfg.production and _strip_port(o) in _LOOPBACK and _strip_port(host) in _LOOPBACK:
        return True
    return bool(cfg.app_origin) and o == _host_of(_url_host(cfg.app_origin or "") or "\0")


_PROD_CSP = (
    "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def security_headers(cfg: HttpConfig, include_csp: bool = True) -> dict[str, str]:
    h = {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "same-origin",
        "permissions-policy": "camera=(), microphone=(), geolocation=()",
    }
    if cfg.production:
        if include_csp:
            h["content-security-policy"] = _PROD_CSP
        h["strict-transport-security"] = "max-age=31536000"
    return h


# ---------- FastAPI 연결 ----------
class HttpGuardMiddleware:
    """모든 응답에 보안 헤더를 붙이고, Host 를 검사하며, /api/ 의 상태 변경 요청에 CSRF 검사를 적용한다.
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
        if not host_allowed(headers, self.cfg):
            if scope["type"] == "websocket":
                return await send_({"type": "websocket.close", "code": 1008})
            return await self._respond(scope, receive, send_, path, api_error(403, "BAD_HOST", "허용되지 않은 주소입니다"))
        if scope["type"] == "http":
            mutating = scope["method"] not in ("GET", "HEAD")
            if mutating and path.startswith(self.api_prefix) and not csrf_ok(headers, self.cfg):
                resp = api_error(403, "CSRF", "요청을 확인할 수 없습니다. 페이지를 새로고침한 뒤 다시 시도하세요")
                return await self._respond(scope, receive, send_, path, resp)
        sec = security_headers(self.cfg, include_csp=path.startswith(self.csp_prefixes))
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

    async def _respond(self, scope: Scope, receive: Receive, send_: Send, path: str, resp: Response) -> None:
        for k, v in security_headers(self.cfg, include_csp=path.startswith(self.csp_prefixes)).items():
            resp.headers.setdefault(k, v)
        await resp(scope, receive, send_)


def install_http(app: FastAPI, cfg: HttpConfig, auth: AuthService) -> None:
    """앱에 설정·인증 서비스·가드 미들웨어·JSON 오류 처리기를 연결한다."""
    app.state.http_config = cfg
    app.state.auth = auth
    app.add_middleware(HttpGuardMiddleware, cfg=cfg)

    @app.exception_handler(HttpError)
    async def _http_error(_: Request, e: HttpError) -> JSONResponse:  # type: ignore[misc]
        return api_error(e.status, e.code, e.message, e.headers)

    @app.exception_handler(AuthError)
    async def _auth_error(_: Request, e: AuthError) -> JSONResponse:  # type: ignore[misc]
        return auth_error_response(e)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, __: RequestValidationError) -> JSONResponse:  # type: ignore[misc]
        return api_error(400, "BAD_REQUEST", "요청 형식이 올바르지 않습니다")

    @app.exception_handler(StarletteHTTPException)
    async def _starlette(_: Request, e: StarletteHTTPException) -> JSONResponse:  # type: ignore[misc]
        if e.status_code == 404:
            return api_error(404, "NOT_FOUND", "찾을 수 없습니다")
        return api_error(e.status_code, f"HTTP_{e.status_code}", str(e.detail), dict(e.headers or {}))


def _cfg(request: Request) -> HttpConfig:
    return request.app.state.http_config  # type: ignore[no-any-return]


def _auth(request: Request) -> AuthService:
    return request.app.state.auth  # type: ignore[no-any-return]


def session_token(request: Request) -> str | None:
    return parse_cookies(request.headers.get("cookie")).get(SESSION_COOKIE)


def request_ip(request: Request) -> str:
    return client_ip(request.headers, request.client.host if request.client else None, _cfg(request))


def require_session_user(request: Request) -> SessionUser:
    """로그인한 사용자 (비밀번호 변경 대기 상태 포함: /auth/me·logout·change-password 용). 아니면 401 + 쿠키 삭제."""
    user = _auth(request).get_session(session_token(request))
    if user is None:
        raise HttpError(401, "UNAUTHENTICATED", "로그인이 필요합니다", {"set-cookie": clear_cookie(_cfg(request))})
    return user


def require_user(request: Request) -> SessionUser:
    """로그인한 사용자. 임시 비밀번호 상태이면 403 PASSWORD_CHANGE_REQUIRED."""
    user = require_session_user(request)
    if user.mustChangePassword:
        raise HttpError(403, "PASSWORD_CHANGE_REQUIRED", "임시 비밀번호입니다. 먼저 비밀번호를 변경하세요")
    return user


def require_admin(request: Request) -> SessionUser:
    user = require_user(request)
    if user.role != "admin":
        raise HttpError(403, "FORBIDDEN", "관리자만 사용할 수 있습니다")
    return user
