"""server/app 통합 테스트 공용 도우미 (테스트 파일이 아님).

TypeScript 판은 실제 http 서버를 띄웠지만, 여기서는 FastAPI TestClient(ASGI 직접 호출)를 쓴다. 쿠키는 TS 판처럼 클라이언트마다 직접 관리한다.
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

from realestate.server.ai.network import FetchInit
from realestate.server.ai.registry import build_registry
from realestate.server.app import create_app
from realestate.server.context import AppConfig, AppContext
from realestate.server.password import ScryptParams
from realestate.server.render_jobs import RenderArgs, RenderResult

ROOT = Path(__file__).resolve().parent.parent
FAST = ScryptParams(N=1024, r=8, p=1, maxmem=64 * 1024 * 1024)
ADMIN_PW = "Admin-pass-1234"
ADMIN_NEW_PW = "Admin-new-pass-1"
USER_PW = "User-pass-12345"
TEMP_PW = "Temp-pass-12345"
BASE = "http://127.0.0.1"
GOOD = {"caption": "싱크대 옆으로 이어지는 조리대", "description": "주방 싱크대 옆으로 조리대가 이어져 있습니다.", "needsReview": False, "reviewReason": None}


@dataclass
class Res:
    status: int
    headers: httpx.Headers
    body: Any
    text: str
    raw: bytes


class Client:
    """로그인 쿠키를 직접 들고 다니는 클라이언트 (TestClient 하나를 여러 사용자가 공유한다)"""

    def __init__(self, tc: TestClient) -> None:
        self.tc = tc
        self.cookie = ""

    def req(
        self,
        method: str,
        url: str,
        body: Any = None,
        *,
        headers: dict[str, str] | None = None,
        csrf: bool = True,
        raw_body: bytes | None = None,
        cookie: bool = True,
    ) -> Res:
        h: dict[str, str] = {}
        if csrf:
            h["x-requested-with"] = "fetch"
        if body is not None:
            h["content-type"] = "application/json"
        if self.cookie and cookie:
            h["cookie"] = self.cookie
        h.update(headers or {})
        content = raw_body if raw_body is not None else (json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
        r = self.tc.request(method, url, content=content, headers=h, follow_redirects=False)
        self.tc.cookies.clear()
        raw = r.content
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed: Any = json.loads(text)
        except ValueError:
            parsed = None
        sc = r.headers.get_list("set-cookie")
        if sc:
            self.cookie = "" if sc[0].startswith("sid=;") else sc[0].split(";")[0]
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
        env = {"ADMIN_USERNAME": "admin", "ADMIN_INITIAL_PASSWORD": ADMIN_PW, **cfg.pop("env", {})}
        base: dict[str, Any] = {"hash_params": FAST, "secret": "k" * 40, "log": lambda _m: None}
        self.config = AppConfig(data_dir=self.dir, root=ROOT, env=env, **{**base, **cfg})
        self.app = create_app(self.config)
        self.ctx: AppContext = self.app.state.ctx
        self.tc = TestClient(self.app, base_url=BASE)
        self._n = 0
        self._admin: Client | None = None
    def __enter__(self) -> Self:
        self.tc.__enter__()
        return self

    def __exit__(self, *exc: object) -> None:
        self.tc.__exit__(*exc)
        self.ctx.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def client(self) -> Client:
        return Client(self.tc)

    def login(self, username: str, password: str) -> tuple[Client, Res]:
        c = self.client()
        return c, c.post("/api/auth/login", {"username": username, "password": password})

    def admin(self) -> Client:
        """관리자로 로그인한 클라이언트. 첫 호출이면 임시 비밀번호를 바꾼다 (이미 바꿨으면 새 비밀번호로 로그인). 같은 클라이언트를 재사용한다."""
        if self._admin is not None:
            return self._admin
        c, r = self.login("admin", ADMIN_NEW_PW)  # 틀린 로그인은 잠금 횟수에 쌓이므로 먼저 바꾼 비밀번호로 시도한다
        if r.status != 200:
            c, r = self.login("admin", ADMIN_PW)
            assert r.status == 200 and r.body["user"]["mustChangePassword"] is True, r.text
            assert c.post("/api/auth/change-password", {"currentPassword": ADMIN_PW, "newPassword": ADMIN_NEW_PW}).status == 200
        self._admin = c
        return c

    def make_user(self, username: str | None = None, role: str = "user", ai: bool = False, key: str | None = None) -> tuple[Client, str]:
        """관리자가 사용자를 만들고, 임시 비밀번호를 바꾼 뒤 로그인한 클라이언트와 사용자 ID 를 돌려준다"""
        admin = self.admin()
        self._n += 1
        name = username or f"u{self._n}x{id(self) % 1000}"
        created = admin.post("/api/admin/users", {"username": name, "displayName": name, "password": TEMP_PW, "role": role})
        assert created.status == 201, created.text
        c, r = self.login(name, TEMP_PW)
        assert r.body["user"]["mustChangePassword"] is True
        assert c.post("/api/auth/change-password", {"currentPassword": TEMP_PW, "newPassword": USER_PW}).status == 200
        if key:
            assert c.put("/api/settings/ai/keys/openai", {"apiKey": key}).status == 200
        if ai:
            assert c.put("/api/settings/ai", {"enabled": True}).status == 200
        return c, created.body["user"]["id"]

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


def make_fake_net_registry(net: FakeNet) -> Callable[[bool, Any], Any]:
    return lambda is_admin, compat: build_registry(env={}, network=net, compat=compat)  # type: ignore[arg-type]
