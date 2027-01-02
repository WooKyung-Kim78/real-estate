"""AI 공급자 호출용 네트워크 계층.

사내망(프록시·PAC) 환경에서도 공급자에 닿도록 경로를 고른다. 모두 백엔드 환경 변수이며 화면·저장소에 남기지 않는다.
  AI_PAC_URL    PAC 파일 주소(http/https) 또는 로컬 파일 경로. 요청 주소마다 FindProxyForURL 로 프록시를 고른다.
  AI_PROXY_URL  고정 프록시 (예: http://proxy.example.com:8080). 없으면 HTTPS_PROXY(http 주소는 HTTP_PROXY)를 따른다.
  NO_PROXY      고정 프록시를 쓰지 않을 호스트 (쉼표 구분, *, 접미사, host:port)
  AI_CA_BUNDLE  추가로 신뢰할 사내 루트 인증서(PEM) 파일. SSL_CERT_FILE / NODE_EXTRA_CA_CERTS 도 같은 용도로 읽는다.
우선순위: AI_PAC_URL > AI_PROXY_URL > HTTPS_PROXY/HTTP_PROXY > (system_proxy=True 일 때) Windows·macOS 시스템 프록시 > 직접 연결.
루프백 주소(127.0.0.1, localhost)는 항상 직접 연결한다.

TypeScript 판과의 차이 (의도적):
- PAC 해석은 pac-resolver + quickjs-wasi 대신 pypac(PACFile, 내부 JS 엔진 dukpy)을 쓴다.
- Windows 시스템 프록시: system_proxy=True 이면 레지스트리의 AutoConfigURL(PAC)과 ProxyServer/ProxyOverride 를 읽는다.
- macOS 시스템 프록시: system_proxy=True 이면 `scutil --proxy` 에서 자동 구성 URL(PAC)과 HTTP/HTTPS 프록시·예외 목록을 읽는다 (macos_proxy.py, 최선 노력).
  WPAD 자동 검색(DNS)은 느리고 불안정해 쓰지 않는다. 필요하면 AI_PAC_URL 로 PAC 주소를 직접 지정한다.
- 인증서: Node 의 --use-system-ca 에 해당하는 동작을 truststore(Windows 인증서 저장소, macOS 키체인)로 기본 적용한다 (운영체제별 분기 없이
  truststore 가 알아서 고른다). AI_CA_BUNDLE 이 있으면 표준 ssl 기본 컨텍스트 + 해당 PEM 을 신뢰한다 (이 경우 시스템 저장소는 쓰지 않는다).
- 한계: SOCKS 프록시와 NTLM/Kerberos 프록시는 지원하지 않는다. 기본 인증은 프록시 주소의 user:pass 로 가능하다.
"""

from __future__ import annotations

import asyncio
import re
import socket
import ssl
import sys
import threading
import urllib.request
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from urllib.request import url2pathname

import httpx

from realestate.lib.ai.types import CaptionError
from realestate.server.ai.macos_proxy import macos_bypass, read_macos_proxy

NetworkMode = Literal["direct", "proxy", "pac"]


@dataclass
class FetchInit:
    """fetch 호출 인자. 시간 제한은 호출자가 asyncio.timeout 으로 건다."""

    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None


FetchLike = Callable[[str, FetchInit], Awaitable[httpx.Response]]

CERT_CODES = {
    "SELF_SIGNED_CERT_IN_CHAIN",
    "UNABLE_TO_VERIFY_LEAF_SIGNATURE",
    "DEPTH_ZERO_SELF_SIGNED_CERT",
    "UNABLE_TO_GET_ISSUER_CERT_LOCALLY",
    "CERT_HAS_EXPIRED",
    "ERR_TLS_CERT_ALTNAME_INVALID",
}
CONNECT_HINT = {
    "ENOTFOUND": "주소(DNS)를 찾지 못했습니다. 사내망이면 프록시(PAC) 설정이 필요할 수 있습니다",
    "ECONNREFUSED": "연결이 거부되었습니다. 주소·포트 또는 프록시 주소를 확인하세요",
    "ETIMEDOUT": "연결 시간이 초과되었습니다. 방화벽이나 프록시(PAC) 설정을 확인하세요",
    "UND_ERR_CONNECT_TIMEOUT": "연결 시간이 초과되었습니다. 방화벽이나 프록시(PAC) 설정을 확인하세요",
    "ECONNRESET": "연결이 끊어졌습니다. 프록시가 요청을 차단했을 수 있습니다",
}
# OpenSSL X509_V_ERR_* → Node 의 오류 코드 이름
_VERIFY_CODES = {
    10: "CERT_HAS_EXPIRED",
    18: "DEPTH_ZERO_SELF_SIGNED_CERT",
    19: "SELF_SIGNED_CERT_IN_CHAIN",
    20: "UNABLE_TO_GET_ISSUER_CERT_LOCALLY",
    21: "UNABLE_TO_VERIFY_LEAF_SIGNATURE",
    62: "ERR_TLS_CERT_ALTNAME_INVALID",
}
# Windows 소켓 오류 번호
_WINERROR_CODES = {10060: "ETIMEDOUT", 10061: "ECONNREFUSED", 10054: "ECONNRESET", 11001: "ENOTFOUND", 11004: "ENOTFOUND"}


