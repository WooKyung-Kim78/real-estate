"""서버의 서비스 묶음(AppContext). FastAPI 라우트(server/app.py)와 NiceGUI 화면이 같은 서비스 객체를 공유한다.

AppContext.create(AppConfig(...)) 가 TypeScript 판 createApp 의 서비스 조립 부분이다 (DB 열기, 비밀 키, 첫 관리자, 서비스 연결).
프레임워크 비종속이라 화면에서 직접 호출해도 된다. 로그인한 사용자(SessionUser)별로 AI 서비스를 만드는 ai_for / public_ai 도 여기 있다.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from realestate.launcher import request_shutdown
from realestate.lib.app_types import SessionUser
from realestate.lib.media import USER_MEDIA_FILE_RE, is_user_media, user_media_file
from realestate.lib.schema import Project
from realestate.paths import ROOT, asset_dir
from realestate.server.ai.network import AiNetwork, FetchLike, create_ai_network
from realestate.server.ai.openai_compat import CompatConfig
from realestate.server.ai.registry import ProviderRegistry, build_registry
from realestate.server.ai.service import AiService, AiServiceDeps, Semaphore
from realestate.server.ai.settings import DbSettingsStore, read_stored_compat
from realestate.server.auth import AuthOptions, AuthService
from realestate.server.db import Db, open_db
from realestate.server.http import HttpConfig
from realestate.server.narration import NarrationService, PowerShellRunner
from realestate.server.password import ScryptParams
from realestate.server.projects import PROJECT_ID_RE, ProjectRepo, ProjectStore, UserFiles
from realestate.server.render_jobs import RenderCommand, RenderJobs, RenderRunner, subprocess_runner
from realestate.server.vault import KeyVault, load_app_secret
from realestate.server.youtube import YoutubeService, read_youtube_config
from realestate.updater import Fetch as UpdateFetch
from realestate.updater import UpdateService
from realestate.version import DEFAULT_UPDATE_URL, UPDATE_PUBLIC_KEY, __version__

_SAMPLE_MEDIA_RE = re.compile(r"^sample-media/[\w.-]+\.(?:png|jpe?g)\Z", re.IGNORECASE | re.ASCII)

# 사용자에 맞는 공급자 목록을 만든다: (관리자 여부, 저장된 OpenAI 호환 API 구성) -> ProviderRegistry (시험에서 모의 공급자를 끼울 때 교체)
AiRegistryFactory = Callable[[bool, CompatConfig | None], ProviderRegistry]


@dataclass
class AppConfig:
    data_dir: Path
    root: Path = ROOT
    env: Mapping[str, str | None] = field(default_factory=lambda: dict(os.environ))
    secret: str | None = None
    hash_params: ScryptParams | None = None
    production: bool | None = None
    ai_registry: AiRegistryFactory | None = None
    # 렌더 실행기를 통째로 바꾼다 (시험용 가짜 렌더). 없으면 render_command(기본: python -m realestate.cli.render)를 별도 프로세스로 실행한다.
    run_render: RenderRunner | None = None
    render_command: RenderCommand | None = None
    ai_max_concurrent: int | None = None
    render_concurrency: int | None = None
    max_user_media_bytes: int | None = None
    # 시험용: Google/YouTube 호출, 음성 합성(OpenAI 호출·Windows 음성)을 모의 처리한다 (없으면 사내망 PAC/프록시 설정을 따르는 실제 네트워크)
    youtube_fetch: FetchLike | None = None
    tts_fetch: FetchLike | None = None
    tts_runner: PowerShellRunner | None = None
    tts_platform: str | None = None
    network: AiNetwork | None = None
    # True 이면 Windows 인터넷 옵션의 프록시(PAC)도 따른다 (실제 실행에서만 켠다)
    system_proxy: bool = False
    assets_dir: Path | None = None
    samples_dir: Path | None = None
    # 시험용 고정 시계
    now: Callable[[], datetime] | None = None
    log: Callable[[str], None] | None = None
    # 업데이트 확인·내려받기 네트워크(시험에서 가짜 피드로 바꾼다)와 설치 프로그램 실행(시험에서 실제 실행을 막는다)
    update_fetch: UpdateFetch | None = None
    update_launch: Callable[[Path], None] | None = None
    update_allow_local_http: bool = False
    # YouTube 연결 콜백이 브라우저를 돌려보낼 설정 화면 주소 ('?youtube=connected' 등이 뒤에 붙는다)
    youtube_return_path: str = "/#/settings"


@dataclass
class AiContext:
    service: AiService
    registry: ProviderRegistry
    store: DbSettingsStore
    is_admin: bool


class AppContext:
    def __init__(
        self,
        cfg: AppConfig,
        *,
        production: bool,
        http_config: HttpConfig,
        secret: str,
        db: Db,
        auth: AuthService,
        log: Callable[[str], None],
    ) -> None:
        self.cfg = cfg
        self.env = cfg.env
        self.production = production
        self.http_config = http_config
        self.secret = secret
        self.db = db
        self.auth = auth
        self.log = log
        self.now = cfg.now or (lambda: datetime.now(UTC))
        self.data_dir = Path(cfg.data_dir)
        self.assets_dir = Path(cfg.assets_dir) if cfg.assets_dir else (Path(cfg.root) / "public" if cfg.root != ROOT else asset_dir())
        self.samples_dir = Path(cfg.samples_dir) if cfg.samples_dir else Path(cfg.root) / "samples"
        self.tmp_dir = self.data_dir / "tmp"
        self.net: AiNetwork = cfg.network or create_ai_network(cfg.env, system_proxy=cfg.system_proxy)
        self.vault = KeyVault(db, secret)
        self.repo = ProjectRepo(db, self.now)
        quota = (
            cfg.max_user_media_bytes
            if cfg.max_user_media_bytes is not None
            else int(float(cfg.env.get("MAX_USER_MEDIA_MB") or 500) * 1024 * 1024)
        )
        self.files = UserFiles(self.data_dir, quota)
        self.store = ProjectStore(self.repo, self.files, self.samples_dir, self.now)
        port = cfg.env.get("PORT") or "8787"
        app_origin = (cfg.env.get("APP_ORIGIN") or "").strip() or None
        self.dev_redirect = f"http://127.0.0.1:{port}/api/youtube/callback"
        self.youtube = YoutubeService(
            db,
            secret,
            cfg.youtube_fetch or self.net.fetch,
            read_youtube_config(cfg.env, app_origin, self.dev_redirect),
            self.dev_redirect,
            log,
            self.now,
        )
        self.store.has_live_uploads = self.youtube.has_live_uploads
        self.narration = NarrationService(
            cfg.tts_fetch or self.net.fetch, cfg.tts_runner, cfg.tts_platform, tmp_dir=self.tmp_dir, now=self.now
        )
        render_concurrency = cfg.render_concurrency if cfg.render_concurrency is not None else int(cfg.env.get("RENDER_CONCURRENCY") or 1)
        runner = cfg.run_render or subprocess_runner(cfg.root, cfg.render_command)
        self.jobs = RenderJobs(runner, self.files, self.tmp_dir, self.youtube.record_render, render_concurrency, self.now)
        self.ai_limiter = Semaphore(cfg.ai_max_concurrent or 4)
        # 업데이트 주소가 없으면(기본) 기능이 꺼진다. 설치 프로그램을 띄운 뒤에는 런처가 등록한 종료 함수로 이 프로그램을 끝낸다.
        self.updates = UpdateService(
            current_version=__version__,
            url=(cfg.env.get("UPDATE_URL") or DEFAULT_UPDATE_URL).strip(),
            data_dir=self.data_dir,
            fetch=cfg.update_fetch,
            public_key=UPDATE_PUBLIC_KEY,
            now=cfg.now,
            launch=cfg.update_launch,
            shutdown=request_shutdown,
            allow_local_http=cfg.update_allow_local_http,
        )

    @classmethod
    def create(cls, cfg: AppConfig) -> AppContext:
        env = cfg.env
        production = cfg.production if cfg.production is not None else "production" in (env.get("NODE_ENV"), env.get("REALESTATE_ENV"))
        # 설정 오류는 DB 를 열기 전에 드러낸다 (실패한 시작이 파일을 붙잡지 않게)
        http_config = HttpConfig.from_env(env, production)
        log = cfg.log or (lambda m: print(m, flush=True))
        data_dir = Path(cfg.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        secret = cfg.secret or load_app_secret(data_dir, env)
        db = open_db(data_dir / "app.db")
        try:
            auth = AuthService(db, AuthOptions(now=cfg.now, hash_params=cfg.hash_params))
            ctx = cls(cfg, production=production, http_config=http_config, secret=secret, db=db, auth=auth, log=log)
            (data_dir / "tmp").mkdir(parents=True, exist_ok=True)
            boot = auth.ensure_bootstrap_admin(env)
            if boot.created:
                log("[auth] 첫 관리자 계정을 만들었습니다. 로그인 후 비밀번호를 바꿔야 합니다.")
            elif boot.reason:
                log(f"[auth] {boot.reason}")
        except BaseException:
            db.close()
            raise
        return ctx

    # ---------- AI: 요청한 사용자 기준으로 구성 ----------
    def _registry(self, is_admin: bool, compat: CompatConfig | None) -> ProviderRegistry:
        if self.cfg.ai_registry:
            return self.cfg.ai_registry(is_admin, compat)
        return build_registry(env=self.env, network=self.net, compat=compat)

    def ai_for(self, user: SessionUser) -> AiContext:
        is_admin = user.role == "admin"
        compat = read_stored_compat(self.db, user.id) if is_admin else None
        registry = self._registry(is_admin, compat)
        store = DbSettingsStore(self.db, user.id, registry)
        creds: dict[str, str | None] = {}
        for p in registry.selectable():
            k = self.vault.get(user.id, p.id)
            if k:
                creds[p.keyEnvName] = k

        def read_project(id: str) -> Project | None:
            rec = self.repo.get(user.id, id) if PROJECT_ID_RE.match(id) else None
            return rec.project if rec else None

        async def read_photo(src: str) -> bytes | None:
            return await self.read_photo_file(user.id, src)

        service = AiService(
            AiServiceDeps(
                registry=registry,
                store=store,
                env=creds,
                read_project=read_project,
                read_photo_file=read_photo,
                limiter=self.ai_limiter,
                now=self.now,
                log=lambda m, f: self.log(f"[ai] {m} " + _json({**f, "user": user.id})),
            )
        )
        return AiContext(service, registry, store, is_admin)

    def public_ai(self, user: SessionUser) -> dict[str, object]:
        """PublicAiSettings (관리자에게만 compat 가 들어간다)"""
        ctx = self.ai_for(user)
        s: dict[str, object] = dict(ctx.service.public_settings())
        if ctx.is_admin:
            c = read_stored_compat(self.db, user.id)
            s["compat"] = c.to_dict() if c else None
        return s

    async def read_photo_file(self, user_id: str, src: str) -> bytes | None:
        """AI 에 보낼 사진 파일: 내 업로드 사진 또는 저장소의 샘플 사진만 (그 밖의 경로는 None)"""
        if is_user_media(src):
            name = user_media_file(src)
            if not USER_MEDIA_FILE_RE.match(name):
                return None
            f = self.files.media_path(user_id, name)
        else:
            if not _SAMPLE_MEDIA_RE.match(src):
                return None
            f = self.assets_dir.joinpath(*src.split("/"))
            f = f if f.is_file() else None
        return await asyncio.to_thread(f.read_bytes) if f else None

    # ---------- 수명 ----------
    async def purge_expired_sessions_loop(self, interval_sec: float = 3600) -> None:
        while True:
            await asyncio.sleep(interval_sec)
            try:
                await asyncio.to_thread(self.auth.purge_expired_sessions)
            except Exception as e:  # noqa: BLE001 - 정리 실패가 서버를 멈추지 않게 한다
                self.log(f"[auth] 만료 세션 정리 실패 {type(e).__name__}")

    async def aclose(self) -> None:
        await self.net.aclose()

    def close(self) -> None:
        try:
            self.db.close()
        except Exception:  # noqa: BLE001, S110 - 이미 닫힘
            pass


def _json(v: object) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)
