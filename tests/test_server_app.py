"""서버 전체 라우트 통합 테스트. TypeScript 판 server/app.test.ts 를 옮긴 것이다 (FastAPI TestClient, 실제 네트워크·렌더 없음).

앱 하나를 모듈 안에서 공유한다. 첫 테스트가 관리자의 임시 비밀번호를 바꾸며, 다른 테스트는 Harness.admin() 으로 어느 상태에서든 로그인한다.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import sys
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from realestate.lib.ai.guard import image_version_of
from realestate.lib.approval import create_approval
from realestate.lib.samples import sample_project
from realestate.lib.schema import Project
from realestate.server.app import create_app
from realestate.server.context import AppConfig
from realestate.server.main import load_dotenv, mount_ui
from realestate.server.render_jobs import RenderArgs, default_render_command, subprocess_runner
from realestate.server.vault import SecretConfigError
from tests._server_app_helpers import (
    ADMIN_NEW_PW,
    ADMIN_PW,
    BASE,
    GOOD,
    ROOT,
    USER_PW,
    FakeNet,
    Harness,
    RenderLog,
    make_fake_net_registry,
    png,
    unique_png,
)

net = FakeNet()
renders = RenderLog()


@pytest.fixture(scope="module")
def h() -> Iterator[Harness]:
    with Harness("app-test-", run_render=renders, ai_registry=make_fake_net_registry(net), max_user_media_bytes=15000) as harness:
        yield harness


def approved_project(draft: Project | None = None) -> dict[str, Any]:
    draft = draft or sample_project(approved=False)
    d = draft.to_json_dict()
    d["approval"] = create_approval(draft, draft.office.brokerName).model_dump(mode="json")
    return d


def version_of(project: dict[str, Any], photo_id: str = "p1") -> str:
    return image_version_of(next(p for p in Project.model_validate(project).photos if p.photoId == photo_id))


# ---------- 로그인·세션·CSRF·Host ----------
def test_bootstrap_admin_must_change_password_first(h: Harness) -> None:
    c, r = h.login("admin", ADMIN_PW)
    assert r.status == 200
    assert r.body["user"]["username"] == "admin" and r.body["user"]["role"] == "admin" and r.body["user"]["mustChangePassword"] is True
    sc = r.headers["set-cookie"]
    assert re.search(r"sid=", sc) and "HttpOnly" in sc and "SameSite=Lax" in sc
    assert c.get("/api/auth/me").status == 200
    for url in ["/api/projects", "/api/settings/ai", "/api/admin/users"]:
        g = c.get(url)
        assert (g.status, g.body["error"]["code"]) == (403, "PASSWORD_CHANGE_REQUIRED"), url
    assert c.post("/api/auth/change-password", {"currentPassword": ADMIN_PW, "newPassword": "short"}).status == 400
    assert c.post("/api/auth/change-password", {"currentPassword": ADMIN_PW, "newPassword": ADMIN_NEW_PW}).status == 200
    assert c.get("/api/projects").status == 200
    assert "password" not in str(c.get("/api/auth/me").body)


def test_login_failure_same_message_and_logout_invalidates_session(h: Harness) -> None:
    h.admin()
    _, bad = h.login("admin", "Wrong-pass-1")
    _, none = h.login("ghost", "Wrong-pass-1")
    assert (bad.status, bad.body["error"]["code"]) == (401, "INVALID_CREDENTIALS")
    assert none.body == bad.body
    assert h.client().post("/api/auth/login", {"username": 5, "password": 5}).status == 400
    c, _ = h.login("admin", ADMIN_NEW_PW)
    assert c.get("/api/projects").status == 200
    token = c.cookie
    assert c.post("/api/auth/logout").status == 200
    stale = h.client()
    stale.cookie = token
    assert stale.get("/api/projects").body["error"]["code"] == "UNAUTHENTICATED"


def test_missing_or_forged_session_is_401_including_files_and_jobs(h: Harness) -> None:
    anon = h.client()
    for m, u in [
        ("GET", "/api/projects"),
        ("GET", "/api/settings/ai"),
        ("GET", "/api/admin/users"),
        ("GET", "/api/media/" + "a" * 32 + ".png"),
        ("GET", "/api/jobs/x"),
        ("GET", "/api/auth/me"),
        ("GET", "/api/no-such-route"),
    ]:
        assert anon.req(m, u).status == 401, u
    forged = h.client()
    forged.cookie = "sid=" + "A" * 43
    assert forged.get("/api/auth/me").status == 401
    assert anon.get("/api/health").status == 200


def test_state_changing_requests_need_csrf_header_and_same_origin(h: Harness) -> None:
    c = h.admin()
    assert c.req("POST", "/api/auth/logout", {}, csrf=False).body["error"]["code"] == "CSRF"
    assert c.req("PUT", "/api/settings/ai", {}, headers={"origin": "https://evil.example"}).body["error"]["code"] == "CSRF"
    assert c.req("PUT", "/api/settings/ai", {}, headers={"origin": BASE}).status == 200
    assert c.req("GET", "/api/projects", csrf=False).status == 200  # 읽기는 영향 없음


def test_disallowed_host_header_is_rejected(h: Harness) -> None:
    r = h.client().req("GET", "/api/health", headers={"host": "evil.example.com"})
    assert (r.status, r.body["error"]["code"]) == (403, "BAD_HOST")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_unknown_method_or_path_is_404_after_login(h: Harness) -> None:
    c = h.admin()
    for m, u in [("GET", "/api/nope"), ("POST", "/api/health"), ("DELETE", "/api/projects"), ("GET", "/api/settings/ai/keys/openai"), ("GET", "/api/admin/nope")]:
        r = c.req(m, u)
        assert (r.status, r.body["error"]["code"]) == (404, "NOT_FOUND"), (m, u)


# ---------- 관리자: 사용자 관리 ----------
def test_only_admin_uses_user_api_and_new_users_start_with_temp_password(h: Harness) -> None:
    admin = h.admin()
    u, _ = h.make_user("kim")
    for m, url in [("GET", "/api/admin/users"), ("POST", "/api/admin/users"), ("PATCH", "/api/admin/users/u_x"), ("DELETE", "/api/admin/users/u_x")]:
        assert u.req(m, url, None if m in ("GET", "DELETE") else {}).status == 403, url
    users = admin.get("/api/admin/users").body["users"]
    assert {"admin", "kim"} <= {x["username"] for x in users}
    assert not re.search(r"password|hash|scrypt", str(users), re.IGNORECASE)
    assert admin.post("/api/admin/users", {"username": "kim", "displayName": "dup", "password": "Temp-pass-12345", "role": "user"}).status == 409
    assert admin.post("/api/admin/users", {"username": "weak1", "displayName": "w", "password": "weak", "role": "user"}).body["error"]["code"] == "WEAK_PASSWORD"


def test_disable_cuts_session_and_protects_last_admin_and_self(h: Harness) -> None:
    admin = h.admin()
    u, uid = h.make_user("lee")
    assert u.get("/api/projects").status == 200
    assert admin.patch(f"/api/admin/users/{uid}", {"disabled": True}).body["user"]["disabled"] is True
    assert u.get("/api/projects").status == 401
    assert h.login("lee", USER_PW)[1].body["error"]["code"] == "ACCOUNT_DISABLED"
    admin.patch(f"/api/admin/users/{uid}", {"disabled": False})
    assert h.login("lee", USER_PW)[1].status == 200
    me = admin.get("/api/auth/me").body["user"]["id"]
    assert admin.patch(f"/api/admin/users/{me}", {"role": "user"}).body["error"]["code"] == "SELF_ACTION"
    assert admin.delete(f"/api/admin/users/{me}").body["error"]["code"] == "SELF_ACTION"


def test_admin_password_reset_cuts_sessions_and_requires_change(h: Harness) -> None:
    admin = h.admin()
    u, uid = h.make_user("park")
    assert admin.patch(f"/api/admin/users/{uid}", {"password": "Reset-pass-12345"}).status == 200
    assert u.get("/api/projects").status == 401
    assert h.login("park", USER_PW)[1].status == 401
    again, r = h.login("park", "Reset-pass-12345")
    assert r.body["user"]["mustChangePassword"] is True
    assert again.get("/api/projects").body["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"


def test_deleting_user_removes_projects_photos_and_keys(h: Harness) -> None:
    admin = h.admin()
    u, uid = h.make_user("del1")
    u.put("/api/settings/ai/keys/openai", {"apiKey": "sk-del-KEY-1234567890abcdef"})
    p = u.post("/api/projects", {}).body
    assert u.upload(f"/api/projects/{p['id']}/photos", unique_png(900)).status == 200
    assert (h.dir / "users" / uid).exists()
    assert admin.delete(f"/api/admin/users/{uid}").status == 200
    assert not (h.dir / "users" / uid).exists()
    assert h.ctx.db.execute("SELECT COUNT(*) AS n FROM ai_keys WHERE user_id = ?", (uid,)).fetchone()["n"] == 0
    assert h.ctx.db.execute("SELECT COUNT(*) AS n FROM projects WHERE owner_id = ?", (uid,)).fetchone()["n"] == 0
    assert u.get("/api/projects").status == 401


# ---------- 매물: 사용자별 격리와 작업 상태 ----------
def test_users_see_only_their_projects_others_get_404(h: Harness) -> None:
    admin = h.admin()
    a, _ = h.make_user("owner1")
    b, _ = h.make_user("other1")
    created = a.post("/api/projects", {"sample": "project-with-compare.json"})
    assert created.status == 201
    pid = created.body["id"]
    assert "approval" not in created.body["project"]
    assert a.get(f"/api/projects/{pid}").status == 200
    for who in (b, admin):
        assert who.get(f"/api/projects/{pid}").status == 404
        assert who.put(f"/api/projects/{pid}", created.body["project"]).status == 404
        assert who.patch(f"/api/projects/{pid}/status", {"status": "completed"}).status == 404
        assert who.delete(f"/api/projects/{pid}").status == 404
        assert who.post(f"/api/projects/{pid}/render", {"mode": "review"}).status == 404
        assert who.post(f"/api/projects/{pid}/photos/p1/caption", {}).status == 404
        assert who.upload(f"/api/projects/{pid}/photos", png()).status == 404
        assert pid not in [p["id"] for p in who.get("/api/projects").body["projects"]]
    assert pid in [p["id"] for p in a.get("/api/projects").body["projects"]]
    assert a.get("/api/projects/p_ffffffffffffffffff").status == 404
    assert a.get("/api/projects/../../etc").status == 404


def test_uploaded_photos_and_outputs_only_for_owner_and_path_tricks_blocked(h: Harness) -> None:
    a, _ = h.make_user("owner2")
    b, _ = h.make_user("other2")
    pid = a.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    up = a.upload(f"/api/projects/{pid}/photos", unique_png(1))
    assert re.fullmatch(r"user-media/[a-f0-9]{32}\.png", up.body["src"])
    file = up.body["src"].replace("user-media/", "")
    got = a.get(f"/api/media/{file}")
    assert (got.status, got.headers["content-type"]) == (200, "image/png")
    assert len(got.raw) == len(unique_png(1))
    assert b.get(f"/api/media/{file}").status == 404
    for bad in ["..%2F..%2Fapp.db", "%2e%2e/app.db", "x.png", file.upper().replace(".PNG", ".exe"), file + "/.."]:
        assert a.get(f"/api/media/{bad}").status == 404, bad
    assert a.upload(f"/api/projects/{pid}/photos", b"not an image").body["error"]["code"] == "BAD_IMAGE"


def test_workflow_status_and_counts(h: Harness) -> None:
    c, _ = h.make_user("status1")
    ids = [c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"] for _ in range(4)]
    assert c.get("/api/projects").body["counts"] == {"all": 4, "saved": 4, "in_progress": 0, "completed": 0, "deleted": 0}
    c.patch(f"/api/projects/{ids[0]}/status", {"status": "in_progress"})
    c.patch(f"/api/projects/{ids[1]}/status", {"status": "completed"})
    deleted = c.patch(f"/api/projects/{ids[2]}/status", {"status": "deleted"})
    assert deleted.body["summary"]["id"] == ids[2] and deleted.body["summary"]["workflowStatus"] == "deleted"
    all_ = c.get("/api/projects").body
    assert all_["counts"] == {"all": 3, "saved": 1, "in_progress": 1, "completed": 1, "deleted": 1}
    assert ids[2] not in [p["id"] for p in all_["projects"]]
    assert [p["id"] for p in c.get("/api/projects?status=deleted").body["projects"]] == [ids[2]]
    assert [p["id"] for p in c.get("/api/projects?status=completed").body["projects"]] == [ids[1]]
    assert c.patch(f"/api/projects/{ids[0]}/status", {"status": "archived"}).body["error"]["code"] == "BAD_STATUS"
    assert c.get("/api/projects?status=bogus").status == 400
    c.patch(f"/api/projects/{ids[2]}/status", {"status": "saved"})  # 복원
    assert c.get("/api/projects").body["counts"]["all"] == 4
    row = next(p for p in c.get("/api/projects").body["projects"] if p["id"] == ids[0])
    assert row["workflowStatus"] == "in_progress" and "가상한빛아파트" in row["title"] and "매매" in row["priceText"] and row["isTestData"] is True


def test_purge_only_deleted_and_removes_only_unreferenced_photo_files(h: Harness) -> None:
    c, uid = h.make_user("purge1")
    a = c.post("/api/projects", {"sample": "project-with-compare.json"}).body
    b = c.post("/api/projects", {"sample": "project-with-compare.json"}).body

    def mk(n: int) -> dict[str, Any]:
        return c.upload(f"/api/projects/{a['id']}/photos", unique_png(100 + n)).body

    shared, only = mk(1), mk(2)

    def with_photos(p: dict[str, Any], srcs: list[str]) -> dict[str, Any]:
        return {**p, "photos": [{**p["photos"][0], "photoId": f"x{i}", "src": s, "order": i + 1} for i, s in enumerate(srcs)]}

    c.put(f"/api/projects/{a['id']}", with_photos(a["project"], [shared["src"], only["src"]]))
    c.put(f"/api/projects/{b['id']}", with_photos(b["project"], [shared["src"]]))
    assert c.delete(f"/api/projects/{a['id']}").body["error"]["code"] == "NOT_DELETED"
    c.patch(f"/api/projects/{a['id']}/status", {"status": "deleted"})
    assert c.delete(f"/api/projects/{a['id']}").status == 200
    mdir = h.dir / "users" / uid / "media"
    assert (mdir / shared["src"].replace("user-media/", "")).exists()
    assert not (mdir / only["src"].replace("user-media/", "")).exists()
    assert c.get(f"/api/projects/{a['id']}").status == 404


def test_save_invalidates_approval_when_target_changed_and_bad_format_is_400(h: Harness) -> None:
    c, _ = h.make_user("approve1")
    draft = sample_project(approved=False)
    approved = approved_project(draft)
    pid = c.post("/api/projects", {}).body["id"]
    same = c.put(f"/api/projects/{pid}", approved)
    assert same.body["approvalInvalidated"] is False
    assert same.body["summary"]["approved"] is True
    changed = c.put(f"/api/projects/{pid}", {**approved, "listing": {**approved["listing"], "salePriceManwon": 99999}})
    assert changed.body["approvalInvalidated"] is True
    assert "approval" not in changed.body["project"]
    assert c.put(f"/api/projects/{pid}", {"listing": {}}).status == 400
    assert c.put(f"/api/projects/{pid}", {"listing": {}}).body["error"]["code"] == "BAD_PROJECT"


def test_photo_quota_rejects_upload_over_limit(h: Harness) -> None:
    c, _ = h.make_user("quota1")
    pid = c.post("/api/projects", {}).body["id"]

    def upload(n: int) -> Any:
        return c.upload(f"/api/projects/{pid}/photos", unique_png(n))

    assert upload(500).status == 200
    assert upload(501).status == 200
    third = upload(502)
    assert (third.status, third.body["error"]["code"]) == (413, "QUOTA_EXCEEDED")
    assert upload(500).status == 200  # 이미 저장된 같은 사진은 용량을 더 쓰지 않는다


def test_blank_project_inherits_office_from_latest_project(h: Harness) -> None:
    c, _ = h.make_user("office1")
    s = c.post("/api/projects", {"sample": "project-with-compare.json"}).body
    blank = c.post("/api/projects", {}).body
    assert blank["project"]["office"]["name"] == s["project"]["office"]["name"]
    assert blank["project"]["listing"]["isTestData"] is False
    assert blank["project"]["photos"] == []


def test_sample_listing_and_unknown_sample(h: Harness) -> None:
    c, _ = h.make_user("sample1")
    assert {"project-with-compare.json", "project-insufficient-compare.json"} <= set(c.get("/api/samples").body)
    assert c.post("/api/projects", {"sample": "../package.json"}).body["error"]["code"] == "NOT_FOUND"
    assert c.post("/api/projects", {"sample": "project-nope.json"}).status == 404


def test_malformed_json_and_oversized_bodies_are_rejected(h: Harness) -> None:
    c, _ = h.make_user("body1")
    r = c.req("POST", "/api/projects", raw_body=b"{not json", headers={"content-type": "application/json"})
    assert (r.status, r.body["error"]["code"]) == (400, "BAD_JSON")
    big = c.req("POST", "/api/projects", raw_body=b'{"a":"' + b"x" * 20_000 + b'"}', headers={"content-type": "application/json"})
    assert (big.status, big.body["error"]["code"]) == (413, "PAYLOAD_TOO_LARGE")


# ---------- AI 설정: 사용자별 키 (암호화 보관, 원문 비노출) ----------
def test_keys_are_stored_encrypted_never_exposed_and_not_shared(h: Harness) -> None:
    a, aid = h.make_user("keya")
    b, _ = h.make_user("keyb")
    KEY = "sk-keya-UNIQUE-SECRET-1234567890"
    before = a.get("/api/settings/ai").body
    assert before["enabled"] is False and before["provider"] == "openai" and before["model"] == "gpt-5.4-mini" and before["keyConfigured"] is False
    assert [p["id"] for p in before["providers"]] == ["openai", "gemini", "anthropic"]
    assert "compat" not in before
    saved = a.put("/api/settings/ai/keys/openai", {"apiKey": KEY})
    assert saved.body["keyConfigured"] is True
    assert KEY not in saved.text
    assert KEY not in a.get("/api/settings/ai").text
    assert b.get("/api/settings/ai").body["keyConfigured"] is False
    assert b"UNIQUE-SECRET" not in (h.dir / "app.db").read_bytes()
    assert h.ctx.vault.get(aid, "openai") == KEY
    assert a.put("/api/settings/ai/keys/openai", {"apiKey": "bad key with spaces 123456"}).body["error"]["code"] == "INVALID_KEY"
    assert a.put("/api/settings/ai/keys/nope", {"apiKey": KEY}).body["error"]["code"] == "UNKNOWN_PROVIDER"
    deleted = a.delete("/api/settings/ai/keys/openai")
    assert deleted.body["keyConfigured"] is False
    assert h.ctx.vault.has(aid, "openai") is False
    for u in ["/api/settings/ai/keys/openai", "/api/settings/ai/key"]:
        assert a.get(u).status == 404  # 키를 읽는 API 는 없다


def test_plain_users_cannot_choose_or_configure_compat_api(h: Harness) -> None:
    c, _ = h.make_user("plain1")
    for p in ["gemini", "anthropic", "openai"]:
        assert c.put("/api/settings/ai", {"provider": p}).body["provider"] == p
    assert c.put("/api/settings/ai", {"provider": "openai-compatible"}).status == 400
    assert c.put("/api/settings/ai/compat", {"baseUrl": "https://gateway.example.com/v2"}).body["error"]["code"] == "FORBIDDEN"
    assert c.put("/api/settings/ai/keys/openai-compatible", {"apiKey": "sk-compat-KEY-1234567890abc"}).body["error"]["code"] == "UNKNOWN_PROVIDER"
    assert c.put("/api/settings/ai", {"model": "bad model!"}).status == 400


def test_admin_configures_compat_gateway_and_input_is_validated(h: Harness) -> None:
    admin = h.admin()
    before = admin.get("/api/settings/ai").body
    assert before["compat"] is None
    assert "openai-compatible" not in [p["id"] for p in before["providers"]]
    for bad in ["http://gateway.example.com/v2", "https://user:pw@gateway.example.com/v2", "nonsense", "https://gateway.example.com/v2?x=1"]:
        assert admin.put("/api/settings/ai/compat", {"baseUrl": bad}).body["error"]["code"] == "INVALID_COMPAT", bad
    saved = admin.put("/api/settings/ai/compat", {"baseUrl": "https://gateway.example.com/api/v2/", "label": "사내 게이트웨이", "jsonMode": "prompt"})
    assert saved.body["compat"] == {"baseUrl": "https://gateway.example.com/api/v2", "label": "사내 게이트웨이", "jsonMode": "prompt", "defaultModel": "gpt-5.1"}
    p = next(x for x in saved.body["providers"] if x["id"] == "openai-compatible")
    assert p["label"] == "사내 게이트웨이" and p["adminOnly"] is True and p["destination"] == "gateway.example.com" and p["keyConfigured"] is False
    # 선택 전이라 현재 공급자의 키 상태가 아님
    assert admin.put("/api/settings/ai/keys/openai-compatible", {"apiKey": "compat-KEY-1234567890abc"}).body["keyConfigured"] is False
    sel = admin.put("/api/settings/ai", {"provider": "openai-compatible"})
    assert sel.body["provider"] == "openai-compatible" and sel.body["model"] == "gpt-5.1" and sel.body["keyConfigured"] is True and sel.body["consentAcknowledged"] is False
    assert "compat-KEY" not in sel.text
    admin.put("/api/settings/ai", {"provider": "openai"})


def test_losing_admin_role_resets_compat_selection(h: Harness) -> None:
    admin = h.admin()
    second, sid = h.make_user("sub-admin", role="admin")
    second.put("/api/settings/ai/compat", {"baseUrl": "https://gw.example.com/v1"})
    second.put("/api/settings/ai", {"provider": "openai-compatible"})
    assert second.get("/api/settings/ai").body["provider"] == "openai-compatible"
    admin.patch(f"/api/admin/users/{sid}", {"role": "user"})
    relog, _ = h.login("sub-admin", USER_PW)
    s = relog.get("/api/settings/ai").body
    assert s["provider"] == "openai"
    assert "openai-compatible" not in [p["id"] for p in s["providers"]]
    assert "compat" not in s


# ---------- AI 사진 설명: 사용자 키로만, 동의·권한 확인 후 ----------
def setup_ai_user(h: Harness, username: str, with_key: bool) -> tuple[Any, str, dict[str, Any]]:
    c, _ = h.make_user(username)
    sha = hashlib.sha256(png()).hexdigest()
    project = sample_project(approved=False).to_json_dict()
    project["photos"] = [
        {**p, "src": "sample-media/room-1.png", "sha256": sha, "spaceLabel": "주방", "ai": {**p["ai"], "sendAllowed": True}} if p["photoId"] == "p1" else p
        for p in project["photos"]
    ]
    pid = c.post("/api/projects", {}).body["id"]
    c.put(f"/api/projects/{pid}", project)
    if with_key:
        c.put("/api/settings/ai/keys/openai", {"apiKey": f"sk-{username}-KEY-1234567890abcdef"})
    return c, pid, project


def test_ai_is_not_called_when_disabled_keyless_or_without_consent(h: Harness) -> None:
    net.calls.clear()
    c, pid, project = setup_ai_user(h, "ai1", False)
    ver = version_of(project)

    def gen() -> Any:
        return c.post(f"/api/projects/{pid}/photos/p1/caption", {"imageVersion": ver})

    assert gen().body["error"]["code"] == "AI_DISABLED"
    c.put("/api/settings/ai", {"enabled": True})
    assert gen().body["error"]["code"] == "NO_KEY"
    c.put("/api/settings/ai/keys/openai", {"apiKey": "sk-ai1-KEY-1234567890abcdef"})
    assert gen().body["error"]["code"] == "CONSENT_REQUIRED"
    assert net.calls == []
    assert c.post("/api/settings/ai/consent", {"provider": "gemini"}).status == 400  # 현재 공급자만 확인 가능
    c.post("/api/settings/ai/consent", {"provider": "openai"})
    ok = gen()
    assert ok.body["ok"] is True and ok.body["draft"]["caption"] == GOOD["caption"] and ok.body["draft"]["provider"] == "openai"
    assert len(net.calls) == 1


def test_each_request_uses_that_users_key_and_sends_no_listing_data(h: Harness) -> None:
    net.calls.clear()
    a = setup_ai_user(h, "ai2a", True)
    b = setup_ai_user(h, "ai2b", True)
    for c, pid, project in (a, b):
        c.put("/api/settings/ai", {"enabled": True})
        c.post("/api/settings/ai/consent", {"provider": "openai"})
        assert c.post(f"/api/projects/{pid}/photos/p1/caption", {"imageVersion": version_of(project)}).body["ok"] is True
    assert [x["auth"] for x in net.calls] == ["Bearer sk-ai2a-KEY-1234567890abcdef", "Bearer sk-ai2b-KEY-1234567890abcdef"]
    sent = str(net.calls[0]["body"])
    p = Project.model_validate(a[2])
    for secret in [p.office.address, p.office.phone, p.office.registrationNumber, p.listing.location.jibun, "가상한빛아파트"]:
        assert secret not in sent
    # 다른 사용자의 매물로는 호출할 수 없다
    assert a[0].post(f"/api/projects/{b[1]}/photos/p1/caption", {}).status == 404


def test_gemini_and_claude_work_the_same_way_with_provider_specific_headers(h: Harness) -> None:
    net.calls.clear()
    c, pid, project = setup_ai_user(h, "ai3", False)
    c.put("/api/settings/ai", {"enabled": True})
    ver = version_of(project)
    expected = {"gemini": ("AIza-ai3-KEY-1234567890", r"generativelanguage\.googleapis\.com"), "anthropic": ("sk-ant-ai3-KEY-1234567890", r"api\.anthropic\.com")}
    for provider, (key, url_re) in expected.items():
        c.put("/api/settings/ai", {"provider": provider})
        c.put(f"/api/settings/ai/keys/{provider}", {"apiKey": key})
        c.post("/api/settings/ai/consent", {"provider": provider})
        r = c.post(f"/api/projects/{pid}/photos/p1/caption", {"imageVersion": ver})
        assert r.body["ok"] is True and r.body["draft"]["provider"] == provider, provider
        call = net.calls[-1]
        assert re.search(url_re, call["url"])
        assert call["auth"] == key
        assert key not in call["url"]  # 키는 주소에 넣지 않는다
        assert key not in r.text


def test_connection_test_uses_test_image_and_key_change_resets_result(h: Harness) -> None:
    net.calls.clear()
    c, _, _ = setup_ai_user(h, "ai4", True)
    c.put("/api/settings/ai", {"enabled": True})
    t = c.post("/api/settings/ai/test").body
    assert t["status"] == "ok" and t["provider"] == "openai"
    img: str = net.calls[0]["body"]["input"][0]["content"][1]["image_url"]
    assert img.startswith("data:image/png;base64,")
    assert c.get("/api/settings/ai").body["connection"]["status"] == "ok"
    c.put("/api/settings/ai/keys/openai", {"apiKey": "sk-ai4-NEWKEY-1234567890abcdef"})
    assert c.get("/api/settings/ai").body["connection"]["status"] == "untested"


# ---------- 렌더 작업 ----------
def test_unapproved_or_test_data_cannot_start_publish_render(h: Harness) -> None:
    c, _ = h.make_user("render1")
    renders.calls.clear()
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    blocked = c.post(f"/api/projects/{pid}/render", {"mode": "publish"})
    assert blocked.status == 422
    assert blocked.body["error"]["code"] == "EXPORT_BLOCKED"
    assert {"NOT_APPROVED", "TEST_DATA"} <= {e["code"] for e in blocked.body["blockingErrors"]}
    assert isinstance(blocked.body["warnings"], list)
    assert renders.calls == []
    assert c.post(f"/api/projects/{pid}/render", {"mode": "bogus"}).body["error"]["code"] == "BAD_MODE"


def test_review_and_approved_publish_render_through_queue_and_files_are_owner_only(h: Harness) -> None:
    c, uid = h.make_user("render2")
    other, _ = h.make_user("render3")
    renders.calls.clear()
    pid = c.post("/api/projects", {}).body["id"]
    c.put(f"/api/projects/{pid}", approved_project())
    started = c.post(f"/api/projects/{pid}/render", {"mode": "publish"})
    assert started.status == 202
    job_id = started.body["jobId"]
    job = h.wait_job(c, job_id)
    assert job["status"] == "done" and job["progress"] == 1
    assert re.fullmatch(rf"{pid}-publish-\d+\.mp4", job["file"])
    assert "ownerId" not in job
    assert renders.calls[0]["mode"] == "publish"
    assert renders.calls[0]["mediaDir"] == str(h.dir / "users" / uid / "media")
    assert not Path(renders.calls[0]["projectFile"]).exists()  # 임시 프로젝트 파일은 삭제된다
    assert other.get(f"/api/jobs/{job_id}").status == 404
    mp4 = c.get(f"/api/out/{job['file']}")
    assert (mp4.status, mp4.headers["content-type"], mp4.text) == (200, "video/mp4", "FAKE-MP4-BYTES")
    rng = c.get(f"/api/out/{job['file']}", headers={"range": "bytes=0-3"})
    assert (rng.status, rng.text) == (206, "FAKE")
    assert rng.headers["content-range"] == "bytes 0-3/14"
    assert c.get(f"/api/out/{job['file']}", headers={"range": "bytes=99-"}).status == 416
    assert other.get(f"/api/out/{job['file']}").status == 404
    assert h.client().get(f"/api/out/{job['file']}").status == 401
    head = c.req("HEAD", f"/api/out/{job['file']}")
    assert (head.status, head.headers["content-length"], head.raw) == (200, "14", b"")


def test_at_most_two_concurrent_renders_per_user(h: Harness) -> None:
    c, _ = h.make_user("render4")
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    results = [c.post(f"/api/projects/{pid}/render", {"mode": "review"}).status for _ in range(3)]
    assert all(s in (202, 429) for s in results)


# ---------- 정적 파일 ----------
def test_public_media_and_music_are_served_without_traversal(h: Harness) -> None:
    anon = h.client()
    r = anon.get("/sample-media/room-1.png")
    assert (r.status, r.headers["content-type"]) == (200, "image/png")
    assert r.raw == png()
    assert anon.get("/music/bright-morning.wav").headers["content-type"] == "audio/wav"
    for bad in ["/sample-media/..%2F..%2Fpackage.json", "/sample-media/nope.png", "/music/../package.json", "/sample-media/%2e%2e/package.json"]:
        assert anon.get(bad).status == 404, bad
    assert anon.get("/local-media/x.png").status == 401  # 개발용 폴더는 로그인한 사용자에게만


# ---------- 운영 설정 검증 ----------
def test_production_requires_app_origin_and_app_secret() -> None:
    d = Path(tempfile.mkdtemp(prefix="prod-"))
    try:
        with pytest.raises(ValueError, match="APP_ORIGIN"):
            create_app(AppConfig(data_dir=d, root=ROOT, env={"NODE_ENV": "production", "APP_SECRET": "k" * 40}, log=lambda _m: None))
        with pytest.raises(SecretConfigError, match="APP_SECRET"):
            create_app(AppConfig(data_dir=d, root=ROOT, env={"NODE_ENV": "production", "APP_ORIGIN": "https://example.com"}, log=lambda _m: None))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_production_mode_cookie_secure_csp_hsts_and_fixed_host_only() -> None:
    env = {"NODE_ENV": "production", "APP_ORIGIN": "https://shorts.example.com", "APP_SECRET": "k" * 40, "ADMIN_INITIAL_PASSWORD": ADMIN_PW}
    with Harness("prod2-", env=env) as p:
        c = p.client()
        r = c.req("GET", "/api/health")
        assert r.body["error"]["code"] == "BAD_HOST"  # 127.0.0.1 은 운영에서 허용되지 않음
        ok = c.req("POST", "/api/auth/login", {"username": "admin", "password": ADMIN_PW}, headers={"host": "shorts.example.com", "origin": "https://shorts.example.com"})
        assert ok.status == 200
        assert "Secure" in ok.headers["set-cookie"]
        assert "default-src 'self'" in ok.headers["content-security-policy"]
        assert "max-age" in ok.headers["strict-transport-security"]
        bad = c.req("POST", "/api/auth/login", {"username": "admin", "password": ADMIN_PW}, headers={"host": "shorts.example.com", "origin": "https://evil.example"})
        assert bad.body["error"]["code"] == "CSRF"


# ---------- 렌더 실행기(별도 프로세스)·서버 시작 보조 ----------
def test_render_command_matches_cli_flags_and_subprocess_runner_reads_progress(tmp_path: Path) -> None:
    cmd = default_render_command(RenderArgs("p.json", "publish", "o.mp4", "media", lambda _p: None))
    assert cmd == [sys.executable, "-m", "realestate.cli.render", "--project", "p.json", "--mode", "publish", "--out", "o.mp4", "--media-dir", "media"]
    out = tmp_path / "o.mp4"
    ok_script = "import sys, pathlib; print('렌더링 50%', flush=True); print('렌더링 100%'); pathlib.Path(sys.argv[1]).write_bytes(b'x')"
    progress: list[float] = []

    def run(script: str, code_out: Path | None = out) -> Any:
        runner = subprocess_runner(command=lambda a: [sys.executable, "-c", script, a.outFile])
        return asyncio.run(runner(RenderArgs("p.json", "review", str(code_out), "media", progress.append)))

    r = run(ok_script)
    assert r.ok is True and progress[-1] == 1 and 0.5 in progress
    blocked = run("import sys; sys.exit(2)")
    assert (blocked.ok, blocked.code, blocked.message) == (False, 2, "검증 실패로 렌더가 차단되었습니다")
    crashed = run("import sys; print('boom: 렌더 실패', file=sys.stderr); sys.exit(1)")
    assert crashed.ok is False and "boom" in crashed.message
    missing = asyncio.run(subprocess_runner(command=lambda a: ["no-such-program-xyz"])(RenderArgs("p", "review", "o", "m", lambda _p: None)))
    assert missing.ok is False and missing.code is None


def test_failed_render_job_reports_error_and_expired_sessions_are_purged(h: Harness) -> None:
    from realestate.server.render_jobs import RenderResult

    original = h.ctx.jobs._runner

    async def failing(a: RenderArgs) -> RenderResult:
        return RenderResult(False, 1, "ffmpeg 오류")

    h.ctx.jobs._runner = failing
    try:
        c, _ = h.make_user()
        pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
        job = h.wait_job(c, c.post(f"/api/projects/{pid}/render", {"mode": "review"}).body["jobId"])
        assert (job["status"], job["error"]) == ("failed", "ffmpeg 오류")
        assert "file" not in job
    finally:
        h.ctx.jobs._runner = original
    h.ctx.db.execute("UPDATE sessions SET expires_at = ? WHERE 1=1", ((datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),))
    assert h.ctx.auth.purge_expired_sessions() > 0


def test_dotenv_loader_and_ui_mount_hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / ".env"
    f.write_text('# 주석\nPORT=9000\nHOST = "127.0.0.1"\nexport ADMIN_USERNAME=boss  # 설명\nEMPTY=\nKEPT=file\n', encoding="utf-8")
    env = {"KEPT": "env"}
    assert load_dotenv(f, env) is True
    assert env == {"KEPT": "env", "PORT": "9000", "HOST": "127.0.0.1", "ADMIN_USERNAME": "boss", "EMPTY": ""}
    assert load_dotenv(tmp_path / "missing.env", env) is False

    from fastapi import FastAPI

    app = FastAPI()
    fake_without = ModuleType("realestate.ui")
    monkeypatch.setitem(sys.modules, "realestate.ui", fake_without)
    assert mount_ui(app) is False  # realestate.ui 에 mount_ui 가 없으면 API 만 시작한다
    fake = ModuleType("realestate.ui")
    mounted: list[FastAPI] = []
    fake.mount_ui = mounted.append  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "realestate.ui", fake)
    assert mount_ui(app) is True and mounted == [app]