class ProxyConfigError(Exception):
    def __init__(
        self, code: Literal["PAC_LOAD_FAILED", "PAC_EVAL_FAILED", "PAC_UNSUPPORTED", "PROXY_URL_INVALID", "CA_BUNDLE_INVALID"], message: str
    ):
        super().__init__(message)
        self.code = code


class FetchError(Exception):
    """연결 단계 실패. 원인 코드(ECONNREFUSED 등)와 경유한 프록시(user:pass 제거)를 담는다."""

    def __init__(self, message: str, code: str | None = None, via: str | None = None):
        super().__init__(message)
        self.code = code
        self.via = via


def error_code(e: BaseException) -> str | None:
    """예외(와 그 원인 사슬)에서 Node 식 오류 코드를 찾는다."""
    seen: set[int] = set()
    cur: BaseException | None = e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        code = getattr(cur, "code", None)
        if isinstance(code, str) and code:
            return code
        if isinstance(cur, ssl.SSLCertVerificationError):
            return _VERIFY_CODES.get(cur.verify_code or 0, "UNABLE_TO_VERIFY_LEAF_SIGNATURE")
        winerror = getattr(cur, "winerror", None)
        if winerror in _WINERROR_CODES:
            return _WINERROR_CODES[winerror]
        if isinstance(cur, socket.gaierror):
            return "ENOTFOUND"
        if isinstance(cur, ConnectionRefusedError):
            return "ECONNREFUSED"
        if isinstance(cur, ConnectionResetError):
            return "ECONNRESET"
        if isinstance(cur, (httpx.ConnectTimeout, TimeoutError)):
            return "ETIMEDOUT"
        cur = cur.__cause__ or cur.__context__
    return None


def to_network_error(e: BaseException) -> CaptionError:
    """fetch 단계 실패를 사용자 안내용 오류로 바꾼다. 원인 코드를 함께 알려 주되 키·주소의 인증정보는 포함하지 않는다."""
    if isinstance(e, ProxyConfigError):
        if e.code == "CA_BUNDLE_INVALID":
            return CaptionError("NETWORK", e.code, f"사내 인증서 파일 오류: {e}. AI_CA_BUNDLE 을 확인하세요.")
        return CaptionError("NETWORK", e.code, f"프록시(PAC) 설정 오류: {e}. AI_PAC_URL / AI_PROXY_URL 을 확인하세요.")
    code = error_code(e)
    via = getattr(e, "via", None)
    detail = " via ".join(x for x in (code, via) if x)
    if code and code in CERT_CODES:
        return CaptionError(
            "NETWORK",
            detail,
            f"TLS 인증서를 신뢰하지 못했습니다({code}). 사내 TLS 검사(보안 프록시) 인증서일 가능성이 큽니다. "
            "사내 루트 인증서를 Windows 인증서 저장소(신뢰할 수 있는 루트 인증 기관) 또는 macOS 키체인(신뢰 설정 ‘항상 신뢰’)에 설치하거나 "
            "AI_CA_BUNDLE 로 인증서 파일(PEM)을 지정한 뒤 서버를 다시 시작하세요.",
        )
    if code and code in CONNECT_HINT:
        tail = f" 경유: {via}" if via and via != "DIRECT" else ""
        return CaptionError("NETWORK", detail, f"네트워크 오류({code}): {CONNECT_HINT[code]}.{tail}")
    return CaptionError("NETWORK", detail, f"네트워크 오류({code}): 인터넷·프록시·방화벽을 확인하세요." if code else None)


@dataclass(frozen=True)
class ProxyChoice:
    kind: Literal["DIRECT", "PROXY", "UNSUPPORTED"]
    url: str | None = None
    raw: str | None = None


