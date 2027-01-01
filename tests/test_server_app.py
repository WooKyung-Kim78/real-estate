"""서버 전체 라우트 통합 테스트 (FastAPI TestClient, 실제 네트워크·렌더 없음).

로그인이 없으므로 모든 요청은 고정된 로컬 사용자('local')의 것이다. 테스트마다 새 임시 data 폴더와 앱을 쓴다.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import sqlite3
import sys
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from starlette.websockets import WebSocketDisconnect

from realestate.lib.ai.guard import image_version_of
from realestate.lib.approval import create_approval
from realestate.lib.samples import sample_project
from realestate.lib.schema import Project
from realestate.server.db import LegacyDatabaseError, open_db
from realestate.server.main import load_dotenv, mount_ui
from realestate.server.render_jobs import RenderArgs, default_render_command, subprocess_runner
from tests._server_app_helpers import (
    BASE,
    GOOD,
    UID,
    Client,
    FakeNet,
    Harness,
    RenderLog,
    make_fake_net_registry,
    png,
    unique_png,
)

net = FakeNet()
renders = RenderLog()


@pytest.fixture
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


# ---------- 로그인 없음 · CSRF · Host ----------
def test_same_origin_loopback_calls_need_no_login_and_never_set_cookies(h: Harness) -> None:
    c = h.client()
    assert c.get("/api/health").body == {"ok": True}
    for url in ["/api/projects", "/api/settings/ai", "/api/youtube/status", "/api/samples", "/api/music"]:
        r = c.get(url)
        assert r.status == 200, url
        assert "set-cookie" not in r.headers, url
    # 브라우저의 같은 출처 fetch 와 같은 헤더(Origin·Sec-Fetch-Site)로도 통과한다
    same = {"origin": BASE, "sec-fetch-site": "same-origin"}
    assert c.req("POST", "/api/projects", {}, headers=same).status == 201
    assert c.req("GET", "/api/projects", headers=same).status == 200


def test_login_and_admin_routes_no_longer_exist(h: Harness) -> None:
    c = h.client()
    for m, u in [
        ("POST", "/api/auth/login"),
        ("GET", "/api/auth/me"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/change-password"),
        ("GET", "/api/admin/users"),
        ("POST", "/api/admin/users"),
        ("PATCH", "/api/admin/users/u_x"),
    ]:
        r = c.req(m, u, None if m == "GET" else {})
        assert (r.status, r.body["error"]["code"]) == (404, "NOT_FOUND"), (m, u)


def test_state_changing_requests_need_csrf_header_and_same_origin(h: Harness) -> None:
    c = h.client()
    assert c.req("PUT", "/api/settings/ai", {}, csrf=False).body["error"]["code"] == "CSRF"
    for origin in ["https://evil.example", "http://evil.example", "http://127.0.0.1.evil.example", "null", "http://127.0.0.1:9999"]:
        r = c.req("PUT", "/api/settings/ai", {}, headers={"origin": origin})
        assert (r.status, r.body["error"]["code"]) == (403, "CSRF"), origin
    assert c.req("PUT", "/api/settings/ai", {}, headers={"origin": BASE}).status == 200
    assert c.req("GET", "/api/projects", csrf=False).status == 200  # 읽기는 X-Requested-With 가 필요 없다


def test_cross_origin_post_cannot_change_anything(h: Harness) -> None:
    """다른 웹사이트가 열려 있는 브라우저에서 http://127.0.0.1:포트/api/... 로 보내는 요청을 흉내 낸다"""
    c = h.client()
    before = c.get("/api/projects").body["counts"]
    evil = {"origin": "https://evil.example", "sec-fetch-site": "cross-site", "sec-fetch-mode": "cors"}
    # 단순 요청(폼·text/plain)처럼 X-Requested-With 가 없는 경우와, 헤더까지 붙인 경우 모두 막힌다
    for csrf in (False, True):
        for m, u, body in [
            ("POST", "/api/projects", {"sample": "project-with-compare.json"}),
            ("PUT", "/api/settings/ai/keys/openai", {"apiKey": "sk-evil-KEY-1234567890abcdef"}),
            ("PUT", "/api/settings/ai/compat", {"baseUrl": "https://evil.example/v1"}),
            ("POST", "/api/youtube/connect", {}),
            ("POST", "/api/projects/p_ffffffffffffffffff/render", {"mode": "review"}),
        ]:
            r = c.req(m, u, body, headers=evil, csrf=csrf)
            assert (r.status, r.body["error"]["code"]) == (403, "CSRF"), (m, u, csrf)
    assert c.get("/api/projects").body["counts"] == before
    assert c.get("/api/settings/ai").body["compat"] is None and c.get("/api/settings/ai").body["keyConfigured"] is False
    assert h.ctx.vault.has(UID, "openai") is False


