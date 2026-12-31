"""서버 인프라(db·password·vault·auth·http) 테스트. TypeScript 판 server/security.test.ts 의 해당 항목을 옮긴 것이다."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from realestate.server.auth import AuthError, AuthOptions, AuthService
from realestate.server.db import Db, now_iso, open_db, parse_iso
from realestate.server.http import (
    HttpConfig,
    csrf_ok,
    host_allowed,
    install_http,
    json_body,
    parse_cookies,
    read_json,
    require_admin,
    require_user,
    security_headers,
    session_cookie,
)
from realestate.server.password import ScryptParams, hash_password, verify_password
from realestate.server.vault import KeyVault, SecretConfigError, decrypt_secret, encrypt_secret, load_app_secret, validate_api_key_input

FAST = ScryptParams(N=1024, r=8, p=1, maxmem=64 * 1024 * 1024)
PW = "Correct-horse-9"
SECRET = "s" * 40


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 12, 30, tzinfo=UTC)

    def now(self) -> datetime:
        return self.t

    def advance(self, ms: int) -> None:
        self.t += timedelta(milliseconds=ms)


def mk_auth(**over: Any) -> tuple[Db, AuthService, Clock]:
    db = open_db(":memory:")
    clock = Clock()
    return db, AuthService(db, AuthOptions(hash_params=FAST, now=clock.now, **over)), clock


def code_of(fn: Callable[[], object]) -> str | None:
    try:
        fn()
    except AuthError as e:
        return e.code
    return None


# ---------- CSRF / Host ----------
class TestCsrf:
    @staticmethod
    def req(host: str, origin: str) -> dict[str, str]:
        return {"x-requested-with": "fetch", "host": host, "origin": origin}

    dev = HttpConfig(production=False)

    def test_dev_loopback_origin_allowed_external_rejected(self) -> None:
        assert csrf_ok(self.req("127.0.0.1:8787", "http://127.0.0.1:5273"), self.dev)
        assert not csrf_ok(self.req("127.0.0.1:8787", "https://evil.example"), self.dev)

    def test_production_only_same_host_or_app_origin(self) -> None:
        prod = HttpConfig(production=True, app_origin="https://shorts.example.com")
        assert csrf_ok(self.req("shorts.example.com", "https://shorts.example.com"), prod)
        assert not csrf_ok(self.req("shorts.example.com", "http://127.0.0.1:5273"), prod)

    def test_requires_custom_header_and_valid_origin(self) -> None:
        assert not csrf_ok({"host": "127.0.0.1:1"}, self.dev)
        assert csrf_ok({"host": "127.0.0.1:1", "x-requested-with": "x"}, self.dev)
        assert not csrf_ok({"host": "127.0.0.1:1", "x-requested-with": "x", "origin": "null"}, self.dev)
        assert csrf_ok(self.req("[::1]:8787", "http://[::1]:5273"), self.dev)

    def test_host_allowed(self) -> None:
        assert host_allowed({"host": "localhost:8787"}, self.dev)
        assert host_allowed({"host": "[::1]:8787"}, self.dev)
        assert not host_allowed({"host": "evil.example"}, self.dev)
        assert not host_allowed({}, self.dev)
        prod = HttpConfig(production=True, app_origin="https://shorts.example.com")
        assert host_allowed({"host": "Shorts.Example.com"}, prod)
        assert not host_allowed({"host": "127.0.0.1:8787"}, prod)

    def test_config_from_env(self) -> None:
        with pytest.raises(ValueError, match="APP_ORIGIN"):
            HttpConfig.from_env({"NODE_ENV": "production"})
        c = HttpConfig.from_env({"NODE_ENV": "production", "APP_ORIGIN": " https://a.example ", "TRUST_PROXY": "1"})
        assert (c.app_origin, c.trust_proxy, c.cookie_secure) == ("https://a.example", True, True)
        assert (
            HttpConfig.from_env({"NODE_ENV": "production", "APP_ORIGIN": "https://a.example", "COOKIE_SECURE": "0"}).cookie_secure is False
        )
        assert HttpConfig.from_env({}).cookie_secure is False


# ---------- 비밀번호 해시 ----------
class TestPassword:
    def test_salted_hash_and_verification(self) -> None:
        a = hash_password(PW, FAST)
        b = hash_password(PW, FAST)
        assert a != b
        assert a.startswith("scrypt$1024$8$1$")
        assert PW not in a
        assert verify_password(PW, a)
        assert not verify_password(PW + "x", a)
        assert not verify_password("", a)
        assert not verify_password(PW, "plaintext")
        assert not verify_password(PW, "scrypt$x$y$z$AA==$AA==")

    def test_typescript_hashes_verify(self) -> None:
        # Node 판이 만든 해시 (모두 'scrypt$N$r$p$salt$hash'); 비밀번호는 NFKC 정규화 후 해시된다
        ts_fast = "scrypt$1024$8$1$Xo3ocmUzs53KmlwNvwT5Lw==$j70wXaD23zBXBL4ASub52BziREXj5ZEY6AEJjtvS6E1ZKIZ4rt4lXEbN26w51aM2io63L2hsjkyHjxSebhC6JA=="
        ts_default = "scrypt$32768$8$1$mtJVKBffsHwy+KYF1wZ+SA==$KqI/sV1FiTAU46k7EsQVxUwiB5aF/xMPNpAeZhWe0TCJoHNSIqB5SDNadsHfKSpDrGlQWrsg3d1wxeQCRKsYIQ=="
        assert verify_password("Correct-horse-9 한글", ts_fast)
        assert not verify_password("Correct-horse-9", ts_fast)
        assert verify_password("Pässwörd-NFKC-①2", ts_default)
        assert verify_password("Pässwörd-NFKC-12", ts_default)


# ---------- API 키 보관소 ----------
class TestVault:
    def test_ciphertext_has_no_plaintext_and_roundtrips(self) -> None:
        key = "sk-test-AAAAAAAAAAAAAAAAAAAA"
        e1 = encrypt_secret(key, SECRET, "u1:openai")
        e2 = encrypt_secret(key, SECRET, "u1:openai")
        assert e1 != e2
        assert key not in e1
        assert decrypt_secret(e1, SECRET, "u1:openai") == key

    def test_wrong_aad_secret_or_tampering_fails(self) -> None:
        import base64

        e = encrypt_secret("sk-test-AAAAAAAAAAAAAAAAAAAA", SECRET, "u1:openai")
        assert decrypt_secret(e, SECRET, "u2:openai") is None
        assert decrypt_secret(e, SECRET, "u1:gemini") is None
        assert decrypt_secret(e, "x" * 40, "u1:openai") is None
        parts = e.split(".")
        parts[3] = base64.b64encode(b"tampered").decode()
        assert decrypt_secret(".".join(parts), SECRET, "u1:openai") is None
        assert decrypt_secret("garbage", SECRET, "u1:openai") is None

    def test_typescript_ciphertext_decrypts(self) -> None:
        ts_enc = "v1.cgx49/lw7P8yDwhY.+cIO/2aas1GYV80ZjGV+ZQ==.KAa462s81erM9JjRA/NS8uB6rmpJtE3Ht/1fmQ=="
        assert decrypt_secret(ts_enc, SECRET, "u1:openai") == "sk-test-AAAAAAAAAAAAAAAAAAAA"
        assert decrypt_secret(ts_enc, SECRET, "u2:openai") is None

    def test_db_storage_is_per_user_and_deletable(self) -> None:
        db, auth, _ = mk_auth()
        u1 = auth.create_user("user1", "A", PW, "user")
        u2 = auth.create_user("user2", "B", PW, "user")
        vault = KeyVault(db, SECRET)
        vault.set(u1.id, "openai", "sk-user1-SECRET-1234567890")
        assert vault.get(u1.id, "openai") == "sk-user1-SECRET-1234567890"
        assert vault.get(u2.id, "openai") is None
        assert "SECRET-1234567890" not in json.dumps([dict(r) for r in db.execute("SELECT * FROM ai_keys")])
        vault.set(u1.id, "openai", "sk-user1-ROTATED-1234567890")
        assert vault.get(u1.id, "openai") == "sk-user1-ROTATED-1234567890"
        assert vault.providers(u1.id) == ["openai"]
        vault.delete(u1.id, "openai")
        assert not vault.has(u1.id, "openai")
        # 시크릿이 바뀌면 보관된 키는 못 읽고 '없음'으로 취급된다 (잘못된 값을 돌려주지 않는다)
        vault.set(u2.id, "gemini", "AIza-test-key-1234567890")
        assert KeyVault(db, "y" * 40).get(u2.id, "gemini") is None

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
        with pytest.raises(SecretConfigError, match="APP_SECRET"):
            load_app_secret(tmp_path, {"NODE_ENV": "production"})
        with pytest.raises(SecretConfigError, match="32"):
            load_app_secret(tmp_path, {"APP_SECRET": "short"})
        assert load_app_secret(tmp_path, {"APP_SECRET": SECRET}) == SECRET
        dev1 = load_app_secret(tmp_path, {})
        assert len(dev1) >= 32
        assert load_app_secret(tmp_path, {}) == dev1
        assert (tmp_path / ".dev-app-secret").read_text(encoding="utf-8") == dev1


# ---------- 인증 서비스 ----------
class TestAuth:
    def test_create_user_validation(self) -> None:
        _, auth, _ = mk_auth()
        assert code_of(lambda: auth.create_user("AB", "", PW, "user")) == "INVALID_USERNAME"
        assert code_of(lambda: auth.create_user("bad name", "", PW, "user")) == "INVALID_USERNAME"
        assert code_of(lambda: auth.create_user("okname", "", "short1", "user")) == "WEAK_PASSWORD"
        assert code_of(lambda: auth.create_user("okname", "", "onlyletterspassword", "user")) == "WEAK_PASSWORD"
        u = auth.create_user("OkName", "", PW, "user")
        assert (u.username, u.displayName, u.role, u.mustChangePassword) == ("okname", "okname", "user", False)
        assert code_of(lambda: auth.create_user("okname", "", PW, "user")) == "USERNAME_TAKEN"

    def test_login_messages_and_disabled_account(self) -> None:
        _, auth, _ = mk_auth()
        admin = auth.create_user("admin", "관리자", PW, "admin")
        u = auth.create_user("kim", "김", PW, "user")
        assert auth.authenticate(" ADMIN ", PW, "1.1.1.1").id == admin.id
        with pytest.raises(AuthError) as w:
            auth.authenticate("kim", "Wrong-pass-1", "1.1.1.1")
        with pytest.raises(AuthError) as n:
            auth.authenticate("nobody", "Wrong-pass-1", "1.1.1.1")
        assert (w.value.code, w.value.message, w.value.status) == (n.value.code, n.value.message, n.value.status)
        assert (w.value.code, w.value.message, w.value.status) == ("INVALID_CREDENTIALS", "아이디 또는 비밀번호가 올바르지 않습니다", 401)
        auth.update_user(admin.id, u.id, disabled=True)
        assert code_of(lambda: auth.authenticate("kim", "Wrong-pass-1", "2.2.2.2")) == "INVALID_CREDENTIALS"
        assert code_of(lambda: auth.authenticate("kim", PW, "2.2.2.2")) == "ACCOUNT_DISABLED"

    def test_lockout_unlock_and_reset(self) -> None:
        _, auth, clock = mk_auth(max_failures=3, lock_ms=60_000)
        auth.create_user("kim", "김", PW, "user")
        for _ in range(3):
            assert code_of(lambda: auth.authenticate("kim", "Wrong-pass-1", "9.9.9.9")) == "INVALID_CREDENTIALS"
        with pytest.raises(AuthError) as locked:
            auth.authenticate("kim", PW, "9.9.9.9")
        assert (locked.value.code, locked.value.status) == ("RATE_LIMITED", 429)
        assert locked.value.retry_after_sec and locked.value.retry_after_sec > 0
        # 다른 IP 에서는 영향이 없다
        assert auth.authenticate("kim", PW, "8.8.8.8").username == "kim"
        clock.advance(61_000)
        assert auth.authenticate("kim", PW, "9.9.9.9").username == "kim"
        assert code_of(lambda: auth.authenticate("kim", "Wrong-pass-1", "9.9.9.9")) == "INVALID_CREDENTIALS"
        assert auth.authenticate("kim", PW, "9.9.9.9").username == "kim"

    def test_sessions(self) -> None:
        db, auth, clock = mk_auth(session_idle_ms=60_000, session_max_ms=600_000)
        admin = auth.create_user("admin", "A", PW, "admin")
        u = auth.create_user("kim", "김", PW, "user")
        s = auth.create_session(u.id)
        assert s.token not in json.dumps([dict(r) for r in db.execute("SELECT * FROM sessions")])
        got = auth.get_session(s.token)
        assert got is not None and got.id == u.id
        assert auth.get_session(None) is None
        assert auth.get_session("x" * 43) is None
        auth.destroy_session(s.token)
        assert auth.get_session(s.token) is None

        s2 = auth.create_session(u.id)
        clock.advance(61_000)
        assert auth.get_session(s2.token) is None  # 유휴 만료

        s3 = auth.create_session(u.id)
        auth.update_user(admin.id, u.id, disabled=True)
        assert auth.get_session(s3.token) is None
        auth.update_user(admin.id, u.id, disabled=False)
        s4 = auth.create_session(u.id)
        auth.update_user(admin.id, u.id, password="Temp-pass-12345")
        assert auth.get_session(s4.token) is None  # 임시 비밀번호 재설정 시 기존 세션 종료
        reloaded = auth.get_user(u.id)
        assert reloaded is not None and reloaded.mustChangePassword is True

    def test_session_absolute_expiry_and_purge(self) -> None:
        _, auth, clock = mk_auth(session_idle_ms=100_000_000, session_max_ms=500_000)
        u = auth.create_user("kim", "김", PW, "user")
        s = auth.create_session(u.id)
        clock.advance(300_000)
        assert auth.get_session(s.token) is not None
        clock.advance(250_000)  # 유휴 만료 전이지만 생성 후 절대 만료(500s)를 넘었다
        assert auth.get_session(s.token) is None
        _, auth, clock = mk_auth(session_idle_ms=400_000)
        u = auth.create_user("kim", "김", PW, "user")
        auth.create_session(u.id)
        clock.advance(500_000)
        assert auth.purge_expired_sessions() == 1

    def test_change_password(self) -> None:
        _, auth, _ = mk_auth()
        u = auth.create_user("kim", "김", PW, "user", must_change_password=True)
        keep = auth.create_session(u.id)
        other = auth.create_session(u.id)
        assert code_of(lambda: auth.change_password(u.id, "Wrong-pass-1", "New-passw0rd-1", keep.token)) == "INVALID_CREDENTIALS"
        assert code_of(lambda: auth.change_password(u.id, PW, "weak", keep.token)) == "WEAK_PASSWORD"
        assert code_of(lambda: auth.change_password(u.id, PW, PW, keep.token)) == "SAME_PASSWORD"
        updated = auth.change_password(u.id, PW, "New-passw0rd-1", keep.token)
        assert updated.mustChangePassword is False
        assert auth.get_session(keep.token) is not None
        assert auth.get_session(other.token) is None
        assert auth.authenticate("kim", "New-passw0rd-1", "1.1.1.1").id == u.id
        assert code_of(lambda: auth.authenticate("kim", PW, "1.1.1.1")) == "INVALID_CREDENTIALS"

    def test_admin_protection(self) -> None:
        _, auth, _ = mk_auth()
        a1 = auth.create_user("admin1", "A1", PW, "admin")
        a2 = auth.create_user("admin2", "A2", PW, "admin")
        u = auth.create_user("kim", "김", PW, "user")
        assert code_of(lambda: auth.update_user(a1.id, a1.id, role="user")) == "SELF_ACTION"
        assert code_of(lambda: auth.update_user(a1.id, a1.id, disabled=True)) == "SELF_ACTION"
        assert code_of(lambda: auth.delete_user(a1.id, a1.id)) == "SELF_ACTION"
        auth.update_user(a1.id, a2.id, role="user")  # a1 이 남아 있으므로 가능
        assert code_of(lambda: auth.update_user(u.id, a1.id, role="user")) == "LAST_ADMIN"
        assert code_of(lambda: auth.update_user(u.id, a1.id, disabled=True)) == "LAST_ADMIN"
        assert code_of(lambda: auth.delete_user(u.id, a1.id)) == "LAST_ADMIN"
        assert code_of(lambda: auth.delete_user(a1.id, u.id)) is None
        assert [x.username for x in auth.list_users()] == ["admin1", "admin2"]

    def test_bootstrap_admin(self) -> None:
        _, auth, _ = mk_auth()
        assert auth.ensure_bootstrap_admin({}).created is False
        assert "정책" in (auth.ensure_bootstrap_admin({"ADMIN_INITIAL_PASSWORD": "weak"}).reason or "")
        assert auth.user_count() == 0
        assert auth.ensure_bootstrap_admin({"ADMIN_USERNAME": "Boss", "ADMIN_INITIAL_PASSWORD": "Initial-pass-1"}).created is True
        first = auth.get_user(auth.list_users()[0].id)
        assert first is not None and (first.username, first.role, first.mustChangePassword) == ("boss", "admin", True)
        assert auth.ensure_bootstrap_admin({"ADMIN_INITIAL_PASSWORD": "Another-pass-1"}).created is False


# ---------- DB ----------
class TestDb:
    def test_migrations_and_iso_format(self, tmp_path: Path) -> None:
        f = tmp_path / "sub" / "app.db"
        db = open_db(f)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"users", "sessions", "ai_settings", "ai_keys", "projects", "youtube_accounts", "renders", "youtube_uploads"} <= names
        db.close()
        open_db(f).close()  # 다시 열어도 마이그레이션을 반복하지 않는다
        assert now_iso(datetime(2026, 12, 30, 1, 2, 3, 456789, tzinfo=UTC)) == "2026-12-30T01:02:03.456Z"
        assert parse_iso("2026-12-30T01:02:03.456Z") == datetime(2026, 12, 30, 1, 2, 3, 456000, tzinfo=UTC)

    def test_foreign_keys_cascade(self) -> None:
        db, auth, _ = mk_auth()
        u = auth.create_user("kim", "김", PW, "user")
        auth.create_session(u.id)
        db.execute("DELETE FROM users WHERE id = ?", (u.id,))
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO sessions (id_hash, user_id, created_at, expires_at, last_seen_at) VALUES ('h','nobody','a','b','c')")


# ---------- FastAPI 연결 ----------
def make_app(cfg: HttpConfig | None = None) -> tuple[FastAPI, AuthService]:
    _, auth, _ = mk_auth()
    app = FastAPI()
    install_http(app, cfg or HttpConfig(), auth)

    @app.get("/api/boom")
    def boom() -> None:
        raise RuntimeError("secret detail")

    @app.post("/api/echo")
    async def echo(request: Request) -> dict[str, Any]:
        return await read_json(request, 50)

    @app.post("/api/echo2")
    async def echo2(body: dict[str, Any] = Depends(json_body(50))) -> dict[str, Any]:  # noqa: B008
        return body

    @app.get("/api/me")
    def me(user: Any = Depends(require_user)) -> dict[str, Any]:  # noqa: B008
        return {"user": user.model_dump()}

    @app.get("/api/admin")
    def admin(user: Any = Depends(require_admin)) -> dict[str, str]:  # noqa: B008
        return {"id": user.id}

    @app.get("/page")
    def page() -> dict[str, bool]:
        return {"ok": True}

    return app, auth


class TestFastApiLayer:
    H: ClassVar[dict[str, str]] = {"x-requested-with": "fetch"}

    def test_error_shape_headers_and_csrf(self) -> None:
        app, _ = make_app()
        c = TestClient(app, base_url="http://127.0.0.1:8787", raise_server_exceptions=False)
        r = c.get("/api/nothing")
        assert r.status_code == 404 and r.json() == {"error": {"code": "NOT_FOUND", "message": "찾을 수 없습니다"}}
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
        r = c.post("/api/echo", json={})
        assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF"
        assert c.post("/api/echo", json={"a": 1}, headers=self.H).json() == {"a": 1}
        assert c.post("/api/echo", json={}, headers={**self.H, "origin": "https://evil.example"}).status_code == 403
        assert c.post("/page", headers=self.H).status_code == 405  # 비 API 경로는 CSRF 검사 대상이 아니다
        r = c.get("/api/boom")
        assert r.status_code == 500 and r.json() == {"error": {"code": "INTERNAL", "message": "서버 오류가 발생했습니다"}}
        assert "secret detail" not in r.text and r.headers["x-frame-options"] == "DENY"

    def test_bad_host_and_body_limits(self) -> None:
        app, _ = make_app()
        r = TestClient(app, base_url="http://evil.example").get("/api/me")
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
        app, _ = make_app()
        c = TestClient(app, base_url="http://localhost:8787")

        def gen() -> Any:
            for _ in range(10):
                yield b" " * 20

        r = c.post("/api/echo", content=gen(), headers=self.H)
        assert r.status_code == 413

    def test_production_headers(self) -> None:
        cfg = HttpConfig(production=True, app_origin="https://shorts.example.com", cookie_secure=True)
        app, _ = make_app(cfg)
        c = TestClient(app, base_url="https://shorts.example.com")
        api = c.get("/api/nothing")
        assert "default-src 'self'" in api.headers["content-security-policy"] and "strict-transport-security" in api.headers
        page = c.get("/page")  # NiceGUI 화면이 깨지지 않도록 엄격한 CSP 는 /api/ 응답에만 붙인다
        assert "content-security-policy" not in page.headers and "strict-transport-security" in page.headers
        assert "content-security-policy" in security_headers(cfg)
        assert "content-security-policy" not in security_headers(HttpConfig())

    def test_auth_dependencies(self) -> None:
        app, auth = make_app()
        c = TestClient(app, base_url="http://127.0.0.1:8787")
        r = c.get("/api/me")
        assert r.status_code == 401 and r.json()["error"] == {"code": "UNAUTHENTICATED", "message": "로그인이 필요합니다"}
        assert r.headers["set-cookie"].startswith("sid=;") and "Expires=Thu, 01 Jan 1970 00:00:00 GMT" in r.headers["set-cookie"]
        admin = auth.create_user("admin", "관리자", PW, "admin")
        kim = auth.create_user("kim", "김", PW, "user", must_change_password=True)
        kim_token = auth.create_session(kim.id).token
        c.cookies.set("sid", kim_token)
        r = c.get("/api/me")
        assert r.status_code == 403 and r.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
        auth.change_password(kim.id, PW, "New-passw0rd-1", kim_token)
        r = c.get("/api/me")
        assert r.status_code == 200 and r.json()["user"]["username"] == "kim"
        r = c.get("/api/admin")
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
        c.cookies.set("sid", auth.create_session(admin.id).token)
        assert c.get("/api/admin").json() == {"id": admin.id}

    def test_auth_error_handler_sets_retry_after(self) -> None:
        app, auth = make_app()

        @app.post("/api/login")
        def login() -> None:
            auth.authenticate("kim", "Wrong-pass-1", "1.2.3.4")

        auth.create_user("kim", "김", PW, "user")
        c = TestClient(app, base_url="http://127.0.0.1:8787")
        for _ in range(5):
            assert c.post("/api/login", headers=self.H).status_code == 401
        r = c.post("/api/login", headers=self.H)
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0 and r.json()["error"]["code"] == "RATE_LIMITED"


class TestCookies:
    def test_session_cookie_flags_and_parse(self) -> None:
        exp = datetime(2027, 1, 6, 0, 0, 0, tzinfo=UTC)
        c = session_cookie("abc-DEF_123", exp, HttpConfig())
        assert c == "sid=abc-DEF_123; Path=/; HttpOnly; SameSite=Lax; Expires=Wed, 06 Jan 2027 00:00:00 GMT"
        assert session_cookie("t", exp, HttpConfig(production=True, cookie_secure=True)).endswith("; Secure")
        assert parse_cookies("a=1; sid=abc%20x;=bad; flag") == {"a": "1", "sid": "abc x"}
        assert parse_cookies(None) == {}