def parse_pac_result(result: str) -> list[ProxyChoice]:
    """PAC 결과 문자열("PROXY a:8080; PROXY b:8080; DIRECT")을 순서대로 해석한다."""
    out: list[ProxyChoice] = []
    for part in (s.strip() for s in result.split(";")):
        if not part:
            continue
        tokens = part.split()
        kind = tokens[0].upper()
        target = " ".join(tokens[1:])
        if kind == "DIRECT":
            out.append(ProxyChoice("DIRECT"))
        elif kind in ("PROXY", "HTTP"):
            out.append(ProxyChoice("PROXY", url=f"http://{target}"))
        elif kind == "HTTPS":
            out.append(ProxyChoice("PROXY", url=f"https://{target}"))
        else:
            out.append(ProxyChoice("UNSUPPORTED", raw=kind))
    return out


def _is_loopback(u: Any) -> bool:
    return u.hostname in ("127.0.0.1", "localhost", "::1")


def _pac_file_path(source: str) -> Path:
    """PAC 주소가 file:// URI 이면 운영체제에 맞는 경로로 바꾼다 (POSIX 의 맨 앞 '/' 를 지우지 않는다). 그 밖에는 경로 그대로."""
    if not re.match(r"^file:", source, re.IGNORECASE):
        return Path(source)
    parts = urlsplit(source)
    path = parts.path
    if parts.netloc and parts.netloc.lower() != "localhost":
        path = f"//{parts.netloc}{path}"
    return Path(url2pathname(path))


def _safe_proxy(url: str) -> str:
    """로그·진단용: 사용자 이름·비밀번호 제거"""
    try:
        u = urlsplit(url)
        if not u.scheme or not u.hostname:
            return "(invalid)"
        host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
        return f"{u.scheme}://{host}{f':{u.port}' if u.port else ''}"
    except ValueError:
        return "(invalid)"


def _env_get(env: Mapping[str, str | None], *names: str) -> str | None:
    for n in names:
        v = (env.get(n) or "").strip()
        if v:
            return v
    return None


def _system_bypass(host: str) -> bool:
    """Windows 인터넷 옵션의 ‘예외’(ProxyOverride) 목록에 해당하는 호스트인가"""
    try:
        return bool(urllib.request.proxy_bypass_registry(host))  # type: ignore[attr-defined]
    except OSError:
        return False


def _no_proxy_match(host: str, port: int | None, env: Mapping[str, str | None]) -> bool:
    raw = _env_get(env, "NO_PROXY", "no_proxy")
    if not raw:
        return False
    host = host.lower()
    for item in (s.strip().lower() for s in raw.split(",")):
        if not item:
            continue
        if item == "*":
            return True
        h, _, p = item.rpartition(":") if re.fullmatch(r"[^:\[\]]+:\d+", item) else (item, "", "")
        if p and port is not None and int(p) != port:
            continue
        h = h.lstrip("*").lstrip(".")
        if host == h or host.endswith("." + h):
            return True
    return False


