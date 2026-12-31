"""다중 사용자 API 서버 (FastAPI). TypeScript 판 server/app.ts 와 같은 경로·상태 코드·JSON 모양·오류 코드·한글 메시지를 제공한다.

아이디/비밀번호 로그인(쿠키 세션), 관리자 사용자 관리, 사용자별 AI 키(암호화 보관), 사용자별 매물·사진·결과물 격리, 작업 상태(저장/진행중/완료/삭제)를 다룬다.
서버는 외부 URL 을 조회·파싱하지 않고, AI 호출은 사용자가 명시적으로 요청·동의한 사진 1장 단위로만 한다.
라우트 핸들러는 얇은 포장일 뿐이고 실제 일은 프레임워크 비종속 서비스(server/context.py 의 AppContext 가 묶는다)가 한다:
ProjectStore·UserFiles(projects.py), YoutubeService(youtube.py), NarrationService(narration.py), RenderJobs(render_jobs.py), AiService(ai/service.py).
NiceGUI 화면은 app.state.ctx (AppContext) 의 서비스를 직접 불러 쓰면 된다.

공통 규칙
- 모든 응답에 보안 헤더. 오류 JSON: {"error": {"code", "message"}}. 상태 변경(POST/PUT/PATCH/DELETE) 요청은 헤더 X-Requested-With 가 필요하다(CSRF).
- 인증: 쿠키 sid. 없으면 401 UNAUTHENTICATED. 임시 비밀번호 상태면 /auth/me·logout·change-password 외에는 403 PASSWORD_CHANGE_REQUIRED.
- 남의 매물·작업·파일은 존재하지 않는 것처럼 404.

경로 표 (인증: - 없음 / 세션 = 로그인 필요 / 관리자)
  GET    /api/health                              -    {ok:true}
  POST   /api/auth/login                          -    {username,password} → {user} + 쿠키. 400 BAD_REQUEST, 401 INVALID_CREDENTIALS, 403 ACCOUNT_DISABLED, 429 RATE_LIMITED
  GET    /api/auth/me                             세션  {user}
  POST   /api/auth/logout                         세션  {ok:true} + 쿠키 삭제
  POST   /api/auth/change-password                세션  {currentPassword,newPassword} → {user}
  GET    /api/admin/users                         관리자 {users:[...]}
  POST   /api/admin/users                         관리자 {username,displayName,password,role} → 201 {user} (임시 비밀번호)
  PATCH  /api/admin/users/{id}                    관리자 {displayName?,role?,disabled?,password?} → {user}
  DELETE /api/admin/users/{id}                    관리자 사용자와 그 파일 삭제 → {ok:true}
  GET    /api/settings/ai                         세션  PublicAiSettings (관리자에게만 compat)
  PUT    /api/settings/ai                         세션  {enabled?,provider?,model?} → PublicAiSettings
  PUT    /api/settings/ai/keys/{provider}         세션  {apiKey} 암호화 저장 → PublicAiSettings (키는 어디에도 돌려주지 않음)
  DELETE /api/settings/ai/keys/{provider}         세션  키 삭제 → PublicAiSettings
  PUT    /api/settings/ai/compat                  관리자 OpenAI 호환 API {baseUrl,label?,jsonMode?,defaultModel?} → PublicAiSettings
  POST   /api/settings/ai/consent                 세션  {provider,kind?:'photo'|'text'} 외부 전송 확인 → PublicAiSettings
  POST   /api/settings/ai/test                    세션  연결 테스트(테스트 이미지 1장) → ConnectionState
  GET    /api/youtube/status                      세션  YoutubeStatus
  POST   /api/youtube/connect                     세션  {url} (Google 동의 화면 주소)
  POST   /api/youtube/disconnect                  세션  {ok:true}
  GET    /api/youtube/callback?code&state         세션  OAuth 콜백 → 302 {youtube_return_path}?youtube=connected | error&reason=...
  POST   /api/intake/analyze                      세션  {text} 매물 메모 → {preview, provider, model, analyzedAt} (저장 안 함)
  GET    /api/music                               세션  {tracks:[{id,label}]}
  GET    /api/narration/voices                    세션  {voices:[VoiceInfo], openaiConsent}
  POST   /api/narration/consent                   세션  {provider:'openai'} → {openaiConsent:true}
  GET    /api/samples                             세션  샘플 파일 이름 목록
  GET    /api/projects[?status=]                  세션  {projects:[ProjectSummary], counts}
  POST   /api/projects                            세션  {sample?|intake?} → 201 {id,project,workflowStatus,updatedAt}
  GET    /api/projects/{id}                       세션  {id,project,workflowStatus,updatedAt}
  PUT    /api/projects/{id}                       세션  프로젝트 JSON 저장 → {project,approvalInvalidated,summary}
  PATCH  /api/projects/{id}/status                세션  {status} → {summary}
  DELETE /api/projects/{id}                       세션  영구 삭제(삭제 상태만) → {ok:true}. 409 NOT_DELETED / YOUTUBE_LIVE
  POST   /api/projects/{id}/photos                세션  본문=이미지 바이트(JPG/PNG, 25MB) → {photoId,src,width?,height?,sha256}
  POST   /api/projects/{id}/photos/{photoId}/caption 세션 {imageVersion?} AI 자막 초안 → {ok,draft,request} | {ok:false,discarded,reason}
  POST   /api/projects/{id}/render                세션  {mode:'review'|'publish'} → 202 {jobId}. 422 EXPORT_BLOCKED(+blockingErrors,warnings), 429 TOO_MANY_JOBS
  POST   /api/projects/{id}/narration             세션  {voice} 장면별 음성 클립 생성·저장 → {narration,scenes}
  GET    /api/projects/{id}/youtube               세션  YoutubeProjectState (게시 가능 여부·사유·제목/설명)
  POST   /api/projects/{id}/youtube/upload        세션  {confirm:true} → 202 {upload}. 422 UPLOAD_BLOCKED(+blockers)
  POST   /api/projects/{id}/youtube/{uploadId}/private 세션 → {upload}
  DELETE /api/projects/{id}/youtube/{uploadId}    세션  YouTube 에서 영상 삭제 → {upload}
  GET    /api/jobs/{jobId}                        세션  {id,status,progress,mode,file?,error?}
  GET|HEAD /api/media/{name}                      세션  내 업로드 사진·음성 (Range 지원)
  GET|HEAD /api/out/{name}                        세션  내 렌더 결과 MP4 (Range 지원)
  GET|HEAD /sample-media/{name}, /music/{name}    -    저장소에 포함된 샘플 사진·배경 음악 (public/)
  GET|HEAD /local-media/{name}                    세션  data/local-media 의 개발용 파일 (업로드 사진은 /api/media 로만 제공)
그 밖의 /api/ 경로는 세션 확인 뒤 404 NOT_FOUND.

TypeScript 판과의 차이: 빌드된 화면(dist/app) 정적 제공은 없다(화면은 NiceGUI 가 같은 서버에 붙는다. main.run 의 mount_ui 참고).
"""