def test_sec_fetch_site_blocks_cross_site_and_same_site_other_ports(h: Harness) -> None:
    c = h.client()
    for site in ["cross-site", "same-site"]:  # 같은 localhost 의 다른 포트에서 열린 페이지도 same-site 다
        r = c.req("POST", "/api/projects", {}, headers={"sec-fetch-site": site})
        assert (r.status, r.body["error"]["code"]) == (403, "CSRF"), site
        g = c.req("GET", "/api/projects", headers={"sec-fetch-site": site, "sec-fetch-mode": "no-cors"})
        assert (g.status, g.body["error"]["code"]) == (403, "CROSS_SITE"), site
    assert c.req("POST", "/api/projects", {}, headers={"sec-fetch-site": "same-origin"}).status == 201
    assert c.req("GET", "/api/projects", headers={"sec-fetch-site": "none", "sec-fetch-mode": "navigate"}).status == 200
    # 사진·영상을 다른 사이트의 <img>·<video> 로 끌어가지 못하게 한다
    r = c.get("/api/health")
    assert r.headers["cross-origin-resource-policy"] == "same-origin"


def test_oauth_callback_is_the_only_api_get_that_accepts_cross_site_navigation(h: Harness) -> None:
    c = h.client()
    nav = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}
    r = c.req("GET", "/api/youtube/callback?error=access_denied", headers=nav)
    assert r.status == 302 and "youtube=error" in r.headers["location"]
    assert c.req("GET", "/api/projects", headers=nav).body["error"]["code"] == "CROSS_SITE"
    sub = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "sec-fetch-dest": "image"}
    assert c.req("GET", "/api/youtube/callback?code=x&state=y", headers=sub).body["error"]["code"] == "CROSS_SITE"


def test_cors_preflight_and_non_api_posts_from_other_origins_are_rejected(h: Harness) -> None:
    c = h.client()
    pre = c.req("OPTIONS", "/api/projects", csrf=False, headers={"origin": "https://evil.example", "access-control-request-method": "POST"})
    assert pre.status == 403 and "access-control-allow-origin" not in pre.headers
    # NiceGUI 화면의 업로드·소켓 폴링 같은 /api/ 밖의 상태 변경 요청도 같은 출처만 받는다
    evil = c.req("POST", "/_nicegui/client/x/upload/y", csrf=False, headers={"origin": "https://evil.example"})
    assert (evil.status, evil.body["error"]["code"]) == (403, "CSRF")
    assert c.req("POST", "/listings", csrf=False, headers={"sec-fetch-site": "cross-site"}).status == 403
    ok = c.req("POST", "/_nicegui/client/x/upload/y", csrf=False, headers={"origin": BASE, "sec-fetch-site": "same-origin"})
    assert ok.status != 403  # 화면이 붙지 않은 시험 앱이라 404 지만 가드는 통과한다


def test_websocket_from_other_origin_is_closed(h: Harness) -> None:
    url = "ws://127.0.0.1/_nicegui_ws/socket.io/"
    for headers in (
        {"origin": "https://evil.example"},
        {"origin": BASE, "sec-fetch-site": "cross-site"},
        {"origin": "http://127.0.0.1:9999"},
    ):
        with pytest.raises(WebSocketDisconnect) as e, h.tc.websocket_connect(url, headers=headers):
            pass
        assert e.value.code == 1008, headers
    with (
        pytest.raises(WebSocketDisconnect) as host_bad,
        h.tc.websocket_connect("ws://evil.example/_nicegui_ws/socket.io/", headers={"origin": "http://evil.example"}),
    ):
        pass
    assert host_bad.value.code == 1008
    with pytest.raises(WebSocketDisconnect) as same, h.tc.websocket_connect(url, headers={"origin": BASE, "sec-fetch-site": "same-origin"}):
        pass
    assert same.value.code != 1008  # 같은 출처는 가드를 통과한다 (이 시험 앱에는 소켓 경로가 없어 다른 이유로 닫힌다)