def make_ssl_context(env: Mapping[str, str | None]) -> ssl.SSLContext:
    """운영체제 인증서 저장소(Windows 저장소·macOS 키체인)를 신뢰하는 TLS 컨텍스트. 사내 TLS 검사 루트 인증서가 저장소에 있으면 그대로 통과한다."""
    extra = _env_get(env, "AI_CA_BUNDLE", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS")
    if extra:
        try:
            ctx = ssl.create_default_context()
            ctx.load_verify_locations(cafile=extra)
            return ctx
        except (OSError, ssl.SSLError) as e:
            raise ProxyConfigError("CA_BUNDLE_INVALID", f"인증서 파일을 불러오지 못했습니다 ({e})") from e
    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


_DEFAULT_SSL: ssl.SSLContext | None = None


async def default_fetch(url: str, init: FetchInit) -> httpx.Response:
    """네트워크 계층 없이 직접 연결하는 기본 fetch (공급자를 단독으로 쓸 때)."""
    global _DEFAULT_SSL
    if _DEFAULT_SSL is None:
        _DEFAULT_SSL = make_ssl_context({})
    async with httpx.AsyncClient(
        verify=_DEFAULT_SSL, trust_env=False, follow_redirects=True, timeout=httpx.Timeout(None, connect=10.0)
    ) as client:
        return await client.request(init.method, url, headers=init.headers, content=init.body)


class AiNetwork:
    """공급자 호출이 지나가는 경로. fetch 로 요청하고 choices 로 시도할 경로 목록을 확인한다 (테스트·진단용)."""

    def __init__(
        self,
        env: Mapping[str, str | None],
        *,
        pac_ttl_ms: int = 10 * 60_000,
        system_proxy: bool = False,
    ):
        self._env = env
        self._ttl = pac_ttl_ms / 1000
        self._pac_source = _env_get(env, "AI_PAC_URL")
        self._fixed_https = _env_get(env, "AI_PROXY_URL", "HTTPS_PROXY", "https_proxy")
        self._fixed_http = _env_get(env, "AI_PROXY_URL", "HTTP_PROXY", "http_proxy") or self._fixed_https
        self._system_static: dict[str, str] = {}
        self._system_bypass: Callable[[str], bool] | None = None
        self._system = False
        if not self._pac_source and not self._fixed_https and not self._fixed_http and system_proxy and sys.platform in ("win32", "darwin"):
            self._load_system_proxy()
        if self._pac_source:
            self.mode: NetworkMode = "pac"
        elif self._fixed_https or self._fixed_http or self._system_static:
            self.mode = "proxy"
        else:
            self.mode = "direct"
        self._ssl: ssl.SSLContext | None = None
        self._direct: httpx.AsyncClient | None = None
        self._proxies: dict[str, httpx.AsyncClient] = {}
        self._pac: tuple[Any, float] | None = None
        # PAC 의 JS 인터프리터는 만든 스레드에서만 쓴다 (dnsResolve 등으로 막혀도 이벤트 루프는 멈추지 않는다)
        self._pac_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pac")
        self._pac_lock = threading.Lock()

    def _load_system_proxy(self) -> None:
        if sys.platform == "darwin":
            self._load_macos_proxy()
        else:
            self._load_windows_proxy()

    def _load_macos_proxy(self) -> None:
        """macOS 네트워크 설정의 자동 프록시 구성(PAC) 또는 웹/보안 웹 프록시를 `scutil --proxy` 로 읽는다."""
        settings = read_macos_proxy()
        if settings.pac_url:
            self._pac_source = settings.pac_url
            self._system = True
            return
        self._system_static = {k: v for k, v in (("http", settings.http), ("https", settings.https)) if v}
        self._system_bypass = (lambda host: macos_bypass(host, settings)) if self._system_static else None
        self._system = bool(self._system_static)

    def _load_windows_proxy(self) -> None:
        """Windows 인터넷 옵션의 자동 구성 스크립트(PAC) 또는 수동 프록시를 읽는다."""
        try:
            from pypac.os_settings import autoconfig_url_from_registry

            self._pac_source = autoconfig_url_from_registry()
        except Exception:  # noqa: BLE001 - 레지스트리를 읽지 못하면 시스템 PAC 없이 진행한다
            self._pac_source = None
        if self._pac_source:
            self._system = True
            return
        try:
            proxies = urllib.request.getproxies_registry()  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - 레지스트리를 읽지 못하면 시스템 프록시 없이 진행한다
            proxies = {}
        self._system_static = {k: v for k, v in proxies.items() if k in ("http", "https") and v}
        self._system_bypass = _system_bypass if self._system_static else None
        self._system = bool(self._system_static)

    # --- 연결 도구 ---

    def _ssl_context(self) -> ssl.SSLContext:
        if self._ssl is None:
            self._ssl = make_ssl_context(self._env)
        return self._ssl

    def _client(self, proxy: str | None) -> httpx.AsyncClient:
        timeout = httpx.Timeout(None, connect=10.0)
        if proxy is None:
            if self._direct is None:
                self._direct = httpx.AsyncClient(verify=self._ssl_context(), trust_env=False, follow_redirects=True, timeout=timeout)
            return self._direct
        client = self._proxies.get(proxy)
        if client is None:
            try:
                client = httpx.AsyncClient(proxy=proxy, verify=self._ssl_context(), trust_env=False, follow_redirects=True, timeout=timeout)
            except (ValueError, httpx.InvalidURL) as e:
                raise ProxyConfigError("PROXY_URL_INVALID", "프록시 주소 형식이 올바르지 않습니다") from e
            self._proxies[proxy] = client
        return client

    async def aclose(self) -> None:
        clients = [c for c in (self._direct, *self._proxies.values()) if c is not None]
        self._direct = None
        self._proxies = {}
        for c in clients:
            await c.aclose()
        self._pac_pool.shutdown(wait=False)

    # --- PAC ---

    async def _load_pac_text(self, source: str) -> str:
        try:
            if re.match(r"^https?://", source, re.IGNORECASE):
                # PAC 파일 자체는 프록시 없이 직접 받는다
                async with asyncio.timeout(10):
                    res = await self._client(None).get(source)
                if not res.is_success:
                    raise RuntimeError(f"http {res.status_code}")
                return res.text
            return _pac_file_path(source).read_text(encoding="utf-8", errors="replace")
        except ProxyConfigError:
            raise
        except Exception as e:
            raise ProxyConfigError("PAC_LOAD_FAILED", f"PAC 파일을 불러오지 못했습니다 ({str(e) or type(e).__name__})") from e

    async def _compile_pac(self, text: str) -> Any:
        def build() -> Any:
            from pypac.parser import PACFile

            return PACFile(text)

        try:
            return await asyncio.get_running_loop().run_in_executor(self._pac_pool, build)
        except Exception as e:
            raise ProxyConfigError("PAC_EVAL_FAILED", f"PAC 파일을 해석하지 못했습니다 ({e})") from e

    async def _get_pac(self) -> Any:
        loop = asyncio.get_running_loop()
        if self._pac and loop.time() - self._pac[1] < self._ttl:
            return self._pac[0]
        text = await self._load_pac_text(self._pac_source or "")
        pac = await self._compile_pac(text)
        self._pac = (pac, loop.time())
        return pac

    # --- 경로 선택 ---

    async def choices(self, url: str) -> list[ProxyChoice]:
        u = urlsplit(url)
        if _is_loopback(u) or self.mode == "direct":
            return [ProxyChoice("DIRECT")]
        if self.mode == "proxy":
            return [self._static_choice(u)]
        pac = await self._get_pac()

        def evaluate() -> str:
            with self._pac_lock:
                return str(pac.find_proxy_for_url(url, u.hostname or ""))

        try:
            result = await asyncio.get_running_loop().run_in_executor(self._pac_pool, evaluate)
        except Exception as e:
            raise ProxyConfigError("PAC_EVAL_FAILED", f"PAC 실행 오류 ({e})") from e
        return parse_pac_result(result)

    def _static_choice(self, u: Any) -> ProxyChoice:
        host = u.hostname or ""
        if _no_proxy_match(host, u.port or (443 if u.scheme == "https" else 80), self._env):
            return ProxyChoice("DIRECT")
        if self._system_static:
            if self._system_bypass is not None and self._system_bypass(host):
                return ProxyChoice("DIRECT")
            proxy = self._system_static.get("https" if u.scheme == "https" else "http") or self._system_static.get("http")
        else:
            proxy = self._fixed_https if u.scheme == "https" else self._fixed_http
        return ProxyChoice("PROXY", url=proxy) if proxy else ProxyChoice("DIRECT")

    async def fetch(self, url: str, init: FetchInit) -> httpx.Response:
        listed = await self.choices(url)
        usable = [c for c in listed if c.kind != "UNSUPPORTED"]
        if not usable:
            kinds = ",".join((c.raw or "") if c.kind == "UNSUPPORTED" else c.kind for c in listed)
            raise ProxyConfigError("PAC_UNSUPPORTED", f"PAC 가 지원하지 않는 방식({kinds})만 반환했습니다. HTTP 프록시가 필요합니다")
        last: FetchError | None = None
        # PAC 의 순서를 따르되 연결 단계 실패이면 다음 후보로 넘어간다 (HTTP 응답을 받은 뒤에는 재시도하지 않는다)
        for c in usable:
            try:
                client = self._client(c.url if c.kind == "PROXY" else None)
                return await client.request(init.method, url, headers=init.headers, content=init.body)
            except ProxyConfigError:
                raise
            except Exception as e:  # noqa: BLE001 - 연결 단계의 모든 실패를 FetchError 로 바꿔 다음 후보로 넘어간다
                via = _safe_proxy(c.url or "") if c.kind == "PROXY" else "DIRECT"
                last = FetchError(type(e).__name__, error_code(e), via)
                last.__cause__ = e
        raise last or FetchError("request failed")


def create_ai_network(env: Mapping[str, str | None], *, pac_ttl_ms: int = 10 * 60_000, system_proxy: bool = False) -> AiNetwork:
    return AiNetwork(env, pac_ttl_ms=pac_ttl_ms, system_proxy=system_proxy)