import asyncio
import re
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from starlette.responses import Response, StreamingResponse

from realestate.lib.app_types import SessionUser
from realestate.lib.export_guard import ExportBlockedError
from realestate.lib.jsutil import js_len, to_iso_string
from realestate.lib.media import media_mime
from realestate.lib.schema import MUSIC_FILE_PATTERN
from realestate.server.ai.http import url_host
from realestate.server.ai.openai_compat import validate_compat_input
from realestate.server.ai.service import GenerateResult, error_body
from realestate.server.auth import AuthError
from realestate.server.context import AppConfig, AppContext
from realestate.server.http import (
    HttpError,
    api_error,
    auth_error_response,
    clear_cookie,
    install_http,
    read_body,
    read_json,
    request_ip,
    require_admin,
    require_session_user,
    require_user,
    send,
    session_cookie,
    session_token,
)
from realestate.server.projects import MAX_PHOTO_BYTES, MAX_PROJECT_BYTES, ProjectRecord, js_string
from realestate.server.render_jobs import blocked_body
from realestate.server.vault import validate_api_key_input
from realestate.server.youtube import YoutubeError, YoutubeFileContext

_MUSIC_RE = re.compile(MUSIC_FILE_PATTERN)
_MUSIC_LABELS = {"bright-morning.wav": "밝은 아침 (내장 합성음)", "calm-evening.wav": "차분한 저녁 (내장 합성음)"}
_PUBLIC_PREFIXES = ("sample-media", "music", "local-media")
_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}
_CHUNK = 256 * 1024

