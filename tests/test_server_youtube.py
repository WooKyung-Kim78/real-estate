"""YouTube 채널 연결·게시 테스트. TypeScript 판 server/youtube.test.ts 를 옮긴 것이다 (모의 Google API)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from realestate.lib.approval import create_approval
from realestate.lib.samples import sample_project
from realestate.server.ai.network import FetchInit
from realestate.server.db import open_db
from realestate.server.youtube import YOUTUBE_SCOPE, YoutubeConfig, YoutubeError, YoutubeService
from tests._server_app_helpers import Client, Harness, RenderLog

REFRESH = "rt-SECRET-refresh-token-value"
DEV_REDIRECT = "http://127.0.0.1:5273/api/youtube/callback"


@dataclass
class Google:
    calls: list[dict[str, Any]] = field(default_factory=list)
    fail_upload: str = "none"
    refresh_fails: bool = False

    def find(self, pred: Any) -> dict[str, Any]:
        return next(g for g in self.calls if pred(g))


google = Google()


async def google_fetch(url: str, init: FetchInit) -> httpx.Response:
    raw = init.body
    body: Any = None
    if raw is not None:
        text = raw.decode("utf-8")
        import json

        body = json.loads(text) if text.startswith("{") else {k: v[0] for k, v in parse_qs(text).items()}
    is_upload_put = url.startswith("https://upload.googleapis.com/upload/session/")
    google.calls.append({"url": url, "method": init.method, "auth": init.headers.get("authorization"), "body": None if is_upload_put else body, "bytes": len(raw) if is_upload_put and raw else None})
    if url.startswith("https://oauth2.googleapis.com/token"):
        if body["grant_type"] == "refresh_token":
            return httpx.Response(400, json={"error": "invalid_grant"}) if google.refresh_fails else httpx.Response(200, json={"access_token": "at-refreshed", "expires_in": 3600})
        return httpx.Response(200, json={"access_token": "at-first", "refresh_token": REFRESH, "scope": YOUTUBE_SCOPE, "expires_in": 3600})
    if url.startswith("https://oauth2.googleapis.com/revoke"):
        return httpx.Response(200, json={})
    if "/channels?" in url:
        return httpx.Response(200, json={"items": [{"id": "UC-test-1", "snippet": {"title": "테스트 부동산 채널"}}]})
    if "uploadType=resumable" in url:
        if google.fail_upload == "quota":
            return httpx.Response(403, json={"error": {"code": 403, "message": "RAW-GOOGLE-TEXT", "errors": [{"reason": "quotaExceeded"}]}})
        return httpx.Response(200, json={}, headers={"location": "https://upload.googleapis.com/upload/session/1"})
    if is_upload_put:
        return httpx.Response(200, json={"id": "abcDEF12345"})
    if "/videos?part=status&id=" in url:
        return httpx.Response(200, json={"items": [{"status": {"privacyStatus": "public", "embeddable": True, "selfDeclaredMadeForKids": False}}]})
    if "/videos?part=status" in url:
        return httpx.Response(200, json={})
    if "/videos?id=" in url and init.method == "DELETE":
        return httpx.Response(204)
    return httpx.Response(404, json={})


ENV = {
    "GOOGLE_CLIENT_ID": "client-id.apps.googleusercontent.com",
    "GOOGLE_CLIENT_SECRET": "client-secret-value",
    "GOOGLE_REDIRECT_URI": DEV_REDIRECT,
}


@pytest.fixture
def h() -> Iterator[Harness]:
    with Harness("yt-test-", env=ENV, run_render=RenderLog(), youtube_fetch=google_fetch) as harness:
        yield harness


def new_user(h: Harness) -> Client:
    return h.client()


# Google 이 사용자를 돌려보내는 최상위 탐색(다른 사이트에서 온 이동, 쿠키·세션 없음)
GOOGLE_RETURN = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}


def connect(c: Client) -> None:
    """Google 동의 화면을 거친 것처럼 채널을 연결한다"""
    url = c.post("/api/youtube/connect").body["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    cb = c.req("GET", f"/api/youtube/callback?code=auth-code&state={state}", headers=GOOGLE_RETURN)
    assert cb.headers["location"] == "/#/settings?youtube=connected"


def approved_project() -> dict[str, Any]:
    draft = sample_project(approved=False)
    d = draft.to_json_dict()
    d["approval"] = create_approval(draft, draft.office.brokerName).model_dump(mode="json")
    return d


def project_with_publish_render(h: Harness, c: Client, project: dict[str, Any] | None = None) -> str:
    pid = str(c.post("/api/projects", {}).body["id"])
    assert c.put(f"/api/projects/{pid}", project or approved_project()).status == 200
    job_id = c.post(f"/api/projects/{pid}/render", {"mode": "publish"}).body["jobId"]
    assert h.wait_job(c, job_id)["status"] == "done"
    return pid


def codes(s: dict[str, Any]) -> list[str]:
    return [b["code"] for b in s["publishable"]["blockers"]]


# ---------- YouTube 채널 연결 ----------
def test_without_google_client_connect_cannot_start() -> None:
    svc = YoutubeService(open_db(":memory:"), "k" * 40, google_fetch, None, DEV_REDIRECT)
    st = svc.status("local")
    assert st["configured"] is False and st["connected"] is False
    with pytest.raises(YoutubeError, match="GOOGLE_CLIENT_ID"):
        svc.begin_connect("local")


def _state(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


def test_oauth_state_is_random_single_use_and_expires() -> None:
    now = [datetime(2027, 1, 1, tzinfo=UTC)]
    svc = YoutubeService(
        open_db(":memory:"), "k" * 40, google_fetch, YoutubeConfig("id", "secret", DEV_REDIRECT), DEV_REDIRECT, None, lambda: now[0]
    )

    def complete(state: str) -> str:
        try:
            asyncio.run(svc.complete_connect("local", state, "auth-code"))
        except YoutubeError as e:
            return e.code
        return "ok"

    states = [_state(svc.begin_connect("local")["url"]) for _ in range(20)]
    assert len(set(states)) == 20 and all(len(s) >= 40 for s in states)  # 추측할 수 없는 무작위 값 (256 비트)
    assert complete("guessed-state") == "BAD_STATE"
    assert complete(states[0]) == "ok"
    assert complete(states[0]) == "BAD_STATE"  # 한 번만 쓸 수 있다
    now[0] += timedelta(minutes=11)
    assert complete(states[1]) == "BAD_STATE"  # 10분이 지나면 만료
    fresh = _state(svc.begin_connect("local")["url"])
    now[0] += timedelta(minutes=9)
    assert complete(fresh) == "ok"


def test_callback_needs_no_session_and_state_is_pkce_bound_single_use_and_tokens_stay_hidden(h: Harness) -> None:
    google.calls.clear()
    c = new_user(h)
    url = c.post("/api/youtube/connect").body["url"]
    q = parse_qs(urlsplit(url).query)
    assert q["scope"] == [YOUTUBE_SCOPE]
    assert q["code_challenge_method"] == ["S256"]
    assert q["access_type"] == ["offline"]
    state = q["state"][0]

    # 쿠키 없이, 다른 사이트(Google)에서 이동해 온 요청도 완료된다. 잘못된 state 는 거부된다.
    assert "youtube=error" in c.req("GET", "/api/youtube/callback?code=x&state=bad-state", headers=GOOGLE_RETURN).headers["location"]
    ok = c.req("GET", f"/api/youtube/callback?code=auth-code&state={state}", headers=GOOGLE_RETURN)
    assert ok.status == 302 and ok.headers["location"] == "/#/settings?youtube=connected"
    assert "set-cookie" not in ok.headers
    assert "youtube=error" in c.req("GET", f"/api/youtube/callback?code=auth-code&state={state}", headers=GOOGLE_RETURN).headers["location"]  # 재사용 불가

    exchange = google.find(lambda g: g["url"].startswith("https://oauth2.googleapis.com/token"))
    assert exchange["body"]["grant_type"] == "authorization_code" and exchange["body"]["code"] == "auth-code"
    assert exchange["body"]["code_verifier"]

    st = c.get("/api/youtube/status")
    assert st.body["configured"] is True and st.body["connected"] is True and st.body["channel"] == {"id": "UC-test-1", "title": "테스트 부동산 채널"}
    assert REFRESH not in st.text and "client-secret-value" not in st.text
    stored = "".join(r["refresh_enc"] for r in h.ctx.db.execute("SELECT refresh_enc FROM youtube_accounts").fetchall())
    assert REFRESH not in stored
    assert h.ctx.db.execute("SELECT user_id FROM youtube_accounts").fetchone()["user_id"] == "local"


def test_callback_without_code_or_with_error_redirects_with_reason(h: Harness) -> None:
    c = new_user(h)
    for q in ["", "?error=access_denied&state=x", "?code=x"]:
        loc = c.req("GET", f"/api/youtube/callback{q}", headers=GOOGLE_RETURN).headers["location"]
        assert loc.startswith("/#/settings?youtube=error&reason=")


def test_disconnect_clears_connection_and_asks_google_to_revoke(h: Harness) -> None:
    google.calls.clear()
    c = new_user(h)
    connect(c)
    assert c.post("/api/youtube/disconnect").status == 200
    assert c.get("/api/youtube/status").body["connected"] is False
    assert any(g["url"].startswith("https://oauth2.googleapis.com/revoke") for g in google.calls)


# ---------- YouTube 업로드 게이트 ----------
def test_unconnected_unapproved_or_unrendered_cannot_upload_and_reasons_are_given(h: Harness) -> None:
    c = new_user(h)
    pid = c.post("/api/projects", {"sample": "project-with-compare.json"}).body["id"]  # 테스트 데이터·미승인
    s = c.get(f"/api/projects/{pid}/youtube").body
    assert s["publishable"]["ok"] is False
    assert {"NOT_CONNECTED", "EXPORT_BLOCKED", "NO_RENDER"} <= set(codes(s))
    up = c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True})
    assert up.status == 422
    assert up.body["error"]["code"] == "UPLOAD_BLOCKED"
    assert {b["code"] for b in up.body["blockers"]} >= {"NOT_CONNECTED"}
    assert c.post(f"/api/projects/{pid}/youtube/upload", {}).body["error"]["code"] == "CONFIRM_REQUIRED"


def test_uploads_approved_publish_render_privately_and_blocks_duplicates(h: Harness) -> None:
    google.calls.clear()
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    before = c.get(f"/api/projects/{pid}/youtube").body
    assert before["publishable"]["ok"] is True and before["publishable"]["blockers"] == []
    assert "아파트" in before["copy"]["title"]
    assert before["copy"]["description"].endswith("#Shorts")

    started = c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True})
    assert started.status == 202
    assert started.body["upload"]["status"] == "uploading"
    h.run(h.ctx.youtube.idle)

    after = c.get(f"/api/projects/{pid}/youtube").body
    u = after["uploads"][0]
    assert (u["status"], u["privacy"], u["videoId"], u["stale"]) == ("uploaded", "private", "abcDEF12345", False)
    assert u["watchUrl"] == "https://www.youtube.com/shorts/abcDEF12345"
    assert "ALREADY_UPLOADED" in codes(after)

    init = google.find(lambda g: "uploadType=resumable" in g["url"])
    assert init["body"]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    assert init["body"]["snippet"]["title"] == before["copy"]["title"]
    assert init["body"]["snippet"]["description"] == before["copy"]["description"]
    assert init["auth"] == "Bearer at-first"
    put = google.find(lambda g: g["method"] == "PUT" and g["url"].startswith("https://upload.googleapis.com"))
    assert put["bytes"] == len(b"FAKE-MP4-BYTES")

    assert c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True}).status == 422
    assert c.delete(f"/api/projects/{pid}/youtube/yt_nope").status == 404


def test_price_change_after_render_blocks_upload_and_marks_existing_video_stale(h: Harness) -> None:
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    assert c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True}).status == 202
    h.run(h.ctx.youtube.idle)

    cur = c.get(f"/api/projects/{pid}").body["project"]
    changed = {**cur, "listing": {**cur["listing"], "salePriceManwon": (cur["listing"].get("salePriceManwon") or 100000) + 1000}}
    saved = c.put(f"/api/projects/{pid}", changed)
    assert saved.body["approvalInvalidated"] is True

    s = c.get(f"/api/projects/{pid}/youtube").body
    assert s["publishable"]["ok"] is False
    assert {"EXPORT_BLOCKED", "STALE_RENDER"} <= set(codes(s))
    assert s["uploads"][0]["stale"] is True
    assert c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True}).status == 422


def test_contract_completed_blocks_upload_and_shows_attention_text(h: Harness) -> None:
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True})
    h.run(h.ctx.youtube.idle)
    cur = c.get(f"/api/projects/{pid}").body["project"]
    c.put(f"/api/projects/{pid}", {**cur, "listing": {**cur["listing"], "status": "CONTRACT_COMPLETED"}})
    s = c.get(f"/api/projects/{pid}/youtube").body
    assert "계약이 완료" in s["attention"]
    assert s["publishable"]["ok"] is False


def test_deleted_project_cannot_be_uploaded(h: Harness) -> None:
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    c.patch(f"/api/projects/{pid}/status", {"status": "deleted"})
    assert "PROJECT_DELETED" in codes(c.get(f"/api/projects/{pid}/youtube").body)


# ---------- YouTube 게시물 관리와 오류 ----------
def test_make_private_and_remove_and_live_video_blocks_permanent_delete(h: Harness) -> None:
    google.calls.clear()
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True})
    h.run(h.ctx.youtube.idle)
    uid = c.get(f"/api/projects/{pid}/youtube").body["uploads"][0]["id"]

    assert c.post(f"/api/projects/{pid}/youtube/{uid}/private").status == 200
    put = google.find(lambda g: g["method"] == "PUT" and "/videos?part=status" in g["url"])
    assert put["body"]["id"] == "abcDEF12345"
    assert put["body"]["status"]["privacyStatus"] == "private" and put["body"]["status"]["embeddable"] is True

    c.patch(f"/api/projects/{pid}/status", {"status": "deleted"})
    purge = c.delete(f"/api/projects/{pid}")
    assert (purge.status, purge.body["error"]["code"]) == (409, "YOUTUBE_LIVE")

    removed = c.delete(f"/api/projects/{pid}/youtube/{uid}")
    assert removed.body["upload"]["status"] == "removed"
    assert any(g["method"] == "DELETE" and "/videos?id=abcDEF12345" in g["url"] for g in google.calls)
    assert c.delete(f"/api/projects/{pid}").status == 200
    # 이미 삭제된 기록은 다시 지우거나 비공개로 바꿀 수 없다
    assert c.post(f"/api/projects/{pid}/youtube/{uid}/private").status == 404  # 매물이 영구 삭제됨


def test_quota_error_is_recorded_without_raw_google_text(h: Harness) -> None:
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    google.fail_upload = "quota"
    try:
        c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True})
        h.run(h.ctx.youtube.idle)
    finally:
        google.fail_upload = "none"
    s = c.get(f"/api/projects/{pid}/youtube").body
    assert s["uploads"][0]["status"] == "failed"
    assert "한도" in s["uploads"][0]["error"]
    assert "RAW-GOOGLE-TEXT" not in str(s)
    assert s["publishable"]["ok"] is True  # 실패한 시도는 다시 할 수 있다


def test_revoked_grant_is_recorded_and_connection_is_cleared_for_reconnect(h: Harness) -> None:
    c = new_user(h)
    connect(c)
    pid = project_with_publish_render(h, c)
    h.ctx.youtube._tokens.clear()  # 캐시된 액세스 토큰이 없도록 서비스를 새로 거치게 한다
    google.refresh_fails = True
    try:
        c.post(f"/api/projects/{pid}/youtube/upload", {"confirm": True})
        h.run(h.ctx.youtube.idle)
    finally:
        google.refresh_fails = False
    s = c.get(f"/api/projects/{pid}/youtube").body
    assert s["uploads"][0]["status"] == "failed"
    assert "다시 연결" in s["uploads"][0]["error"]
    assert s["status"]["connected"] is False


def test_interrupted_uploads_are_marked_failed_on_restart(h: Harness) -> None:
    db = open_db(":memory:")
    db.execute(
        "INSERT INTO youtube_uploads (id, user_id, project_id, file, status, title, versions_hash, created_at, updated_at) VALUES ('yt_1','local','p1','f.mp4','uploading','t','h','t','t')"
    )
    YoutubeService(db, "k" * 40, google_fetch, None, DEV_REDIRECT)
    row = db.execute("SELECT status, error FROM youtube_uploads WHERE id = 'yt_1'").fetchone()
    assert row["status"] == "failed" and re.search("재시작", row["error"])