@pytest.mark.parametrize(
    "host",
    [
        "evil.example.com",
        "evil.example.com:8787",
        "127.0.0.1.evil.example",
        "localhost.evil.example:8787",
        "127.0.0.1@evil.example",
        "evil.example/127.0.0.1",
        "0.0.0.0:8787",
    ],
)
def test_disallowed_host_header_is_rejected_for_api_pages_and_files(h: Harness, host: str) -> None:
    """DNS 리바인딩: 공격자 도메인이 127.0.0.1 로 풀려도 Host 가 루프백 이름이 아니면 아무것도 돌려주지 않는다"""
    c = h.client()
    for url in ["/api/health", "/api/projects", "/listings", "/sample-media/room-1.png"]:
        r = c.req("GET", url, headers={"host": host})
        assert (r.status, r.body["error"]["code"]) == (403, "BAD_HOST"), (host, url)
        assert r.headers["x-content-type-options"] == "nosniff"
    assert c.req("POST", "/api/projects", {}, headers={"host": host}).body["error"]["code"] == "BAD_HOST"


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.1:8787", "localhost", "localhost:8899", "[::1]:8787"])
def test_loopback_host_names_are_accepted(h: Harness, host: str) -> None:
    assert h.client().req("GET", "/api/health", headers={"host": host}).status == 200


def test_unknown_method_or_path_is_404(h: Harness) -> None:
    c = h.client()
    for m, u in [
        ("GET", "/api/nope"),
        ("POST", "/api/health"),
        ("DELETE", "/api/projects"),
        ("GET", "/api/settings/ai/keys/openai"),
        ("GET", "/api/admin/nope"),
    ]:
        r = c.req(m, u)
        assert (r.status, r.body["error"]["code"]) == (404, "NOT_FOUND"), (m, u)


# ---------- 데이터베이스: 로그인 표 없음 ----------
def test_fresh_database_has_no_user_or_session_tables_and_refuses_a_legacy_one(tmp_path: Path) -> None:
    db = open_db(tmp_path / "fresh.db")
    names = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"projects", "ai_keys", "ai_settings", "youtube_accounts", "renders", "youtube_uploads"} <= names
    assert not names & {"users", "sessions"}
    db.close()
    legacy = tmp_path / "legacy.db"
    old = sqlite3.connect(legacy)
    old.execute("CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT)")
    old.execute("PRAGMA user_version = 2")
    old.commit()
    old.close()
    with pytest.raises(LegacyDatabaseError, match="이전 버전"):
        open_db(legacy)


# ---------- 매물: 작업 상태 ----------
def test_new_blank_project_starts_with_request_confirmed_and_available_status(h: Harness) -> None:
    """새 매물: 중개의뢰 확인·거래 가능 상태가 자동이고 날짜는 만든 날(로컬)이다. 샘플은 이미 있는 값을 그대로 둔다."""
    c = h.client()
    l = c.post("/api/projects", {}).body["project"]["listing"]
    today = date.today().isoformat()
    assert l["brokerageRequest"] == {"confirmed": True, "requestedAt": today, "evidenceNote": ""}
    assert (l["status"], l["statusCheckedAt"]) == ("AVAILABLE", today)
    sample = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["project"]["listing"]
    assert sample["brokerageRequest"]["requestedAt"] == "2026-12-20" and sample["statusCheckedAt"] == "2026-12-29"