UserDep = Annotated[SessionUser, Depends(require_user)]
SessionDep = Annotated[SessionUser, Depends(require_session_user)]
AdminDep = Annotated[SessionUser, Depends(require_admin)]


# ---------- 파일 제공 ----------
def _read_range(file: Path, start: int, end: int) -> Iterator[bytes]:
    with file.open("rb") as f:
        f.seek(start)
        left = end - start + 1
        while left > 0:
            chunk = f.read(min(_CHUNK, left))
            if not chunk:
                break
            left -= len(chunk)
            yield chunk


def serve_file(request: Request, file: Path, media_type: str, extra: dict[str, str] | None = None) -> Response:
    """파일 응답. Range(bytes=a-b) 요청은 206 으로, HEAD 는 본문 없이 헤더만 돌려준다."""
    size = file.stat().st_size
    extra = extra or {}
    head = request.method == "HEAD"
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", ""))
    if m and size > 0:
        a, b = m.group(1), m.group(2)
        start = max(0, size - int(b or 0)) if a == "" else int(a)
        end = size - 1 if a == "" or b == "" else min(int(b), size - 1)
        if start > end or start >= size:
            return Response(status_code=416, headers={"content-range": f"bytes */{size}"})
        headers = {
            "content-type": media_type,
            "content-length": str(end - start + 1),
            "content-range": f"bytes {start}-{end}/{size}",
            "accept-ranges": "bytes",
            **extra,
        }
        if head:
            return Response(status_code=206, headers=headers)
        return StreamingResponse(_read_range(file, start, end), status_code=206, headers=headers)
    headers = {"content-type": media_type, "content-length": str(size), "accept-ranges": "bytes", **extra}
    if head or size == 0:
        return Response(status_code=200, headers=headers)
    return StreamingResponse(_read_range(file, 0, size - 1), status_code=200, headers=headers)


def public_file(ctx: AppContext, rel: str) -> Path | None:
    """public/ 기준 상대 경로(sample-media/…, music/…, local-media/…)를 실제 파일로. 폴더 밖으로 나가는 경로나 없는 파일은 None (paths.resolve_media 와 같은 규칙)."""
    parts = rel.replace("\\", "/").lstrip("/").split("/")
    if len(parts) < 2 or parts[0] not in _PUBLIC_PREFIXES or any(p in ("", "..", ".") for p in parts) or "\0" in rel:
        return None
    candidates = [(ctx.data_dir, ctx.data_dir.joinpath(*parts))] if parts[0] == "local-media" else []
    candidates.append((ctx.assets_dir, ctx.assets_dir.joinpath(*parts)))
    for base, c in candidates:
        c = c.resolve()
        if c.is_relative_to(base.resolve()) and c.is_file():
            return c
    return None


def _draft_json(r: GenerateResult) -> dict[str, Any]:
    if not r.ok and r.discarded:
        return {"ok": False, "discarded": True, "reason": r.reason}
    assert r.draft is not None
    d = r.draft.model_dump(mode="json")
    if d.get("spaceLabel") is None:
        d.pop("spaceLabel", None)
    return {"ok": True, "draft": d, "request": r.request}


def _error_response(e: BaseException) -> Response:
    status, body = error_body(e)
    return send(status, body)


def _yt_error_response(e: YoutubeError) -> Response:
    return send(e.status, {"error": {"code": e.code, "message": e.message}, **({"blockers": e.blockers} if e.blockers else {})})


