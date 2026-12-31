"""서버 인프라(db·vault·http 가드) 테스트. 로그인이 없으므로 접근 통제는 Host 허용 목록과 Origin·Sec-Fetch-Site 검사다."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from realestate.lib.app_types import LOCAL_USER, LOCAL_USER_ID
from realestate.server.db import now_iso, open_db
from realestate.server.http import (
    HttpConfig,
    csrf_ok,
    fetch_site_ok,
    host_allowed,
    install_http,
    json_body,
    origin_ok,
    read_json,
    security_headers,
)
from realestate.server.vault import KeyVault, SecretConfigError, decrypt_secret, encrypt_secret, load_app_secret, validate_api_key_input

SECRET = "s" * 40
CFG = HttpConfig()


# ---------- CSRF / Host ----------
class TestCsrf:
    @staticmethod
    def req(host: str, origin: str | None = None, **extra: str) -> dict[str, str]:
        h = {"x-requested-with": "fetch", "host": host, **extra}
        if origin is not None:
            h["origin"] = origin
        return h

    def test_origin_must_be_the_same_origin_as_host(self) -> None:
        assert csrf_ok(self.req("127.0.0.1:8787", "http://127.0.0.1:8787"))
        assert csrf_ok(self.req("localhost:8787", "http://localhost:8787"))
        assert csrf_ok(self.req("[::1]:8787", "http://[::1]:8787"))
        assert csrf_ok(self.req("127.0.0.1:8787"))  # Origin 이 없는 요청(주소창·curl)은 통과
        for bad in [
            "https://evil.example",
            "http://evil.example",
            "http://127.0.0.1:5273",  # 같은 PC 의 다른 포트(다른 앱)도 다른 출처다
            "http://localhost:8787",  # 이름이 다르면 다른 출처다
            "https://127.0.0.1:8787",
            "null",
            "",
            "chrome-extension://abc",
        ]:
            assert not csrf_ok(self.req("127.0.0.1:8787", bad)), bad

    def test_api_requests_need_the_custom_header(self) -> None:
        assert not csrf_ok({"host": "127.0.0.1:1"})
        assert csrf_ok({"host": "127.0.0.1:1", "x-requested-with": "x"})
        assert csrf_ok({"host": "127.0.0.1:1"}, api=False)  # /api/ 밖(NiceGUI)은 헤더 없이 Origin·Sec-Fetch-Site 만 본다
        assert not csrf_ok({"host": "127.0.0.1:1", "origin": "https://evil.example"}, api=False)

    def test_sec_fetch_site(self) -> None:
        assert fetch_site_ok({})  # 이 헤더를 보내지 않는 비브라우저 클라이언트
        assert fetch_site_ok({"sec-fetch-site": "same-origin"})
        assert fetch_site_ok({"sec-fetch-site": "none"})
        for site in ("cross-site", "same-site", "bogus"):
            assert not fetch_site_ok({"sec-fetch-site": site}), site
        nav = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}
        assert fetch_site_ok(nav, allow_navigation=True)
        assert not fetch_site_ok(nav)
        assert not fetch_site_ok({**nav, "sec-fetch-mode": "no-cors"}, allow_navigation=True)
        assert not fetch_site_ok({**nav, "sec-fetch-dest": "iframe"}, allow_navigation=True)
        assert not csrf_ok(self.req("127.0.0.1:8787", None, **{"sec-fetch-site": "cross-site"}))
        assert not csrf_ok(self.req("127.0.0.1:8787", "http://127.0.0.1:8787", **{"sec-fetch-site": "same-site"}))
        assert csrf_ok(self.req("127.0.0.1:8787", "http://127.0.0.1:8787", **{"sec-fetch-site": "same-origin"}))
        assert origin_ok({"host": "127.0.0.1:8787"})

    def test_host_allowed_is_loopback_only_by_default(self) -> None:
        for ok in ("127.0.0.1", "127.0.0.1:8787", "localhost:8787", "LOCALHOST", "[::1]:8787"):
            assert host_allowed({"host": ok}, CFG), ok
        for bad in (
            "evil.example",
            "evil.example:8787",
            "127.0.0.1.evil.example",
            "localhost.evil.example:8787",
            "127.0.0.1@evil.example",
            "evil.example/127.0.0.1",
            "127.0.0.1, evil.example",
            "192.168.0.5:8787",
            "0.0.0.0:8787",
            "",
        ):
            assert not host_allowed({"host": bad}, CFG), bad
        assert not host_allowed({}, CFG)

    def test_extra_hosts_only_with_explicit_override(self) -> None:
        assert HttpConfig.from_env({}).extra_hosts == frozenset()
        assert HttpConfig.from_env({"HOST": "192.168.0.5"}).extra_hosts == frozenset()  # 비루프백 바인딩만으로는 Host 를 넓히지 않는다
        c = HttpConfig.from_env({"HOST": "192.168.0.5", "ALLOW_NON_LOOPBACK_HOST": "1", "ALLOWED_HOSTS": " My-PC , pc.local "})
        assert c.extra_hosts == {"192.168.0.5", "my-pc", "pc.local"}
        assert host_allowed({"host": "My-PC:8787"}, c) and host_allowed({"host": "192.168.0.5:8787"}, c)
        assert not host_allowed({"host": "evil.example"}, c)
        assert HttpConfig.from_env({"HOST": "0.0.0.0", "ALLOW_NON_LOOPBACK_HOST": "1"}).extra_hosts == frozenset()

    def test_security_headers(self) -> None:
        h = security_headers()
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
        assert h["cross-origin-resource-policy"] == "same-origin" and "default-src 'self'" in h["content-security-policy"]
        assert "content-security-policy" not in security_headers(include_csp=False)
        assert "strict-transport-security" not in h  # 로컬 http 앱이라 HSTS 는 쓰지 않는다


# ---------- 고정 로컬 사용자 ----------
def test_local_user_is_one_fixed_identity() -> None:
    assert LOCAL_USER.id == LOCAL_USER_ID == "local"
    assert LOCAL_USER.displayName == "관리자"
    assert set(LOCAL_USER.model_dump()) == {"id", "displayName"}


# ---------- API 키 보관소 ----------
class TestVault:
    def test_ciphertext_has_no_plaintext_and_roundtrips(self) -> None:
        key = "sk-test-AAAAAAAAAAAAAAAAAAAA"
        e1 = encrypt_secret(key, SECRET, "local:openai")
        e2 = encrypt_secret(key, SECRET, "local:openai")
        assert e1 != e2
        assert key not in e1
        assert decrypt_secret(e1, SECRET, "local:openai") == key

    def test_wrong_aad_secret_or_tampering_fails(self) -> None:
        import base64

        e = encrypt_secret("sk-test-AAAAAAAAAAAAAAAAAAAA", SECRET, "local:openai")
        assert decrypt_secret(e, SECRET, "other:openai") is None
        assert decrypt_secret(e, SECRET, "local:gemini") is None
        assert decrypt_secret(e, "x" * 40, "local:openai") is None
        parts = e.split(".")
        parts[3] = base64.b64encode(b"tampered").decode()
        assert decrypt_secret(".".join(parts), SECRET, "local:openai") is None
        assert decrypt_secret("garbage", SECRET, "local:openai") is None

    def test_db_storage_and_deletion(self) -> None:
        db = open_db(":memory:")
        vault = KeyVault(db, SECRET)
        uid = LOCAL_USER_ID
        vault.set(uid, "openai", "sk-user1-SECRET-1234567890")
        assert vault.get(uid, "openai") == "sk-user1-SECRET-1234567890"
        assert "SECRET-1234567890" not in json.dumps([dict(r) for r in db.execute("SELECT * FROM ai_keys")])
        vault.set(uid, "openai", "sk-user1-ROTATED-1234567890")
        assert vault.get(uid, "openai") == "sk-user1-ROTATED-1234567890"
        assert vault.providers(uid) == ["openai"]
        vault.delete(uid, "openai")
        assert not vault.has(uid, "openai")
        # 시크릿이 바뀌면 보관된 키는 못 읽고 '없음'으로 취급된다 (잘못된 값을 돌려주지 않는다)
        vault.set(uid, "gemini", "AIza-test-key-1234567890")
        assert KeyVault(db, "y" * 40).get(uid, "gemini") is None

    def test_input_validation(self) -> None:
        ok = validate_api_key_input("  sk-valid-KEY-1234567890  ")
        assert (ok.ok, ok.key) == (True, "sk-valid-KEY-1234567890")
        for bad in [
            "short",
            "sk-has space-1234567890",
            '"sk-quoted-1234567890"',
            "sk-line\nbreak-1234567890",
            "x" * 401,
            "한글키-1234567890-abcdef",
            12345,
            None,
        ]:
            assert not validate_api_key_input(bad).ok, str(bad)
        assert validate_api_key_input("short").message == "API 키가 너무 짧습니다"
        assert validate_api_key_input(None).message == "API 키가 올바르지 않습니다"

    def test_app_secret_loading(self, tmp_path: Path) -> None:
        with pytest.raises(SecretConfigError, match="32"):
            load_app_secret(tmp_path, {"APP_SECRET": "short"})
        assert load_app_secret(tmp_path, {"APP_SECRET": SECRET}) == SECRET
        assert not (tmp_path / ".dev-app-secret").exists()
        generated = load_app_secret(tmp_path, {})  # 환경 변수가 없으면 데이터 폴더에 한 번 만들어 계속 쓴다
        assert len(generated) >= 32
        assert load_app_secret(tmp_path, {}) == generated
        assert (tmp_path / ".dev-app-secret").read_text(encoding="utf-8") == generated
        assert load_app_secret(tmp_path, {"NODE_ENV": "production"}) == generated  # 운영 모드 개념이 없다


# ---------- DB ----------
class TestDb:
    def test_migrations_and_iso_format(self, tmp_path: Path) -> None:
        f = tmp_path / "sub" / "app.db"
        db = open_db(f)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"ai_settings", "ai_keys", "projects", "youtube_accounts", "renders", "youtube_uploads"} <= names
        assert not names & {"users", "sessions"}
        db.close()
        open_db(f).close()  # 다시 열어도 마이그레이션을 반복하지 않는다
        assert now_iso(datetime(2026, 12, 30, 1, 2, 3, 456789, tzinfo=UTC)) == "2026-12-30T01:02:03.456Z"

    def test_rows_are_keyed_by_plain_owner_ids_without_foreign_keys(self) -> None:
        db = open_db(":memory:")
        db.execute("INSERT INTO ai_settings (user_id, data) VALUES ('local', '{}')")
        db.execute("INSERT INTO ai_settings (user_id, data) VALUES ('anyone', '{}')")  # 사용자 표가 없으므로 참조 제약이 없다
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO ai_settings (user_id, data) VALUES ('local', '{}')")


# ---------- FastAPI 연결 ----------
def make_app(cfg: HttpConfig | None = None) -> FastAPI:
    app = FastAPI()
    install_http(app, cfg or HttpConfig())

    @app.get("/api/boom")
    def boom() -> None:
        raise RuntimeError("secret detail")

    @app.post("/api/echo")
    async def echo(request: Request) -> dict[str, Any]:
        return await read_json(request, 50)

    @app.post("/api/echo2")
    async def echo2(body: dict[str, Any] = Depends(json_body(50))) -> dict[str, Any]:  # noqa: B008
        return body

    @app.get("/page")
    def page() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/page")
    def page_post() -> dict[str, bool]:
        return {"ok": True}

    return app


class TestFastApiLayer:
    H: ClassVar[dict[str, str]] = {"x-requested-with": "fetch"}

    def test_error_shape_headers_and_csrf(self) -> None:
        c = TestClient(make_app(), base_url="http://127.0.0.1:8787", raise_server_exceptions=False)
        r = c.get("/api/nothing")
        assert r.status_code == 404 and r.json() == {"error": {"code": "NOT_FOUND", "message": "찾을 수 없습니다"}}
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
        r = c.post("/api/echo", json={})
        assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF"
        assert c.post("/api/echo", json={"a": 1}, headers=self.H).json() == {"a": 1}
        assert c.post("/api/echo", json={"a": 1}, headers={**self.H, "origin": "http://127.0.0.1:8787"}).json() == {"a": 1}
        assert c.post("/api/echo", json={}, headers={**self.H, "origin": "https://evil.example"}).status_code == 403
        assert c.post("/page", headers=self.H).status_code == 200  # 비 API 경로는 X-Requested-With 가 필요 없다
        assert c.post("/page", headers={"origin": "https://evil.example"}).status_code == 403  # 그래도 Origin 은 본다
        assert c.post("/page", headers={"sec-fetch-site": "cross-site"}).status_code == 403
        r = c.get("/api/boom")
        assert r.status_code == 500 and r.json() == {"error": {"code": "INTERNAL", "message": "서버 오류가 발생했습니다"}}
        assert "secret detail" not in r.text and r.headers["x-frame-options"] == "DENY"

    def test_bad_host_and_body_limits(self) -> None:
        app = make_app()
        r = TestClient(app, base_url="http://evil.example").get("/api/health")
        assert r.status_code == 403 and r.json()["error"]["code"] == "BAD_HOST"
        c = TestClient(app, base_url="http://localhost:8787")
        big = {"x": "y" * 100}
        for path in ("/api/echo", "/api/echo2"):
            r = c.post(path, json=big, headers=self.H)
            assert r.status_code == 413 and r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
            assert c.post(path, content=b"[1]", headers=self.H).json()["error"]["code"] == "BAD_JSON"
            assert c.post(path, content=b"{bad", headers=self.H).json()["error"]["code"] == "BAD_JSON"
            assert c.post(path, content=b"", headers=self.H).json() == {}

    def test_chunked_body_over_limit(self) -> None:
        c = TestClient(make_app(), base_url="http://localhost:8787")

        def gen() -> Any:
            for _ in range(10):
                yield b" " * 20

        r = c.post("/api/echo", content=gen(), headers=self.H)
        assert r.status_code == 413

    def test_csp_only_on_api_responses(self) -> None:
        c = TestClient(make_app(), base_url="http://127.0.0.1:8787")
        api = c.get("/api/nothing")
        assert "default-src 'self'" in api.headers["content-security-policy"]
        assert "strict-transport-security" not in api.headers
        page = c.get("/page")  # NiceGUI 화면이 깨지지 않도록 엄격한 CSP 는 /api/ 응답에만 붙인다
        assert "content-security-policy" not in page.headers
        assert page.headers["cross-origin-resource-policy"] == "same-origin"