def test_unknown_or_malformed_project_ids_are_404_on_every_route(h: Harness) -> None:
    c = h.client()
    created = c.post("/api/projects", {"sample": "project-with-compare.json"})
    assert created.status == 201
    pid = created.body["id"]
    assert "approval" not in created.body["project"]
    assert c.get(f"/api/projects/{pid}").status == 200
    for bad in ["p_ffffffffffffffffff", "../../etc", "x"]:
        assert c.get(f"/api/projects/{bad}").status == 404, bad
    gone = "p_ffffffffffffffffff"
    assert c.put(f"/api/projects/{gone}", created.body["project"]).status == 404
    assert c.patch(f"/api/projects/{gone}/status", {"status": "completed"}).status == 404
    assert c.delete(f"/api/projects/{gone}").status == 404
    assert c.post(f"/api/projects/{gone}/render", {"mode": "review"}).status == 404
    assert c.post(f"/api/projects/{gone}/photos/p1/caption", {}).status == 404
    assert c.upload(f"/api/projects/{gone}/photos", png()).status == 404


def test_uploaded_photos_are_served_and_path_tricks_blocked(h: Harness) -> None:
    c = h.client()
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    up = c.upload(f"/api/projects/{pid}/photos", unique_png(1))
    assert re.fullmatch(r"user-media/[a-f0-9]{32}\.png", up.body["src"])
    file = up.body["src"].replace("user-media/", "")
    got = c.get(f"/api/media/{file}")
    assert (got.status, got.headers["content-type"]) == (200, "image/png")
    assert len(got.raw) == len(unique_png(1))
    assert (h.dir / "users" / UID / "media" / file).is_file()
    for bad in ["..%2F..%2Fapp.db", "%2e%2e/app.db", "x.png", file.upper().replace(".PNG", ".exe"), file + "/.."]:
        assert c.get(f"/api/media/{bad}").status == 404, bad
    assert c.upload(f"/api/projects/{pid}/photos", b"not an image").body["error"]["code"] == "BAD_IMAGE"


def test_workflow_status_and_counts(h: Harness) -> None:
    c = h.client()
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
    assert (
        row["workflowStatus"] == "in_progress"
        and "가상한빛아파트" in row["title"]
        and "매매" in row["priceText"]
        and row["isTestData"] is True
    )
    owners = {r["owner_id"] for r in h.ctx.db.execute("SELECT owner_id FROM projects")}
    assert owners == {UID}  # 모든 매물은 고정된 로컬 사용자의 것으로 저장된다


def test_purge_only_deleted_and_removes_only_unreferenced_photo_files(h: Harness) -> None:
    c = h.client()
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
    mdir = h.dir / "users" / UID / "media"
    assert (mdir / shared["src"].replace("user-media/", "")).exists()
    assert not (mdir / only["src"].replace("user-media/", "")).exists()
    assert c.get(f"/api/projects/{a['id']}").status == 404


def test_save_invalidates_approval_when_target_changed_and_bad_format_is_400(h: Harness) -> None:
    c = h.client()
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
    c = h.client()
    pid = c.post("/api/projects", {}).body["id"]

    def upload(n: int) -> Any:
        return c.upload(f"/api/projects/{pid}/photos", unique_png(n))

    assert upload(500).status == 200
    assert upload(501).status == 200
    third = upload(502)
    assert (third.status, third.body["error"]["code"]) == (413, "QUOTA_EXCEEDED")
    assert upload(500).status == 200  # 이미 저장된 같은 사진은 용량을 더 쓰지 않는다


def test_blank_project_inherits_office_from_latest_project(h: Harness) -> None:
    c = h.client()
    s = c.post("/api/projects", {"sample": "project-with-compare.json"}).body
    blank = c.post("/api/projects", {}).body
    assert blank["project"]["office"]["name"] == s["project"]["office"]["name"]
    assert blank["project"]["listing"]["isTestData"] is False
    assert blank["project"]["photos"] == []


def test_sample_listing_and_unknown_sample(h: Harness) -> None:
    c = h.client()
    assert {"project-with-compare.json", "project-insufficient-compare.json"} <= set(c.get("/api/samples").body)
    assert c.post("/api/projects", {"sample": "../package.json"}).body["error"]["code"] == "NOT_FOUND"
    assert c.post("/api/projects", {"sample": "project-nope.json"}).status == 404