def create_app(cfg: AppConfig) -> FastAPI:
    """API 서버 앱을 만든다 (TypeScript 판 createApp). 서비스는 app.state.ctx(AppContext) 로 꺼낼 수 있다.

    설정 오류(운영에서 APP_ORIGIN·APP_SECRET 누락 등)는 여기서 ValueError / SecretConfigError 로 드러난다.
    """
    ctx = AppContext.create(cfg)
    log = ctx.log

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        purge = asyncio.create_task(ctx.purge_expired_sessions_loop())
        update_check = asyncio.create_task(ctx.updates.run_background())  # 주소가 없으면 바로 끝난다. 시작을 막지 않는다
        try:
            yield
        finally:
            purge.cancel()
            update_check.cancel()
            await asyncio.gather(purge, update_check, return_exceptions=True)
            await ctx.aclose()

    app = FastAPI(title="real-estate", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.ctx = ctx
    install_http(app, ctx.http_config, ctx.auth)

    def owned(pid: str, user: UserDep) -> ProjectRecord:
        """URL 의 매물 ID 가 내 매물인지 확인한다 (형식이 틀리거나 없거나 남의 것이면 같은 404)"""
        return ctx.store.require(user.id, pid)

    ProjDep = Annotated[ProjectRecord, Depends(owned)]

    # ---------- 상태 ----------
    @app.get("/api/health")
    async def health() -> Response:
        return send(200, {"ok": True})

    # ---------- 로그인 ----------
    @app.post("/api/auth/login")
    async def login(request: Request) -> Response:
        body = await read_json(request, 10_000)
        username, password = body.get("username"), body.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or js_len(username) > 64 or js_len(password) > 256:
            return api_error(400, "BAD_REQUEST", "아이디와 비밀번호를 입력하세요")
        ip = request_ip(request)
        try:
            user = await asyncio.to_thread(ctx.auth.authenticate, username, password, ip)
        except AuthError as e:
            log(f"[auth] 로그인 실패 code={e.code} ip={ip}")
            return auth_error_response(e)
        s = ctx.auth.create_session(user.id)
        log(f"[auth] 로그인 user={user.id}")
        return send(200, {"user": user.model_dump()}, {"set-cookie": session_cookie(s.token, s.expires_at, ctx.http_config)})

    @app.get("/api/auth/me")
    async def me(user: SessionDep) -> Response:
        return send(200, {"user": user.model_dump()})

    @app.post("/api/auth/logout")
    async def logout(request: Request, _: SessionDep) -> Response:
        ctx.auth.destroy_session(session_token(request))
        return send(200, {"ok": True}, {"set-cookie": clear_cookie(ctx.http_config)})

    @app.post("/api/auth/change-password")
    async def change_password(request: Request, user: SessionDep) -> Response:
        b = await read_json(request, 10_000)
        try:
            updated = await asyncio.to_thread(
                ctx.auth.change_password,
                user.id,
                js_string(b.get("currentPassword")),
                js_string(b.get("newPassword")),
                session_token(request),
            )
        except AuthError as e:
            return api_error(400 if e.status == 401 else e.status, e.code, e.message)
        return send(200, {"user": updated.model_dump()})

    # ---------- 관리자: 사용자 관리 ----------
    @app.get("/api/admin/users")
    async def admin_list(_: AdminDep) -> Response:
        return send(200, {"users": [u.model_dump(exclude_none=True) for u in ctx.auth.list_users()]})

    @app.post("/api/admin/users")
    async def admin_create(request: Request, user: AdminDep) -> Response:
        b = await read_json(request, 10_000)
        created = await asyncio.to_thread(
            ctx.auth.create_user,
            js_string(b.get("username")),
            js_string(b.get("displayName")),
            js_string(b.get("password")),
            "admin" if b.get("role") == "admin" else "user",
            True,
        )
        log(f"[admin] 사용자 생성 actor={user.id} target={created.id} role={created.role}")
        view = ctx.auth.admin_view(created.id)
        return send(201, {"user": view.model_dump(exclude_none=True) if view else None})

    @app.patch("/api/admin/users/{uid}")
    async def admin_update(uid: str, request: Request, user: AdminDep) -> Response:
        b = await read_json(request, 10_000)
        patch: dict[str, Any] = {}
        if isinstance(b.get("displayName"), str):
            patch["display_name"] = b["displayName"]
        if b.get("role") in ("admin", "user"):
            patch["role"] = b["role"]
        if isinstance(b.get("disabled"), bool):
            patch["disabled"] = b["disabled"]
        if isinstance(b.get("password"), str):
            patch["password"] = b["password"]
        updated = await asyncio.to_thread(lambda: ctx.auth.update_user(user.id, uid, **patch))
        log(
            f"[admin] 사용자 수정 actor={user.id} target={uid} fields={','.join(k if k != 'display_name' else 'displayName' for k in patch)}"
        )
        return send(200, {"user": updated.model_dump(exclude_none=True)})

    @app.delete("/api/admin/users/{uid}")
    async def admin_delete(uid: str, user: AdminDep) -> Response:
        ctx.auth.delete_user(user.id, uid)
        ctx.files.delete_user(uid)
        log(f"[admin] 사용자 삭제 actor={user.id} target={uid}")
        return send(200, {"ok": True})

    # ---------- AI 설정 (사용자별) ----------
    @app.get("/api/settings/ai")
    async def ai_get(user: UserDep) -> Response:
        try:
            return send(200, ctx.public_ai(user))
        except Exception as e:  # noqa: BLE001 - 오류는 {error:{code,message}} 로 정리한다
            return _error_response(e)

    @app.put("/api/settings/ai")
    async def ai_put(request: Request, user: UserDep) -> Response:
        try:
            ai = ctx.ai_for(user)
            b = await read_json(request, 10_000)
            ai.service.update_settings(
                enabled=b["enabled"] if isinstance(b.get("enabled"), bool) else None,
                provider=b["provider"] if isinstance(b.get("provider"), str) else None,
                model=b["model"] if isinstance(b.get("model"), str) else None,
            )
            return send(200, ctx.public_ai(user))
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    @app.api_route("/api/settings/ai/keys/{provider}", methods=["PUT", "DELETE"])
    async def ai_key(provider: str, request: Request, user: UserDep) -> Response:
        try:
            ai = ctx.ai_for(user)
            # 일반 사용자의 레지스트리에는 OpenAI 호환 API 가 없으므로 그 공급자의 키는 관리자만 저장할 수 있다 (주소를 저장하기 전에도 키를 먼저 넣을 수 있게 관리자는 예외)
            known = ai.registry.get(provider) is not None or (ai.is_admin and provider == "openai-compatible")
            if not known:
                return api_error(400, "UNKNOWN_PROVIDER", "선택할 수 없는 공급자입니다")
            deleting = request.method == "DELETE"
            if deleting:
                ctx.vault.delete(user.id, provider)
            else:
                v = validate_api_key_input((await read_json(request, 10_000)).get("apiKey"))
                if not v.ok:
                    return api_error(400, "INVALID_KEY", v.message)
                ctx.vault.set(user.id, provider, v.key)
            # 키가 바뀌면 그 공급자의 연결 테스트 결과는 더 이상 유효하지 않다
            cur = ai.store.load()
            if cur.provider == provider:
                ai.store.save(replace(cur, connection={"status": "untested"}))
            log(f"[ai] 키 {'삭제' if deleting else '저장'} user={user.id} provider={provider}")
            return send(200, ctx.public_ai(user))
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    @app.put("/api/settings/ai/compat")
    async def ai_compat(request: Request, user: UserDep) -> Response:
        try:
            ai = ctx.ai_for(user)
            if not ai.is_admin:
                return api_error(403, "FORBIDDEN", "OpenAI 호환 API 는 관리자만 설정할 수 있습니다")
            v = validate_compat_input(await read_json(request, 10_000), allow_loopback_http=not ctx.production)
            if not v.ok or v.config is None:
                return api_error(400, "INVALID_COMPAT", v.message or "")
            ai.store.save_compat(v.config)
            after = ctx.ai_for(user)
            cur = after.store.load()
            if cur.provider == "openai-compatible":
                after.store.save(replace(cur, connection={"status": "untested"}))
            log(f"[ai] 호환 API 설정 user={user.id} host={url_host(v.config.baseUrl)}")
            return send(200, ctx.public_ai(user))
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    @app.post("/api/settings/ai/consent")
    async def ai_consent(request: Request, user: UserDep) -> Response:
        try:
            ai = ctx.ai_for(user)
            b = await read_json(request, 10_000)
            ai.service.acknowledge_consent(js_string(b.get("provider")), "text" if b.get("kind") == "text" else "photo")
            return send(200, ctx.public_ai(user))
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    @app.post("/api/settings/ai/test")
    async def ai_test(user: UserDep) -> Response:
        try:
            return send(200, await ctx.ai_for(user).service.test_connection())
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    # ---------- YouTube 채널 연결 (사용자별 OAuth) ----------
    @app.get("/api/youtube/status")
    async def yt_status(user: UserDep) -> Response:
        return send(200, ctx.youtube.status(user.id))

    @app.post("/api/youtube/connect")
    async def yt_connect(user: UserDep) -> Response:
        try:
            return send(200, ctx.youtube.begin_connect(user.id))
        except YoutubeError as e:
            return _yt_error_response(e)

    @app.post("/api/youtube/disconnect")
    async def yt_disconnect(user: UserDep) -> Response:
        await ctx.youtube.disconnect(user.id)
        return send(200, {"ok": True})

    @app.get("/api/youtube/callback")
    async def yt_callback(request: Request, user: UserDep) -> Response:
        def back(q: str) -> Response:
            return Response(status_code=302, headers={"location": f"{cfg.youtube_return_path}?youtube={q}", "cache-control": "no-store"})

        def enc(s: str) -> str:
            return quote(s, safe="-_.!~*'()")

        code, state = request.query_params.get("code"), request.query_params.get("state")
        if request.query_params.get("error") or not code or not state:
            return back("error&reason=" + enc("연결이 취소되었거나 허용되지 않았습니다"))
        try:
            await ctx.youtube.complete_connect(user.id, state, code)
            return back("connected")
        except YoutubeError as e:
            return back("error&reason=" + enc(e.message))

    # ---------- 매물 메모 → 기초 데이터 초안 (저장하지 않는다. 사용자가 확인한 항목만 새 매물에 들어간다) ----------
    @app.post("/api/intake/analyze")
    async def intake_analyze(request: Request, user: UserDep) -> Response:
        try:
            b = await read_json(request, 20_000)
            if not isinstance(b.get("text"), str):
                return api_error(400, "BAD_REQUEST", "매물 메모를 입력하세요")
            r = await ctx.ai_for(user).service.extract_listing(b["text"])
            return send(200, {"preview": asdict(r.preview), "provider": r.provider, "model": r.model, "analyzedAt": r.analyzedAt})
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    # ---------- 배경 음악·아나운서 음성 ----------
    @app.get("/api/music")
    async def music(_: UserDep) -> Response:
        d = ctx.assets_dir / "music"
        files = sorted(f.name for f in d.iterdir() if _MUSIC_RE.match(f.name)) if d.is_dir() else []
        return send(200, {"tracks": [{"id": i, "label": _MUSIC_LABELS.get(i, i)} for i in files]})

    @app.get("/api/narration/voices")
    async def narration_voices(user: UserDep) -> Response:
        consent = ctx.ai_for(user).store.load_tts_consent()
        voices = await ctx.narration.voices(ctx.vault.has(user.id, "openai"))
        return send(
            200, {"voices": [v.model_dump() for v in voices], "openaiConsent": bool(consent and consent.get("provider") == "openai")}
        )

    @app.post("/api/narration/consent")
    async def narration_consent(request: Request, user: UserDep) -> Response:
        if (await read_json(request, 10_000)).get("provider") != "openai":
            return api_error(400, "BAD_REQUEST", "확인할 수 있는 공급자는 openai 뿐입니다")
        ctx.ai_for(user).store.save_tts_consent({"provider": "openai", "acknowledgedAt": to_iso_string(ctx.now())})
        return send(200, {"openaiConsent": True})

    # ---------- 샘플 ----------
    @app.get("/api/samples")
    async def samples(_: UserDep) -> Response:
        return send(200, ctx.store.sample_names())

    # ---------- 매물 ----------
    @app.get("/api/projects")
    async def projects_list(request: Request, user: UserDep) -> Response:
        return send(200, ctx.store.list(user.id, request.query_params.get("status")))

    @app.post("/api/projects")
    async def projects_create(request: Request, user: UserDep) -> Response:
        rec = ctx.store.create(user.id, await read_json(request, 10_000))
        return send(201, rec.envelope())

    @app.get("/api/projects/{pid}")
    async def project_get(rec: ProjDep) -> Response:
        return send(200, rec.envelope())

    @app.put("/api/projects/{pid}")
    async def project_put(request: Request, rec: ProjDep, user: UserDep) -> Response:
        return send(200, ctx.store.save(user.id, rec.id, await read_json(request, MAX_PROJECT_BYTES)))

    @app.patch("/api/projects/{pid}/status")
    async def project_status(request: Request, rec: ProjDep, user: UserDep) -> Response:
        return send(200, ctx.store.set_status(user.id, rec.id, (await read_json(request, 10_000)).get("status")))

    @app.delete("/api/projects/{pid}")
    async def project_delete(rec: ProjDep, user: UserDep) -> Response:
        ctx.store.purge(user.id, rec.id)
        return send(200, {"ok": True})

    @app.post("/api/projects/{pid}/photos")
    async def photo_upload(request: Request, _: ProjDep, user: UserDep) -> Response:
        body = await read_body(request, MAX_PHOTO_BYTES)
        return send(200, await asyncio.to_thread(ctx.files.save_photo, user.id, body))

    @app.post("/api/projects/{pid}/photos/{photo_id}/caption")
    async def photo_caption(photo_id: str, request: Request, rec: ProjDep, user: UserDep) -> Response:
        try:
            b = await read_json(request, 10_000)
            r = await ctx.ai_for(user).service.generate_caption(
                rec.id, photo_id, b["imageVersion"] if isinstance(b.get("imageVersion"), str) else None
            )
            return send(200, _draft_json(r))
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    @app.post("/api/projects/{pid}/render")
    async def project_render(request: Request, rec: ProjDep, user: UserDep) -> Response:
        b = await read_json(request, 10_000)
        mode = b.get("mode")
        try:
            job = ctx.jobs.start(user.id, rec.id, rec.project, "review" if mode is None else mode)
        except ExportBlockedError as e:
            return send(422, blocked_body(e))
        return send(202, {"jobId": job.id})

    # ---------- 아나운서 음성 만들기 (장면별 낭독문을 미리 합성해 저장. 렌더·미리보기에서는 합성하지 않는다) ----------
    @app.post("/api/projects/{pid}/narration")
    async def project_narration(request: Request, rec: ProjDep, user: UserDep) -> Response:
        try:
            b = await read_json(request, 10_000)
            voice = b["voice"] if isinstance(b.get("voice"), str) else ""
            consent = ctx.ai_for(user).store.load_tts_consent()
            try:
                narration, scenes = await ctx.narration.generate(
                    user.id,
                    rec.project,
                    voice,
                    ctx.files,
                    openai_key=ctx.vault.get(user.id, "openai"),
                    openai_consent=bool(consent and consent.get("provider") == "openai"),
                )
            except HttpError as he:
                return api_error(he.status, he.code, he.message)
            audio = rec.project.audio.model_copy(update={"narration": narration})
            ctx.repo.save(user.id, rec.id, rec.project.model_copy(update={"audio": audio}))
            log(f"[narration] 음성 생성 user={user.id} project={rec.id} voice={voice.split(':')[0]} clips={len(narration.clips)}")
            return send(200, {"narration": narration.model_dump(mode="json"), "scenes": scenes})
        except Exception as e:  # noqa: BLE001
            return _error_response(e)

    # ---------- YouTube 게시 (승인된 게시용 렌더만, 항상 비공개) ----------
    def yt_ctx(user: SessionUser, rec: ProjectRecord) -> YoutubeFileContext:
        return YoutubeFileContext(
            deleted=rec.workflowStatus == "deleted",
            file_exists=lambda f: ctx.files.has_out(user.id, f),
            file_path=lambda f: ctx.files.out_dir(user.id) / f,
        )

    @app.get("/api/projects/{pid}/youtube")
    async def yt_project(rec: ProjDep, user: UserDep) -> Response:
        return send(200, ctx.youtube.project_state(user.id, rec.id, rec.project, yt_ctx(user, rec)))

    @app.post("/api/projects/{pid}/youtube/upload")
    async def yt_upload(request: Request, rec: ProjDep, user: UserDep) -> Response:
        if (await read_json(request, 10_000)).get("confirm") is not True:
            return api_error(400, "CONFIRM_REQUIRED", "업로드 확인이 필요합니다")
        try:
            return send(202, {"upload": ctx.youtube.start_upload(user.id, rec.id, rec.project, yt_ctx(user, rec))})
        except YoutubeError as e:
            return _yt_error_response(e)

    @app.post("/api/projects/{pid}/youtube/{upload_id}/private")
    async def yt_private(upload_id: str, rec: ProjDep, user: UserDep) -> Response:
        try:
            return send(200, {"upload": await ctx.youtube.make_private(user.id, rec.id, upload_id, rec.project)})
        except YoutubeError as e:
            return _yt_error_response(e)

    @app.delete("/api/projects/{pid}/youtube/{upload_id}")
    async def yt_remove(upload_id: str, rec: ProjDep, user: UserDep) -> Response:
        try:
            return send(200, {"upload": await ctx.youtube.remove(user.id, rec.id, upload_id, rec.project)})
        except YoutubeError as e:
            return _yt_error_response(e)

    # ---------- 렌더 작업 ----------
    @app.get("/api/jobs/{job_id}")
    async def job_get(job_id: str, user: UserDep) -> Response:
        job = ctx.jobs.get(user.id, job_id)
        if job is None:
            return api_error(404, "NOT_FOUND", "작업이 없습니다")
        return send(200, job.public())

    # ---------- 사진·결과물 파일 (소유자만) ----------
    @app.api_route("/api/media/{name}", methods=["GET", "HEAD"])
    async def media_get(name: str, request: Request, user: UserDep) -> Response:
        f = ctx.files.media_path(user.id, name)
        if f is None:
            return api_error(404, "NOT_FOUND", "파일이 없습니다")
        return serve_file(request, f, media_mime(name), {"cache-control": "private, max-age=3600"})

    @app.api_route("/api/out/{name}", methods=["GET", "HEAD"])
    async def out_get(name: str, request: Request, user: UserDep) -> Response:
        f = ctx.files.out_path(user.id, name)
        if f is None:
            return api_error(404, "NOT_FOUND", "파일이 없습니다")
        return serve_file(request, f, "video/mp4", {"cache-control": "private, max-age=3600"})

    # ---------- 정적 파일: 저장소에 포함된 샘플 사진·배경 음악 (public/) ----------
    def serve_public(request: Request, rel: str) -> Response:
        f = public_file(ctx, rel)
        if f is None:
            return api_error(404, "NOT_FOUND", "찾을 수 없습니다")
        return serve_file(request, f, _MIME.get(f.suffix.lower(), "application/octet-stream"), {"cache-control": "public, max-age=3600"})

    @app.api_route("/sample-media/{name}", methods=["GET", "HEAD"])
    async def sample_media(name: str, request: Request) -> Response:
        return serve_public(request, f"sample-media/{name}")

    @app.api_route("/music/{name}", methods=["GET", "HEAD"])
    async def music_file(name: str, request: Request) -> Response:
        return serve_public(request, f"music/{name}")

    @app.api_route("/local-media/{name}", methods=["GET", "HEAD"])
    async def local_media(name: str, request: Request, _: UserDep) -> Response:
        return serve_public(request, f"local-media/{name}")

    # ---------- 그 밖의 /api/ 경로: 세션 확인 뒤 404 (가장 마지막에 등록) ----------
    @app.api_route("/api/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    async def api_fallback(rest: str, user: UserDep) -> Response:
        if rest.startswith("admin/") and user.role != "admin":
            return api_error(403, "FORBIDDEN", "관리자만 사용할 수 있습니다")
        return api_error(404, "NOT_FOUND", "찾을 수 없습니다")

    return app
