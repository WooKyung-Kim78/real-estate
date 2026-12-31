"""YouTube 게시(OAuth). 원칙:

- 승인된 매물의 "현재 승인 버전과 같은 게시용 렌더"만 올린다 (렌더 기록의 버전 해시 = 현재 해시).
- 항상 비공개(private)로 올린다. 공개 전환은 사용자가 YouTube Studio 에서 직접 한다.
- 제목·설명은 서버가 승인된 같은 데이터로 생성한다. 사용자 입력으로 바꿀 수 없다.
- 리프레시 토큰은 AES-256-GCM 으로 암호화해 저장하고 어떤 응답·로그에도 내보내지 않는다.

YoutubeService 는 프레임워크 비종속이다. 업로드를 시작하는 start_upload 는 실행 중인 asyncio 이벤트 루프 안에서 불러야 하며(백그라운드 작업을 만든다),
돌려주는 상태·업로드 기록은 API 응답과 같은 모양의 dict 다.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from realestate.lib.approval import compute_versions
from realestate.lib.export_guard import plan_render
from realestate.lib.hash import hash_of
from realestate.lib.jsutil import js_slice
from realestate.lib.schema import Project
from realestate.lib.youtube import generate_youtube_copy
from realestate.server.ai.network import FetchInit, FetchLike, error_code
from realestate.server.db import Db, now_iso
from realestate.server.vault import decrypt_secret, encrypt_secret

YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube"
SCOPE_NOTE = "이 앱은 영상 업로드, 비공개 전환, 삭제를 위해 ‘YouTube 계정 관리’ 권한(youtube)을 요청합니다. 다른 사람의 채널이나 구글 계정의 다른 정보에는 접근하지 않습니다."
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3/videos"
DESCRIPTION_MAX_BYTES = 5000
TITLE_MAX = 100
MAX_VIDEO_BYTES = 256 * 1024 * 1024
STATE_TTL_MS = 10 * 60_000
_LOCATION_RE = re.compile(r"^https://[\w.-]*googleapis\.com/", re.ASCII)
_VIDEO_ID_RE = re.compile(r"^[\w-]{6,20}\Z", re.ASCII)


@dataclass(frozen=True)
class YoutubeConfig:
    clientId: str
    clientSecret: str
    redirectUri: str


class YoutubeError(Exception):
    def __init__(self, code: str, message: str, status: int = 502, blockers: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.blockers = blockers


def read_youtube_config(env: Mapping[str, str | None], default_redirect: str) -> YoutubeConfig | None:
    client_id = (env.get("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (env.get("GOOGLE_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        return None
    redirect = (env.get("GOOGLE_REDIRECT_URI") or "").strip() or default_redirect
    return YoutubeConfig(client_id, client_secret, redirect)


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


@dataclass
class UploadCopy:
    title: str
    description: str
    bytes: int
    warnings: list[str] = field(default_factory=list)


def build_upload_copy(project: Project) -> UploadCopy:
    """업로드용 제목·설명. 승인된 데이터로 만든 초안에 Shorts 표시를 붙이고 YouTube 가 허용하지 않는 문자를 제거한다."""
    c = generate_youtube_copy(project)

    def clean(s: str) -> str:
        return re.sub(r"[<>]", "", s)

    title = js_slice(clean(c.title), 0, TITLE_MAX)
    description = f"{clean(c.description)}\n\n#Shorts"
    return UploadCopy(title, description, len(description.encode("utf-8")), list(c.warnings))


def versions_hash_of(project: Project) -> str:
    return hash_of(compute_versions(project.model_copy(update={"approval": None})))


@dataclass
class YoutubeFileContext:
    """매물의 파일 상태. deleted: 삭제 상태 여부, file_exists: 사용자의 결과물 폴더에 파일이 있는가, file_path: 업로드할 파일의 경로"""

    deleted: bool
    file_exists: Callable[[str], bool]
    file_path: Callable[[str], str | Path] | None = None


def _classify(status: int, body: Any) -> YoutubeError:
    """Google 오류 → 사용자 안내. 원문 메시지는 쓰지 않고 reason 코드만 본다."""
    err = body.get("error") if isinstance(body, dict) else None
    reason = ""
    if isinstance(err, dict):
        errs = err.get("errors")
        if isinstance(errs, list) and errs and isinstance(errs[0], dict) and errs[0].get("reason") is not None:
            reason = str(errs[0]["reason"])
    elif isinstance(err, str):
        reason = err
    if reason == "invalid_grant" or status == 401:
        return YoutubeError("TOKEN_REVOKED", "YouTube 연결이 만료되었거나 취소되었습니다. 설정에서 채널을 다시 연결하세요", 409)
    if reason in ("quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded", "rateLimitExceeded"):
        return YoutubeError("QUOTA", "YouTube 업로드 한도에 도달했습니다. 잠시 후 또는 내일 다시 시도하세요", 429)
    if reason in ("youtubeSignupRequired", "channelNotFound"):
        return YoutubeError("NO_CHANNEL", "이 Google 계정에 YouTube 채널이 없습니다", 409)
    if status == 404:
        return YoutubeError("NOT_FOUND", "YouTube 에서 대상을 찾을 수 없습니다", 404)
    tail = f" ({js_slice(reason, 0, 40)})" if reason else ""
    if status == 403:
        return YoutubeError("FORBIDDEN", f"YouTube 가 요청을 거부했습니다{tail}. 채널 권한이나 인증 상태를 확인하세요", 403)
    if 400 <= status < 500:
        return YoutubeError("REJECTED", f"YouTube 가 요청을 받아들이지 않았습니다{tail}", 422)
    return YoutubeError("YOUTUBE_ERROR", "YouTube 서버 오류입니다. 잠시 후 다시 시도하세요", 502)


def _json_or_none(res: Any) -> Any:
    try:
        return res.json()
    except ValueError:
        return None


class YoutubeService:
    def __init__(
        self,
        db: Db,
        secret: str,
        fetch: FetchLike,
        config: YoutubeConfig | None,
        default_redirect: str,
        log: Callable[[str], None] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._db = db
        self._secret = secret
        self._fetch = fetch
        self._config = config
        self._default_redirect = default_redirect
        self._log = log or (lambda _m: None)
        self._now = now or (lambda: datetime.now(UTC))
        self._pending_states: dict[str, dict[str, Any]] = {}
        self._tokens: dict[str, dict[str, Any]] = {}
        self._running: set[asyncio.Task[None]] = set()
        # 서버가 꺼지면서 중단된 업로드는 실패로 정리한다 (같은 파일을 다시 올릴 수 있게)
        db.execute(
            "UPDATE youtube_uploads SET status = 'failed', error = ?, updated_at = ? WHERE status = 'uploading'",
            ("서버가 재시작되어 업로드가 중단되었습니다. 다시 시도하세요", self._iso()),
        )

    def _iso(self) -> str:
        return now_iso(self._now())

    def _ms(self) -> int:
        return int(self._now().timestamp() * 1000)

    @property
    def configured(self) -> bool:
        return self._config is not None

    async def idle(self) -> None:
        """시험용: 진행 중인 백그라운드 업로드가 끝나기를 기다린다"""
        await asyncio.gather(*list(self._running), return_exceptions=True)

    # ---------- 연결 ----------
    def status(self, user_id: str) -> dict[str, Any]:
        a = self._db.execute(
            "SELECT channel_id, channel_title, connected_at FROM youtube_accounts WHERE user_id = ?", (user_id,)
        ).fetchone()
        out: dict[str, Any] = {"configured": self.configured, "connected": a is not None}
        if a:
            out["channel"] = {"id": a["channel_id"], "title": a["channel_title"]}
            out["connectedAt"] = a["connected_at"]
        out["redirectUri"] = self._config.redirectUri if self._config else self._default_redirect
        out["scopeNote"] = SCOPE_NOTE
        return out

    def begin_connect(self, user_id: str) -> dict[str, str]:
        cfg = self._config
        if cfg is None:
            raise YoutubeError(
                "NOT_CONFIGURED",
                "Google OAuth 클라이언트가 설정되지 않았습니다 (.env 의 GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET)",
                409,
            )
        now = self._ms()
        for k in [k for k, v in self._pending_states.items() if v["exp"] < now]:
            del self._pending_states[k]
        if len(self._pending_states) > 200:
            raise YoutubeError("BUSY", "잠시 후 다시 시도하세요", 429)
        state = _b64url(secrets.token_bytes(32))
        verifier = _b64url(secrets.token_bytes(48))
        self._pending_states[state] = {"userId": user_id, "verifier": verifier, "exp": now + STATE_TTL_MS}
        q = urlencode(
            {
                "client_id": cfg.clientId,
                "redirect_uri": cfg.redirectUri,
                "response_type": "code",
                "scope": YOUTUBE_SCOPE,
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "false",
                "state": state,
                "code_challenge": _b64url(hashlib.sha256(verifier.encode("utf-8")).digest()),
                "code_challenge_method": "S256",
            },
            quote_via=quote,
        )
        return {"url": f"{AUTH_URL}?{q}"}

    async def complete_connect(self, user_id: str, state: str, code: str) -> dict[str, str]:
        """Google 이 돌려보낸 code 를 교환하고 채널을 확인해 저장한다. state 는 시작한 사용자와 같아야 하며 한 번만 쓸 수 있다."""
        cfg = self._config
        if cfg is None:
            raise YoutubeError("NOT_CONFIGURED", "Google OAuth 가 설정되지 않았습니다", 409)
        p = self._pending_states.pop(state, None)
        if p is None or p["exp"] < self._ms() or p["userId"] != user_id:
            raise YoutubeError("BAD_STATE", "연결 요청이 만료되었거나 올바르지 않습니다. 다시 시도하세요", 400)

        tok = await self._token_request(
            {"grant_type": "authorization_code", "code": code, "code_verifier": p["verifier"], "redirect_uri": cfg.redirectUri}
        )
        if not tok.get("refresh_token"):
            raise YoutubeError(
                "NO_REFRESH_TOKEN",
                "Google 이 갱신 토큰을 주지 않았습니다. Google 계정의 ‘서드파티 앱 액세스’에서 이 앱을 제거한 뒤 다시 연결하세요",
                400,
            )
        if YOUTUBE_SCOPE not in str(tok.get("scope") or "").split(" "):
            raise YoutubeError("SCOPE_DENIED", "필요한 YouTube 권한이 허용되지 않았습니다. 동의 화면에서 권한을 모두 허용하세요", 400)

        ch = await self._call(
            f"{API}/channels?part=snippet&mine=true", headers={"authorization": f"Bearer {tok['access_token']}"}, timeout_ms=30_000
        )
        items = ch.get("items")
        item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else None
        if not item or not item.get("id"):
            raise YoutubeError("NO_CHANNEL", "이 Google 계정에 YouTube 채널이 없습니다. YouTube 에서 채널을 먼저 만드세요", 400)
        snippet = item.get("snippet")
        raw_title = str(snippet.get("title") or "") if isinstance(snippet, dict) else ""
        title = js_slice(raw_title, 0, 100) or "(이름 없음)"

        self._db.execute(
            "INSERT INTO youtube_accounts (user_id, channel_id, channel_title, refresh_enc, connected_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET channel_id = excluded.channel_id, channel_title = excluded.channel_title, "
            "refresh_enc = excluded.refresh_enc, connected_at = excluded.connected_at",
            (user_id, str(item["id"]), title, encrypt_secret(tok["refresh_token"], self._secret, f"{user_id}:youtube"), self._iso()),
        )
        self._cache_token(user_id, tok)
        self._log(f"[youtube] 채널 연결 user={user_id}")
        return {"channelTitle": title}

    async def disconnect(self, user_id: str) -> None:
        rt = self._refresh_token(user_id)
        self._db.execute("DELETE FROM youtube_accounts WHERE user_id = ?", (user_id,))
        self._tokens.pop(user_id, None)
        self._log(f"[youtube] 채널 연결 해제 user={user_id}")
        # Google 쪽 권한 취소는 실패해도 로컬 연결 해제를 막지 않는다
        if rt:
            try:
                await self._call(
                    REVOKE_URL,
                    method="POST",
                    headers={"content-type": "application/x-www-form-urlencoded"},
                    body=urlencode({"token": rt}).encode(),
                    timeout_ms=15_000,
                    raw_ok=True,
                )
            except Exception:  # noqa: BLE001, S110 - 무시
                pass

    def _refresh_token(self, user_id: str) -> str | None:
        r = self._db.execute("SELECT refresh_enc FROM youtube_accounts WHERE user_id = ?", (user_id,)).fetchone()
        return decrypt_secret(r["refresh_enc"], self._secret, f"{user_id}:youtube") if r else None

    def _cache_token(self, user_id: str, tok: Mapping[str, Any]) -> None:
        try:
            expires = float(tok.get("expires_in") or 3600)
        except (TypeError, ValueError):
            expires = 3600
        self._tokens[user_id] = {"token": tok["access_token"], "exp": self._ms() + max(0, expires - 60) * 1000}

    async def _access_token(self, user_id: str) -> str:
        cached = self._tokens.get(user_id)
        if cached and cached["exp"] > self._ms():
            return str(cached["token"])
        rt = self._refresh_token(user_id)
        if not rt:
            raise YoutubeError("NOT_CONNECTED", "YouTube 채널이 연결되어 있지 않습니다. 설정에서 다시 연결하세요", 409)
        try:
            tok = await self._token_request({"grant_type": "refresh_token", "refresh_token": rt})
            self._cache_token(user_id, tok)
            return str(tok["access_token"])
        except YoutubeError as e:
            if e.code == "TOKEN_REVOKED":
                self._db.execute("DELETE FROM youtube_accounts WHERE user_id = ?", (user_id,))
                self._tokens.pop(user_id, None)
            raise

    async def _token_request(self, params: dict[str, str]) -> dict[str, Any]:
        cfg = self._config
        assert cfg is not None
        body = urlencode({"client_id": cfg.clientId, "client_secret": cfg.clientSecret, **params}).encode()
        r = await self._call(
            TOKEN_URL, method="POST", headers={"content-type": "application/x-www-form-urlencoded"}, body=body, timeout_ms=30_000
        )
        if not r.get("access_token"):
            raise YoutubeError("YOUTUBE_ERROR", "Google 응답을 해석하지 못했습니다")
        return r

    async def _send(
        self, url: str, method: str, headers: dict[str, str], body: bytes | None, timeout_ms: float, network_message: Callable[[str], str]
    ) -> Any:
        """요청 1건. 시간 초과·연결 실패는 YoutubeError 로 바꾼다 (응답 객체를 돌려준다)."""
        cm = asyncio.timeout(timeout_ms / 1000)
        try:
            async with cm:
                return await self._fetch(url, FetchInit(method, headers, body))
        except Exception as e:  # noqa: BLE001 - 어떤 전송 실패든 사용자 안내 오류로 바꾼다
            if cm.expired():
                raise YoutubeError("TIMEOUT", "YouTube 응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요", 504) from None
            code = error_code(e) or ""
            raise YoutubeError("NETWORK", network_message(code), 502) from None

    async def _call(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout_ms: float,
        raw_ok: bool = False,
    ) -> dict[str, Any]:
        """JSON 호출 + 오류 분류. 응답 본문의 원문 메시지는 사용자에게 그대로 보여주지 않는다. raw_ok 이면 본문을 읽지 않는다."""

        def msg(code: str) -> str:
            tail = f" ({code[:40]})" if code else ""
            return f"네트워크 오류로 Google 에 연결하지 못했습니다{tail}. 사내망이면 AI_PAC_URL / AI_PROXY_URL 설정을 확인하세요"

        res = await self._send(url, method, headers or {}, body, timeout_ms, msg)
        if raw_ok:
            return {}
        parsed = _json_or_none(res)
        if res.is_success:
            return parsed if isinstance(parsed, dict) else {}
        raise _classify(res.status_code, parsed)

    # ---------- 매물별 상태 ----------
    def record_render(self, user_id: str, project_id: str, file: str, mode: str, project: Project) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO renders (file, user_id, project_id, mode, versions_hash, created_at) VALUES (?,?,?,?,?,?)",
            (file, user_id, project_id, mode, versions_hash_of(project), self._iso()),
        )

    def _rows(self, user_id: str, project_id: str) -> list[Any]:
        return self._db.execute(
            "SELECT * FROM youtube_uploads WHERE user_id = ? AND project_id = ? ORDER BY created_at DESC, rowid DESC", (user_id, project_id)
        ).fetchall()

    @staticmethod
    def _to_upload(r: Any, current_hash: str, status: str | None = None) -> dict[str, Any]:
        st = status or r["status"]
        out: dict[str, Any] = {"id": r["id"], "status": st, "privacy": "private"}
        if r["video_id"]:
            out["videoId"] = r["video_id"]
            out["watchUrl"] = f"https://www.youtube.com/shorts/{r['video_id']}"
        out["file"] = r["file"]
        out["title"] = r["title"]
        out["createdAt"] = r["created_at"]
        if r["error"]:
            out["error"] = r["error"]
        out["stale"] = st == "uploaded" and r["versions_hash"] != current_hash
        return out

    def has_live_uploads(self, user_id: str, project_id: str) -> bool:
        """영구 삭제 전 확인용: 아직 YouTube 에 남아 있는(삭제되지 않은) 게시물이 있는가"""
        return any(r["status"] in ("uploaded", "uploading") for r in self._rows(user_id, project_id))

    def project_state(self, user_id: str, project_id: str, project: Project, ctx: YoutubeFileContext) -> dict[str, Any]:
        """GET /api/projects/:id/youtube 의 응답: {status, uploads, publishable:{ok, blockers, file}, copy, attention}"""
        h = versions_hash_of(project)
        rows = self._rows(user_id, project_id)
        uploads = [self._to_upload(r, h) for r in rows]
        copy = build_upload_copy(project)
        status = self.status(user_id)
        blockers: list[dict[str, str]] = []

        def add(code: str, message: str) -> None:
            blockers.append({"code": code, "message": message})

        if not status["configured"]:
            add(
                "NOT_CONFIGURED",
                "Google OAuth 클라이언트가 설정되지 않았습니다. .env 에 GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET 을 적고 프로그램을 다시 시작하세요",
            )
        elif not status["connected"]:
            add("NOT_CONNECTED", "YouTube 채널이 연결되지 않았습니다. 설정에서 채널을 연결하세요")
        if ctx.deleted:
            add("PROJECT_DELETED", "삭제 상태의 매물은 게시할 수 없습니다")

        plan = plan_render(project, "publish", self._now())
        if not plan.allowed or plan.effectiveMode != "publish":
            add("EXPORT_BLOCKED", f"게시용 내보내기가 차단되어 있습니다: {plan.blockedReason or '검증 차단 사유를 해결하세요'}")

        renders = self._db.execute(
            "SELECT file, versions_hash FROM renders WHERE user_id = ? AND project_id = ? AND mode = 'publish' ORDER BY created_at DESC, rowid DESC",
            (user_id, project_id),
        ).fetchall()
        fresh = next((r for r in renders if r["versions_hash"] == h and ctx.file_exists(r["file"])), None)
        if fresh is None:
            if any(ctx.file_exists(r["file"]) for r in renders):
                add("STALE_RENDER", "게시용 MP4 를 만든 뒤 매물 정보·사진·비교 자료·조건이 바뀌었습니다. 게시용 MP4 를 다시 내보내세요")
            else:
                add("NO_RENDER", "게시용 MP4 가 없습니다. 먼저 ‘게시용 MP4 내보내기’를 실행하세요")
        if copy.warnings:
            add("COPY_WARNING", f"자동 생성 제목·설명에 금지 표현이 포함되어 올릴 수 없습니다: {copy.warnings[0]}")
        if copy.bytes > DESCRIPTION_MAX_BYTES:
            add(
                "DESCRIPTION_TOO_LONG",
                f"설명란이 YouTube 한도({DESCRIPTION_MAX_BYTES}바이트)를 넘습니다 ({copy.bytes}바이트). 필수 표시를 줄일 수 없으므로 비교 카드를 빼거나 정보를 줄이세요",
            )
        if any(r["status"] == "uploading" for r in rows):
            add("UPLOAD_IN_PROGRESS", "업로드가 진행 중입니다")
        if fresh is not None and any(r["status"] == "uploaded" and r["file"] == fresh["file"] for r in rows):
            add("ALREADY_UPLOADED", "이 게시용 영상은 이미 업로드했습니다. 내용을 바꾼 뒤 다시 내보내면 새로 올릴 수 있습니다")

        closed = project.listing.status in ("CONTRACT_COMPLETED", "REQUEST_WITHDRAWN")
        live = any(u["status"] == "uploaded" for u in uploads)
        attention = (
            f"이 매물은 {'계약이 완료' if project.listing.status == 'CONTRACT_COMPLETED' else '중개의뢰가 철회'}되었지만 YouTube 에 올린 영상이 남아 있습니다. "
            "담당 개업공인중개사가 기존 게시물을 수정·삭제할지 확인하세요."
            if closed and live
            else None
        )
        return {
            "status": status,
            "uploads": uploads,
            "publishable": {"ok": not blockers, "blockers": blockers, "file": fresh["file"] if fresh is not None else None},
            "copy": {
                "title": copy.title,
                "description": copy.description,
                "descriptionBytes": copy.bytes,
                "descriptionMaxBytes": DESCRIPTION_MAX_BYTES,
            },
            "attention": attention,
        }

    # ---------- 업로드 ----------
    def start_upload(self, user_id: str, project_id: str, project: Project, ctx: YoutubeFileContext) -> dict[str, Any]:
        """검증을 다시 통과한 경우에만 업로드 행을 만들고 백그라운드로 올린다 (실행 중인 이벤트 루프에서 호출).
        승인·렌더 상태는 요청 시점의 서버 데이터를 기준으로 한다."""
        if ctx.file_path is None:
            raise ValueError("file_path 가 필요합니다")
        st = self.project_state(user_id, project_id, project, ctx)
        pub = st["publishable"]
        if not pub["ok"] or not pub["file"]:
            blockers = pub["blockers"]
            raise YoutubeError("UPLOAD_BLOCKED", blockers[0]["message"] if blockers else "업로드할 수 없습니다", 422, blockers)
        file: str = pub["file"]
        id = f"yt_{secrets.token_hex(9)}"
        h = versions_hash_of(project)
        now = self._iso()
        self._db.execute(
            "INSERT INTO youtube_uploads (id, user_id, project_id, file, status, title, versions_hash, created_at, updated_at) VALUES (?,?,?,?, 'uploading', ?,?,?,?)",
            (id, user_id, project_id, file, st["copy"]["title"], h, now, now),
        )
        description = st["copy"]["description"]
        title = st["copy"]["title"]
        path = ctx.file_path(file)

        async def work() -> None:
            try:
                video_id = await self._upload_file(user_id, path, title, description)
                self._db.execute(
                    "UPDATE youtube_uploads SET status = 'uploaded', video_id = ?, error = NULL, updated_at = ? WHERE id = ?",
                    (video_id, self._iso(), id),
                )
                self._log(f"[youtube] 업로드 완료 user={user_id} project={project_id} video={video_id} privacy=private")
            except Exception as e:  # noqa: BLE001 - 어떤 실패든 업로드 행에 기록한다
                msg = e.message if isinstance(e, YoutubeError) else "업로드 중 오류가 발생했습니다"
                self._db.execute(
                    "UPDATE youtube_uploads SET status = 'failed', error = ?, updated_at = ? WHERE id = ?", (msg, self._iso(), id)
                )
                self._log(
                    f"[youtube] 업로드 실패 user={user_id} project={project_id} code={e.code if isinstance(e, YoutubeError) else 'UNKNOWN'}"
                )

        task = asyncio.get_running_loop().create_task(work())
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        row = next(r for r in self._rows(user_id, project_id) if r["id"] == id)
        return self._to_upload(row, h)

    async def _upload_file(self, user_id: str, file_path: str | Path, title: str, description: str) -> str:
        p = Path(file_path)
        size = p.stat().st_size
        if size <= 0 or size > MAX_VIDEO_BYTES:
            raise YoutubeError("BAD_FILE", "영상 파일 크기가 올바르지 않습니다", 422)
        token = await self._access_token(user_id)
        metadata = {
            "snippet": {"title": title, "description": description, "tags": ["Shorts"], "categoryId": "22", "defaultLanguage": "ko"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        }

        def net_msg(_code: str) -> str:
            return "네트워크 오류로 YouTube 에 연결하지 못했습니다"

        # 1) 재개 가능한 업로드 세션 시작
        init = await self._send(
            f"{UPLOAD_API}?uploadType=resumable&part=snippet,status",
            "POST",
            {
                "authorization": f"Bearer {token}",
                "content-type": "application/json; charset=UTF-8",
                "x-upload-content-length": str(size),
                "x-upload-content-type": "video/mp4",
            },
            json.dumps(metadata, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            30_000,
            net_msg,
        )
        if not init.is_success:
            raise _classify(init.status_code, _json_or_none(init))
        location = init.headers.get("location")
        if not location or not _LOCATION_RE.match(location):
            raise YoutubeError("YOUTUBE_ERROR", "YouTube 가 업로드 주소를 주지 않았습니다")

        # 2) 본문 전송 (결과 영상은 수십 MB 이하라 한 번에 보낸다)
        data = await asyncio.to_thread(p.read_bytes)
        up = await self._send(location, "PUT", {"content-type": "video/mp4", "content-length": str(len(data))}, data, 15 * 60_000, net_msg)
        body = _json_or_none(up)
        if not up.is_success:
            raise _classify(up.status_code, body)
        vid = body.get("id") if isinstance(body, dict) else None
        if not isinstance(vid, str) or not _VIDEO_ID_RE.match(vid):
            raise YoutubeError("YOUTUBE_ERROR", "YouTube 응답에 영상 ID 가 없습니다")
        return vid

    def _find_upload(self, user_id: str, project_id: str, upload_id: str) -> Any:
        r = next((x for x in self._rows(user_id, project_id) if x["id"] == upload_id), None)
        if r is None:
            raise YoutubeError("NOT_FOUND", "게시 기록을 찾을 수 없습니다", 404)
        return r

    async def make_private(self, user_id: str, project_id: str, upload_id: str, project: Project) -> dict[str, Any]:
        r = self._find_upload(user_id, project_id, upload_id)
        if r["status"] != "uploaded" or not r["video_id"]:
            raise YoutubeError("BAD_STATE", "업로드된 영상만 비공개로 되돌릴 수 있습니다", 409)
        token = await self._access_token(user_id)
        h = {"authorization": f"Bearer {token}"}
        # 일부만 보내면 status 의 다른 값이 초기화될 수 있어 현재 값을 읽은 뒤 공개 범위만 바꾼다
        cur = await self._call(f"{API}/videos?part=status&id={quote(r['video_id'], safe='-_.!~*()')}", headers=h, timeout_ms=30_000)
        items = cur.get("items")
        item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else None
        if item is None:
            self._db.execute("UPDATE youtube_uploads SET status = 'removed', updated_at = ? WHERE id = ?", (self._iso(), upload_id))
            raise YoutubeError("NOT_FOUND", "YouTube 에서 영상을 찾을 수 없습니다 (이미 삭제된 것으로 기록했습니다)", 404)
        cur_status = item.get("status") if isinstance(item.get("status"), dict) else {}
        await self._call(
            f"{API}/videos?part=status",
            method="PUT",
            headers={**h, "content-type": "application/json"},
            body=json.dumps(
                {"id": r["video_id"], "status": {**cur_status, "privacyStatus": "private"}}, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8"),
            timeout_ms=30_000,
        )
        self._log(f"[youtube] 비공개 전환 user={user_id} video={r['video_id']}")
        return self._to_upload(r, versions_hash_of(project))

    async def remove(self, user_id: str, project_id: str, upload_id: str, project: Project) -> dict[str, Any]:
        r = self._find_upload(user_id, project_id, upload_id)
        if r["status"] != "uploaded" or not r["video_id"]:
            raise YoutubeError("BAD_STATE", "업로드된 영상만 삭제할 수 있습니다", 409)
        token = await self._access_token(user_id)
        try:
            await self._call(
                f"{API}/videos?id={quote(r['video_id'], safe='-_.!~*()')}",
                method="DELETE",
                headers={"authorization": f"Bearer {token}"},
                timeout_ms=30_000,
            )
        except YoutubeError as e:
            # 이미 지워진 영상은 삭제된 것으로 정리한다
            if e.code != "NOT_FOUND":
                raise
        self._db.execute("UPDATE youtube_uploads SET status = 'removed', updated_at = ? WHERE id = ?", (self._iso(), upload_id))
        self._log(f"[youtube] 영상 삭제 user={user_id} video={r['video_id']}")
        return self._to_upload(r, versions_hash_of(project), status="removed")