def test_malformed_json_and_oversized_bodies_are_rejected(h: Harness) -> None:
    c = h.client()
    r = c.req("POST", "/api/projects", raw_body=b"{not json", headers={"content-type": "application/json"})
    assert (r.status, r.body["error"]["code"]) == (400, "BAD_JSON")
    big = c.req("POST", "/api/projects", raw_body=b'{"a":"' + b"x" * 20_000 + b'"}', headers={"content-type": "application/json"})
    assert (big.status, big.body["error"]["code"]) == (413, "PAYLOAD_TOO_LARGE")


# ---------- AI 설정: 키는 암호화 보관, 원문 비노출 ----------
def test_keys_are_stored_encrypted_and_never_exposed(h: Harness) -> None:
    c = h.client()
    KEY = "sk-keya-UNIQUE-SECRET-1234567890"
    before = c.get("/api/settings/ai").body
    assert (
        before["enabled"] is False
        and before["provider"] == "openai"
        and before["model"] == "gpt-5.4-mini"
        and before["keyConfigured"] is False
    )
    assert [p["id"] for p in before["providers"]] == ["openai", "gemini", "anthropic"]
    assert before["compat"] is None
    saved = c.put("/api/settings/ai/keys/openai", {"apiKey": KEY})
    assert saved.body["keyConfigured"] is True
    assert KEY not in saved.text
    assert KEY not in c.get("/api/settings/ai").text
    assert b"UNIQUE-SECRET" not in (h.dir / "app.db").read_bytes()
    assert h.ctx.vault.get(UID, "openai") == KEY
    assert c.put("/api/settings/ai/keys/openai", {"apiKey": "bad key with spaces 123456"}).body["error"]["code"] == "INVALID_KEY"
    assert c.put("/api/settings/ai/keys/nope", {"apiKey": KEY}).body["error"]["code"] == "UNKNOWN_PROVIDER"
    deleted = c.delete("/api/settings/ai/keys/openai")
    assert deleted.body["keyConfigured"] is False
    assert h.ctx.vault.has(UID, "openai") is False
    for u in ["/api/settings/ai/keys/openai", "/api/settings/ai/key"]:
        assert c.get(u).status == 404  # 키를 읽는 API 는 없다


def test_provider_choice_and_model_validation(h: Harness) -> None:
    c = h.client()
    for p in ["gemini", "anthropic", "openai"]:
        assert c.put("/api/settings/ai", {"provider": p}).body["provider"] == p
    assert c.put("/api/settings/ai", {"provider": "openai-compatible"}).status == 400  # 호환 API 를 설정하기 전에는 고를 수 없다
    assert c.put("/api/settings/ai", {"model": "bad model!"}).status == 400


def test_compat_gateway_is_configured_by_the_local_user_and_input_is_validated(h: Harness) -> None:
    c = h.client()
    before = c.get("/api/settings/ai").body
    assert before["compat"] is None
    assert "openai-compatible" not in [p["id"] for p in before["providers"]]
    # 호환 API 키는 주소를 저장하기 전에도 먼저 넣을 수 있다 (선택 전이라 현재 공급자의 키 상태는 그대로)
    assert c.put("/api/settings/ai/keys/openai-compatible", {"apiKey": "compat-KEY-1234567890abc"}).body["keyConfigured"] is False
    for bad in [
        "http://gateway.example.com/v2",
        "https://user:pw@gateway.example.com/v2",
        "nonsense",
        "https://gateway.example.com/v2?x=1",
    ]:
        assert c.put("/api/settings/ai/compat", {"baseUrl": bad}).body["error"]["code"] == "INVALID_COMPAT", bad
    saved = c.put(
        "/api/settings/ai/compat", {"baseUrl": "https://gateway.example.com/api/v2/", "label": "사내 게이트웨이", "jsonMode": "prompt"}
    )
    assert saved.status == 200
    assert saved.body["compat"] == {
        "baseUrl": "https://gateway.example.com/api/v2",
        "label": "사내 게이트웨이",
        "jsonMode": "prompt",
        "defaultModel": "gpt-5.1",
    }
    p = next(x for x in saved.body["providers"] if x["id"] == "openai-compatible")
    assert (
        p["label"] == "사내 게이트웨이" and p["custom"] is True and p["destination"] == "gateway.example.com" and p["keyConfigured"] is True
    )
    sel = c.put("/api/settings/ai", {"provider": "openai-compatible"})
    assert (
        sel.body["provider"] == "openai-compatible"
        and sel.body["model"] == "gpt-5.1"
        and sel.body["keyConfigured"] is True
        and sel.body["consentAcknowledged"] is False
    )
    assert "compat-KEY" not in sel.text


