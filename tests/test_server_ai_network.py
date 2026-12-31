"""네트워크 계층: 프록시·PAC·오류 분류 (server/ai/network.test.ts 이식)"""

from __future__ import annotations

import asyncio
import json
import socket
import ssl
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio

from realestate.lib.ai.types import CaptionError, VisionCaptionInput, VisionImage
from realestate.server.ai.network import (
    AiNetwork,
    FetchError,
    FetchInit,
    ProxyChoice,
    ProxyConfigError,
    create_ai_network,
    error_code,
    make_ssl_context,
    parse_pac_result,
    to_network_error,
)
from realestate.server.ai.openai_compat import CompatConfig, OpenAiCompatibleProvider
from realestate.server.ai.registry import build_registry

TARGET = "http://gateway.test.invalid/api/v2/ping"  # 존재하지 않는 도메인: 프록시를 거쳐야만 응답이 온다


@dataclass
class Fake:
    proxy_port: int = 0
    backend_port: int = 0
    pac_port: int = 0
    pac_text: str = ""
    pac_hits: int = 0
    # 프록시가 받은 CONNECT(또는 전달) 요청: 대상 host:port 와 Proxy-Authorization
    connect_seen: list[dict[str, str | None]] = field(default_factory=list)
    # 터널 끝의 대상 서버가 받은 요청
    backend_seen: list[dict[str, str | None]] = field(default_factory=list)
    servers: list[asyncio.AbstractServer] = field(default_factory=list)
    nets: list[AiNetwork] = field(default_factory=list)

    def pac(self, body: str) -> str:
        self.pac_text = body
        return f"http://127.0.0.1:{self.pac_port}/proxy.pac"

    def net(self, env: dict[str, str | None], **kw: Any) -> AiNetwork:
        n = create_ai_network(env, **kw)
        self.nets.append(n)
        return n


def parse_head(head: bytes) -> tuple[str, dict[str, str]]:
    lines = head.decode("latin-1").split("\r\n")
    headers = {k.lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:] if ln)}
    return lines[0], headers


async def pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while data := await src.read(65536):
            dst.write(data)
            await dst.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        dst.close()


