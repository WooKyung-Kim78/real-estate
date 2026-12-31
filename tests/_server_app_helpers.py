"""server/app 통합 테스트 공용 도우미 (테스트 파일이 아님).

TypeScript 판은 실제 http 서버를 띄웠지만, 여기서는 FastAPI TestClient(ASGI 직접 호출)를 쓴다. 로그인이 없으므로 클라이언트는 쿠키·세션 없이
브라우저의 같은 출처 fetch 처럼(X-Requested-With 만 붙여서) API 를 부른다.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

import httpx
from fastapi.testclient import TestClient

from realestate.lib.app_types import LOCAL_USER_ID
from realestate.server.ai.network import FetchInit
from realestate.server.ai.registry import build_registry
from realestate.server.app import create_app
from realestate.server.context import AppConfig, AppContext
from realestate.server.render_jobs import RenderArgs, RenderResult

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1"
UID = LOCAL_USER_ID
GOOD = {"caption": "싱크대 옆으로 이어지는 조리대", "description": "주방 싱크대 옆으로 조리대가 이어져 있습니다.", "needsReview": False, "reviewReason": None}


@dataclass
class Res:
    status: int
    headers: httpx.Headers
    body: Any
    text: str
    raw: bytes


class Client:
    """로그인 없이 같은 출처 fetch 처럼 API 를 부르는 클라이언트 (쿠키를 보내지도 받지도 않는다)"""

    def __init__(self, tc: TestClient) -> None:
        self.tc = tc

    def req(
        self,
        method: str,
        url: str,
        body: Any = None,
        *,
        headers: dict[str, str] | None = None,
        csrf: bool = True,
        raw_body: bytes | None = None,
    ) -> Res:
        h: dict[str, str] = {}
        if csrf:
            h["x-requested-with"] = "fetch"
        if body is not None:
            h["content-type"] = "application/json"
        h.update(headers or {})
        content = raw_body if raw_body is not None else (json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
        r = self.tc.request(method, url, content=content, headers=h, follow_redirects=False)
        raw = r.content
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed: Any = json.loads(text)
        except ValueError:
            parsed = None
        return Res(r.status_code, r.headers, parsed, text, raw)

    def get(self, url: str, **kw: Any) -> Res:
        return self.req("GET", url, **kw)

    def post(self, url: str, body: Any = None, **kw: Any) -> Res:
        return self.req("POST", url, {} if body is None else body, **kw)

    def put(self, url: str, body: Any = None, **kw: Any) -> Res:
        return self.req("PUT", url, {} if body is None else body, **kw)

    def patch(self, url: str, body: Any = None, **kw: Any) -> Res:
        return self.req("PATCH", url, {} if body is None else body, **kw)

    def delete(self, url: str, **kw: Any) -> Res:
        return self.req("DELETE", url, **kw)

    def upload(self, url: str, data: bytes) -> Res:
        return self.req("POST", url, raw_body=data)


@dataclass
class FakeNet:
    """AI 공급자 호출을 가로채는 모의 네트워크 계층 (공급자별 응답 모양을 흉내 낸다)"""

    mode: str = "direct"
    calls: list[dict[str, Any]] = field(default_factory=list)
    reply: Callable[[dict[str, Any]], str] | None = None

    async def choices(self, url: str) -> list[Any]:
        return []

    async def fetch(self, url: str, init: FetchInit) -> httpx.Response:
        h = init.headers
        body = json.loads(init.body or b"{}")
        self.calls.append({"url": url, "auth": h.get("authorization") or h.get("x-api-key") or h.get("x-goog-api-key"), "body": body})
        text = self.reply(body) if self.reply else json.dumps(GOOD, ensure_ascii=False)
        if "generativelanguage" in url:
            return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]})
        if "anthropic" in url:
            return httpx.Response(200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]})
        if url.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": text}}]})
        return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]})


@dataclass
class RenderLog:
    calls: list[dict[str, str]] = field(default_factory=list)

    async def __call__(self, a: RenderArgs) -> RenderResult:
        self.calls.append({"projectFile": a.projectFile, "mode": a.mode, "outFile": a.outFile, "mediaDir": a.mediaDir})
        a.onProgress(0.5)
        Path(a.outFile).write_bytes(b"FAKE-MP4-BYTES")
        return RenderResult(True)


class Harness:
    """임시 data 폴더 + 앱 + TestClient. with 문으로 쓰면 앱의 lifespan(백그라운드 작업 포함)이 시작·종료된다."""

    def __init__(self, prefix: str = "app-test-", **cfg: Any) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix=prefix))
        base: dict[str, Any] = {"secret": "k" * 40, "log": lambda _m: None}
        self.config = AppConfig(data_dir=self.dir, root=ROOT, env=cfg.pop("env", {}), **{**base, **cfg})
        self.app = create_app(self.config)
        self.ctx: AppContext = self.app.state.ctx
        self.tc = TestClient(self.app, base_url=BASE)

    def __enter__(self) -> Self:
        self.tc.__enter__()
        return self

    def __exit__(self, *exc: object) -> None:
        self.tc.__exit__(*exc)
        self.ctx.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def client(self, *, key: str | None = None, ai: bool = False) -> Client:
        """같은 출처 fetch 처럼 API 를 부르는 클라이언트. key 를 주면 OpenAI 키를 저장하고, ai 이면 AI 사진 설명을 켠다."""
        c = Client(self.tc)
        if key:
            assert c.put("/api/settings/ai/keys/openai", {"apiKey": key}).status == 200
        if ai:
            assert c.put("/api/settings/ai", {"enabled": True}).status == 200
        return c

    def run(self, coro_fn: Callable[[], Any]) -> Any:
        """앱의 이벤트 루프에서 코루틴을 실행한다 (예: harness.run(ctx.youtube.idle))"""
        return self.tc.portal.call(coro_fn)  # type: ignore[union-attr]

    def wait_job(self, c: Client, job_id: str, tries: int = 100) -> dict[str, Any]:
        import time

        job: dict[str, Any] = {}
        for _ in range(tries):
            job = c.get(f"/api/jobs/{job_id}").body
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.03)
        return job


def png() -> bytes:
    return (ROOT / "public" / "sample-media" / "room-1.png").read_bytes()


def unique_png(n: int) -> bytes:
    return png() + f"pad-{n}".encode()


def make_fake_net_registry(net: FakeNet) -> Callable[[Any], Any]:
    return lambda compat: build_registry(env={}, network=net, compat=compat)  # type: ignore[arg-type]