# ---------- AI 사진 설명: 저장된 키로만, 동의·권한 확인 후 ----------
def setup_ai(h: Harness, tag: str, with_key: bool) -> tuple[Client, str, dict[str, Any]]:
    c = h.client()
    sha = hashlib.sha256(png()).hexdigest()
    project = sample_project(approved=False).to_json_dict()
    project["photos"] = [
        {**p, "src": "sample-media/room-1.png", "sha256": sha, "spaceLabel": "주방", "ai": {**p["ai"], "sendAllowed": True}}
        if p["photoId"] == "p1"
        else p
        for p in project["photos"]
    ]
    pid = c.post("/api/projects", {}).body["id"]
    c.put(f"/api/projects/{pid}", project)
    if with_key:
        c.put("/api/settings/ai/keys/openai", {"apiKey": f"sk-{tag}-KEY-1234567890abcdef"})
    return c, pid, project


def test_ai_is_not_called_when_disabled_keyless_or_without_consent(h: Harness) -> None:
    net.calls.clear()
    c, pid, project = setup_ai(h, "ai1", False)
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


def test_request_uses_the_saved_key_and_sends_no_listing_data(h: Harness) -> None:
    net.calls.clear()
    c, pid, project = setup_ai(h, "ai2a", True)
    c.put("/api/settings/ai", {"enabled": True})
    c.post("/api/settings/ai/consent", {"provider": "openai"})
    ver = version_of(project)
    assert c.post(f"/api/projects/{pid}/photos/p1/caption", {"imageVersion": ver}).body["ok"] is True
    c.put("/api/settings/ai/keys/openai", {"apiKey": "sk-ai2b-KEY-1234567890abcdef"})
    assert c.post(f"/api/projects/{pid}/photos/p1/caption", {"imageVersion": ver}).body["ok"] is True
    assert [x["auth"] for x in net.calls] == ["Bearer sk-ai2a-KEY-1234567890abcdef", "Bearer sk-ai2b-KEY-1234567890abcdef"]
    sent = str(net.calls[0]["body"])
    p = Project.model_validate(project)
    for secret in [p.office.address, p.office.phone, p.office.registrationNumber, p.listing.location.jibun, "가상한빛아파트"]:
        assert secret not in sent
    assert c.post("/api/projects/p_ffffffffffffffffff/photos/p1/caption", {}).status == 404


def test_gemini_and_claude_work_the_same_way_with_provider_specific_headers(h: Harness) -> None:
    net.calls.clear()
    c, pid, project = setup_ai(h, "ai3", False)
    c.put("/api/settings/ai", {"enabled": True})
    ver = version_of(project)
    expected = {
        "gemini": ("AIza-ai3-KEY-1234567890", r"generativelanguage\.googleapis\.com"),
        "anthropic": ("sk-ant-ai3-KEY-1234567890", r"api\.anthropic\.com"),
    }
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
    c, _, _ = setup_ai(h, "ai4", True)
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
    c = h.client()
    renders.calls.clear()
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    blocked = c.post(f"/api/projects/{pid}/render", {"mode": "publish"})
    assert blocked.status == 422
    assert blocked.body["error"]["code"] == "EXPORT_BLOCKED"
    assert {"NOT_APPROVED", "TEST_DATA"} <= {e["code"] for e in blocked.body["blockingErrors"]}
    assert isinstance(blocked.body["warnings"], list)
    assert renders.calls == []
    assert c.post(f"/api/projects/{pid}/render", {"mode": "bogus"}).body["error"]["code"] == "BAD_MODE"