@pytest_asyncio.fixture
async def fake() -> AsyncIterator[Fake]:
    f = Fake()

    async def backend(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line, headers = parse_head(await reader.readuntil(b"\r\n\r\n"))
            length = int(headers.get("content-length", "0"))
            if length:
                await reader.readexactly(length)
            f.backend_seen.append({"url": line.split(" ")[1], "host": headers.get("host"), "authorization": headers.get("authorization")})
            body = json.dumps({"via": "fake-proxy"}).encode()
            head = b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\ncontent-length: " + str(len(body)).encode()
            writer.write(head + b"\r\n\r\n" + body)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            line, headers = parse_head(raw)
            method, target, version = line.split(" ")
            if method == "CONNECT":
                f.connect_seen.append({"target": target, "auth": headers.get("proxy-authorization")})
                if target.startswith("fail."):
                    writer.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    await writer.drain()
                    writer.close()
                    return
                up_r, up_w = await asyncio.open_connection("127.0.0.1", f.backend_port)
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
            else:
                # 일반 HTTP 요청은 절대 주소로 전달된다 (httpx 는 http 대상에 CONNECT 를 쓰지 않는다)
                u = urlsplit(target)
                f.connect_seen.append({"target": f"{u.hostname}:{u.port or 80}", "auth": headers.get("proxy-authorization")})
                up_r, up_w = await asyncio.open_connection("127.0.0.1", f.backend_port)
                origin = (u.path or "/") + (f"?{u.query}" if u.query else "")
                up_w.write(raw.replace(f"{method} {target} {version}".encode(), f"{method} {origin} {version}".encode(), 1))
            await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            writer.close()

    async def pac_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            f.pac_hits += 1
            body = f.pac_text.encode()
            head = (
                b"HTTP/1.1 200 OK\r\ncontent-type: application/x-ns-proxy-autoconfig\r\nconnection: close\r\ncontent-length: "
                + str(len(body)).encode()
            )
            writer.write(head + b"\r\n\r\n" + body)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    async def start(handler: Callable[..., Any]) -> int:
        s = await asyncio.start_server(handler, "127.0.0.1", 0)
        f.servers.append(s)
        return int(s.sockets[0].getsockname()[1])

    f.backend_port = await start(backend)
    f.proxy_port = await start(proxy)
    f.pac_port = await start(pac_server)
    yield f
    for n in f.nets:
        await n.aclose()
    for s in f.servers:
        s.close()


async def get(n: AiNetwork, url: str, **headers: str) -> httpx.Response:
    return await n.fetch(url, FetchInit(method="GET", headers=headers))


def test_parse_pac_result() -> None:
    assert parse_pac_result("PROXY a.example:8080; HTTPS b.example:443; SOCKS5 c.example:1080; DIRECT") == [
        ProxyChoice("PROXY", url="http://a.example:8080"),
        ProxyChoice("PROXY", url="https://b.example:443"),
        ProxyChoice("UNSUPPORTED", raw="SOCKS5"),
        ProxyChoice("DIRECT"),
    ]
    assert parse_pac_result("") == []


async def test_mode_priority() -> None:
    assert create_ai_network({}).mode == "direct"
    assert create_ai_network({"HTTPS_PROXY": "http://p:1"}).mode == "proxy"
    assert create_ai_network({"https_proxy": "http://p:1"}).mode == "proxy"
    assert create_ai_network({"HTTP_PROXY": "http://p:1"}).mode == "proxy"
    assert create_ai_network({"AI_PROXY_URL": "http://p:1"}).mode == "proxy"
    assert create_ai_network({"AI_PROXY_URL": "http://p:1", "AI_PAC_URL": "http://x/proxy.pac"}).mode == "pac"


async def test_fixed_proxy_forwards_request_with_proxy_auth(fake: Fake) -> None:
    n = fake.net({"AI_PROXY_URL": f"http://user:pw@127.0.0.1:{fake.proxy_port}"})
    r = await get(n, TARGET, authorization="Bearer k")
    assert r.json() == {"via": "fake-proxy"}
    assert fake.connect_seen[0]["target"] == "gateway.test.invalid:80"
    assert str(fake.connect_seen[0]["auth"]).startswith("Basic ")
    assert fake.backend_seen[0] == {"url": "/api/v2/ping", "host": "gateway.test.invalid", "authorization": "Bearer k"}


async def test_proxy_env_by_scheme_and_no_proxy(fake: Fake) -> None:
    proxy = f"http://127.0.0.1:{fake.proxy_port}"
    n = fake.net({"HTTPS_PROXY": proxy, "NO_PROXY": "internal.test.invalid,.corp.example,*.skip.test:8443"})
    assert await n.choices("https://api.openai.com/v1/responses") == [ProxyChoice("PROXY", url=proxy)]
    assert await n.choices("https://internal.test.invalid/x") == [ProxyChoice("DIRECT")]
    assert await n.choices("https://a.corp.example/x") == [ProxyChoice("DIRECT")]
    assert await n.choices("https://a.skip.test:8443/x") == [ProxyChoice("DIRECT")]
    assert await n.choices("https://a.skip.test/x") == [ProxyChoice("PROXY", url=proxy)]
    assert await create_ai_network({"HTTPS_PROXY": "http://p:1", "NO_PROXY": "*"}).choices("https://api.openai.com/") == [
        ProxyChoice("DIRECT")
    ]
    # http 주소는 HTTP_PROXY, 없으면 HTTPS_PROXY 를 쓴다. https 주소에 HTTP_PROXY 만 있으면 직접 연결한다
    assert await n.choices("http://gateway.test.invalid/") == [ProxyChoice("PROXY", url=proxy)]
    only_http = create_ai_network({"HTTP_PROXY": "http://hp:1"})
    assert await only_http.choices("http://gateway.test.invalid/") == [ProxyChoice("PROXY", url="http://hp:1")]
    assert await only_http.choices("https://api.openai.com/") == [ProxyChoice("DIRECT")]


async def test_loopback_is_always_direct(fake: Fake) -> None:
    n = fake.net({"AI_PROXY_URL": f"http://127.0.0.1:{fake.proxy_port}"})
    assert await n.choices(f"http://127.0.0.1:{fake.pac_port}/x") == [ProxyChoice("DIRECT")]
    assert await n.choices("http://localhost:1/x") == [ProxyChoice("DIRECT")]
    fake.pac_text = 'function FindProxyForURL(){return "DIRECT";}'
    r = await get(n, f"http://127.0.0.1:{fake.pac_port}/direct")
    assert r.is_success
    assert fake.connect_seen == []


async def test_pac_selects_proxy_per_url_and_caches(fake: Fake) -> None:
    js = f'function FindProxyForURL(url, host) {{ if (shExpMatch(host, "*.test.invalid")) return "PROXY 127.0.0.1:{fake.proxy_port}"; return "DIRECT"; }}'
    n = fake.net({"AI_PAC_URL": fake.pac(js)})
    assert await n.choices("https://gateway.test.invalid/x") == [ProxyChoice("PROXY", url=f"http://127.0.0.1:{fake.proxy_port}")]
    assert await n.choices("https://api.openai.com/v1/responses") == [ProxyChoice("DIRECT")]
    r = await get(n, TARGET)
    assert r.json() == {"via": "fake-proxy"}
    assert fake.connect_seen[0]["target"] == "gateway.test.invalid:80"
    assert fake.backend_seen[0]["url"] == "/api/v2/ping"
    assert fake.pac_hits == 1


async def test_pac_reloaded_after_ttl(fake: Fake) -> None:
    url = fake.pac('function FindProxyForURL(){ return "DIRECT"; }')
    n = fake.net({"AI_PAC_URL": url}, pac_ttl_ms=0)
    await n.choices("https://a.example/")
    await n.choices("https://a.example/")
    assert fake.pac_hits == 2


async def test_pac_from_local_file(tmp_path: Any) -> None:
    f = tmp_path / "proxy.pac"
    f.write_text('function FindProxyForURL(){ return "PROXY p.example:3128; DIRECT"; }', encoding="utf-8")
    for source in (str(f), f.resolve().as_uri()):
        n = create_ai_network({"AI_PAC_URL": source})
        assert await n.choices("https://api.openai.com/") == [ProxyChoice("PROXY", url="http://p.example:3128"), ProxyChoice("DIRECT")]
        await n.aclose()


async def test_pac_skips_unreachable_proxy(fake: Fake) -> None:
    url = fake.pac(f'function FindProxyForURL(){{ return "PROXY 127.0.0.1:1; PROXY 127.0.0.1:{fake.proxy_port}; DIRECT"; }}')
    r = await get(fake.net({"AI_PAC_URL": url}), TARGET)
    assert r.json() == {"via": "fake-proxy"}


async def test_https_target_requests_connect_tunnel(fake: Fake) -> None:
    url = fake.pac(f'function FindProxyForURL(){{ return "PROXY 127.0.0.1:{fake.proxy_port}"; }}')
    # 'fail.' 대상은 프록시가 거절하므로 요청은 실패하지만 CONNECT 대상은 확인할 수 있다
    with pytest.raises(FetchError):
        await get(fake.net({"AI_PAC_URL": url}), "https://fail.test.invalid/api/v2")
    assert [c["target"] for c in fake.connect_seen] == ["fail.test.invalid:443"]


async def test_pac_failures_are_distinguished(fake: Fake) -> None:
    with pytest.raises(ProxyConfigError) as e1:
        await get(fake.net({"AI_PAC_URL": "http://127.0.0.1:1/none.pac"}), TARGET)
    assert e1.value.code == "PAC_LOAD_FAILED"
    with pytest.raises(ProxyConfigError) as e2:
        await get(fake.net({"AI_PAC_URL": fake.pac("this is not javascript {{{")}), TARGET)
    assert e2.value.code == "PAC_EVAL_FAILED"
    with pytest.raises(ProxyConfigError) as e3:
        await get(fake.net({"AI_PAC_URL": fake.pac('function FindProxyForURL(){ return "SOCKS5 127.0.0.1:1080"; }')}), TARGET)
    assert e3.value.code == "PAC_UNSUPPORTED"


async def test_invalid_proxy_url_and_ca_bundle() -> None:
    n = create_ai_network({"AI_PROXY_URL": "not a proxy"})
    with pytest.raises(ProxyConfigError) as e:
        await get(n, "https://api.openai.com/")
    assert e.value.code == "PROXY_URL_INVALID"
    with pytest.raises(ProxyConfigError) as e2:
        make_ssl_context({"AI_CA_BUNDLE": "C:\\no\\such\\ca.pem"})
    assert e2.value.code == "CA_BUNDLE_INVALID"
    assert isinstance(make_ssl_context({}), ssl.SSLContext)


# ---------- 공급자 통합 ----------

CFG = CompatConfig("http://gateway.test.invalid/api/v2", "gw", "m", "json_schema")


def make_input() -> VisionCaptionInput:
    return VisionCaptionInput(model="m", image=VisionImage("image/jpeg", bytes([1])), timeoutMs=3000)


async def test_proxy_config_error_is_network_error_without_key_leak(fake: Fake) -> None:
    n = fake.net({"AI_PAC_URL": "http://127.0.0.1:1/none.pac"})
    p = OpenAiCompatibleProvider(CFG, n.fetch)
    with pytest.raises(CaptionError) as ei:
        await p.generate(make_input(), {"OPENAI_COMPAT_API_KEY": "SECRET-KEY"})
    e = ei.value
    assert e.code == "NETWORK"
    assert e.detail == "PAC_LOAD_FAILED"
    assert "AI_PAC_URL" in str(e)
    assert "SECRET-KEY" not in str(e)


async def test_compat_request_goes_through_pac_proxy(fake: Fake) -> None:
    url = fake.pac(f'function FindProxyForURL(){{ return "PROXY 127.0.0.1:{fake.proxy_port}"; }}')
    p = OpenAiCompatibleProvider(CFG, fake.net({"AI_PAC_URL": url}).fetch)
    # 대상 서버는 고정 JSON 으로 답하므로 INVALID_RESPONSE 가 정상: 요청이 프록시 터널 끝까지 도달했다는 뜻
    with pytest.raises(CaptionError) as ei:
        await p.generate(make_input(), {"OPENAI_COMPAT_API_KEY": "k"})
    assert fake.connect_seen[0]["target"] == "gateway.test.invalid:80"
    assert fake.backend_seen[0] == {"url": "/api/v2/chat/completions", "host": "gateway.test.invalid", "authorization": "Bearer k"}
    assert ei.value.code == "INVALID_RESPONSE"


async def test_network_error_classification_and_no_credentials(fake: Fake) -> None:
    cert = to_network_error(FetchError("x", code="SELF_SIGNED_CERT_IN_CHAIN", via="http://proxy.example:8080"))
    assert (cert.code, cert.detail) == ("NETWORK", "SELF_SIGNED_CERT_IN_CHAIN via http://proxy.example:8080")
    assert "AI_CA_BUNDLE" in str(cert)
    assert "ENOTFOUND" in str(to_network_error(FetchError("x", code="ENOTFOUND")))
    assert "네트워크 오류" in str(to_network_error(Exception("x")))
    # via 는 user:pass 를 제거한 host 만 담는다
    n = fake.net({"AI_PROXY_URL": "http://user:secret@127.0.0.1:1"})
    with pytest.raises(FetchError) as ei:
        await get(n, "http://gateway.test.invalid/x")
    err = ei.value
    assert err.via == "http://127.0.0.1:1"
    assert err.code == "ECONNREFUSED"
    assert "secret" not in json.dumps({"via": err.via, "message": str(to_network_error(err))})


def test_error_code_from_native_exceptions() -> None:
    def chained(cause: BaseException) -> Exception:
        e = httpx.ConnectError("boom")
        e.__cause__ = cause
        return e

    assert error_code(chained(ConnectionRefusedError())) == "ECONNREFUSED"
    assert error_code(chained(socket.gaierror(11001, "no host"))) == "ENOTFOUND"
    assert error_code(chained(ConnectionResetError())) == "ECONNRESET"
    assert error_code(httpx.ConnectTimeout("t")) == "ETIMEDOUT"
    cert = ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate in certificate chain")
    cert.verify_code = 19
    assert error_code(chained(cert)) == "SELF_SIGNED_CERT_IN_CHAIN"
    assert error_code(ValueError("x")) is None


def test_registry_exposes_network_mode() -> None:
    assert build_registry(env={}).network_mode == "direct"
    assert build_registry(env={"AI_PAC_URL": "http://x/proxy.pac"}).network_mode == "pac"