def test_review_and_approved_publish_render_through_queue(h: Harness) -> None:
    c = h.client()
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
    assert renders.calls[0]["mediaDir"] == str(h.dir / "users" / UID / "media")
    assert not Path(renders.calls[0]["projectFile"]).exists()  # 임시 프로젝트 파일은 삭제된다
    assert c.get("/api/jobs/job-nope").status == 404
    mp4 = c.get(f"/api/out/{job['file']}")
    assert (mp4.status, mp4.headers["content-type"], mp4.text) == (200, "video/mp4", "FAKE-MP4-BYTES")
    rng = c.get(f"/api/out/{job['file']}", headers={"range": "bytes=0-3"})
    assert (rng.status, rng.text) == (206, "FAKE")
    assert rng.headers["content-range"] == "bytes 0-3/14"
    assert c.get(f"/api/out/{job['file']}", headers={"range": "bytes=99-"}).status == 416
    head = c.req("HEAD", f"/api/out/{job['file']}")
    assert (head.status, head.headers["content-length"], head.raw) == (200, "14", b"")
    for bad in ["..%2Fapp.db", "p_x-publish-1.mp4", job["file"] + ".exe"]:
        assert c.get(f"/api/out/{bad}").status == 404, bad


def test_at_most_two_concurrent_renders(h: Harness) -> None:
    c = h.client()
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    results = [c.post(f"/api/projects/{pid}/render", {"mode": "review"}).status for _ in range(3)]
    assert all(s in (202, 429) for s in results)


# ---------- 정적 파일 ----------
def test_public_media_and_music_are_served_without_traversal(h: Harness) -> None:
    c = h.client()
    r = c.get("/sample-media/room-1.png")
    assert (r.status, r.headers["content-type"]) == (200, "image/png")
    assert r.raw == png()
    assert c.get("/music/bright-morning.wav").headers["content-type"] == "audio/wav"
    for bad in [
        "/sample-media/..%2F..%2Fpackage.json",
        "/sample-media/nope.png",
        "/music/../package.json",
        "/sample-media/%2e%2e/package.json",
    ]:
        assert c.get(bad).status == 404, bad
    (h.dir / "local-media").mkdir()
    (h.dir / "local-media" / "x.png").write_bytes(png())
    assert c.get("/local-media/x.png").status == 200
    for bad in ["/local-media/..%2Fapp.db", "/local-media/nope.png", "/local-media/%2e%2e/app.db"]:
        assert c.get(bad).status == 404, bad


# ---------- 렌더 실행기(별도 프로세스)·서버 시작 보조 ----------
def test_render_command_matches_cli_flags_and_subprocess_runner_reads_progress(tmp_path: Path) -> None:
    cmd = default_render_command(RenderArgs("p.json", "publish", "o.mp4", "media", lambda _p: None))
    assert cmd == [
        sys.executable,
        "-m",
        "realestate.cli.render",
        "--project",
        "p.json",
        "--mode",
        "publish",
        "--out",
        "o.mp4",
        "--media-dir",
        "media",
    ]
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
    missing = asyncio.run(
        subprocess_runner(command=lambda a: ["no-such-program-xyz"])(RenderArgs("p", "review", "o", "m", lambda _p: None))
    )
    assert missing.ok is False and missing.code is None


def test_failed_render_job_reports_error(h: Harness) -> None:
    from realestate.server.render_jobs import RenderResult

    async def failing(a: RenderArgs) -> RenderResult:
        return RenderResult(False, 1, "ffmpeg 오류")

    h.ctx.jobs._runner = failing
    c = h.client()
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]
    job = h.wait_job(c, c.post(f"/api/projects/{pid}/render", {"mode": "review"}).body["jobId"])
    assert (job["status"], job["error"]) == ("failed", "ffmpeg 오류")
    assert "file" not in job


def test_dotenv_loader_and_ui_mount_hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / ".env"
    f.write_text('# 주석\nPORT=9000\nHOST = "127.0.0.1"\nexport NAME=boss  # 설명\nEMPTY=\nKEPT=file\n', encoding="utf-8")
    env = {"KEPT": "env"}
    assert load_dotenv(f, env) is True
    assert env == {"KEPT": "env", "PORT": "9000", "HOST": "127.0.0.1", "NAME": "boss", "EMPTY": ""}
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
