import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { WORKFLOW_STATUSES, type PublicAiSettings, type SessionUser, type WorkflowStatus } from '../src/lib/app-types';
import { invalidateApprovalIfChanged } from '../src/lib/approval';
import { applyIntakeToProject } from '../src/lib/ai/intake';
import { CaptionError } from '../src/lib/ai/types';
import { planRender, type ExportMode } from '../src/lib/exportGuard';
import { isUserMedia, mediaMime, USER_MEDIA_FILE_RE, USER_MEDIA_PREFIX, userMediaFile } from '../src/lib/media';
import { parseProject, ProjectSchema, type Project } from '../src/lib/schema';
import { summarizeProject } from '../src/lib/projectSummary';
import { AiService, errorBody, Semaphore } from './ai/service';
import { createAiNetwork, type FetchLike } from './ai/network';
import { YoutubeError, YoutubeService, readYoutubeConfig } from './youtube';
import { NarrationService, wavSeconds, type PowerShellRunner } from './narration';
import { narrationHash, sceneNarrationText } from '../src/lib/narration';
import { MUSIC_FILE_RE, type AudioConfig } from '../src/lib/schema';
import { validateCompatInput, type CompatConfig } from './ai/openaiCompat';
import { buildRegistry, type ProviderRegistry } from './ai/registry';
import { DbSettingsStore, patchSettings, readStoredCompat } from './ai/settings';
import { AuthError, AuthService, type AuthOptions } from './auth';
import { openDb, type Db } from './db';
import { apiError, clearCookie, clientIp, csrfOk, hostAllowed, HttpError, parseCookies, readBody, readJson, securityHeaders, send, sessionCookie, SESSION_COOKIE, type HttpConfig } from './http';
import { isWorkflowStatus, ProjectRepo } from './projects';
import { KeyVault, loadAppSecret, validateApiKeyInput } from './vault';

/**
 * 다중 사용자 API 서버. 아이디/비밀번호 로그인(쿠키 세션), 관리자 사용자 관리, 사용자별 AI 키(암호화 보관),
 * 사용자별 매물·사진·결과물 격리, 작업 상태(저장/진행중/완료/삭제)를 제공한다.
 * 서버는 외부 URL 을 조회·파싱하지 않고, AI 호출은 사용자가 명시적으로 요청·동의한 사진 1장 단위로만 한다.
 */

export type RenderRunner = (args: { projectFile: string; mode: ExportMode; outFile: string; mediaDir: string; onProgress: (p: number) => void }) => Promise<{ ok: true } | { ok: false; code: number | null; message: string }>;

export interface AppConfig {
  dataDir: string;
  root: string;
  env: Record<string, string | undefined>;
  secret?: string;
  hashParams?: AuthOptions['hashParams'];
  production?: boolean;
  /** 사용자에 맞는 공급자 목록을 만든다 (시험에서 모의 공급자를 끼울 때 교체) */
  aiRegistry?: (ctx: { isAdmin: boolean; compat: CompatConfig | null }) => ProviderRegistry;
  runRender?: RenderRunner;
  aiMaxConcurrent?: number;
  renderConcurrency?: number;
  maxUserMediaBytes?: number;
  /** 시험용: Google/YouTube 호출을 모의 처리한다 (없으면 사내망 PAC/프록시 설정을 따르는 실제 네트워크) */
  youtubeFetch?: FetchLike;
  /** 시험용: 음성 합성(OpenAI 호출·Windows 음성)을 모의 처리한다 */
  ttsFetch?: FetchLike;
  ttsRunner?: PowerShellRunner;
  ttsPlatform?: NodeJS.Platform;
  log?: (msg: string) => void;
}

export interface App {
  server: http.Server;
  db: Db;
  auth: AuthService;
  vault: KeyVault;
  repo: ProjectRepo;
  youtube: YoutubeService;
  close(): Promise<void>;
}

const MAX_PHOTO_BYTES = 25 * 1024 * 1024;
const MAX_PROJECT_BYTES = 5 * 1024 * 1024;
const PROJECT_ID_RE = /^p_[a-f0-9]{18}$/;
const OUT_FILE_RE = /^p_[a-f0-9]{18}-(?:review|publish)-\d+\.mp4$/;
const SAMPLE_RE = /^project-[\w.-]+\.json$/;
const SAMPLE_MEDIA_RE = /^sample-media\/[\w.-]+\.(?:png|jpe?g)$/i;

function imageInfo(buf: Buffer): { ext: 'png' | 'jpg'; width?: number; height?: number } | null {
  if (buf.length > 24 && buf.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))) return { ext: 'png', width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) };
  if (buf.length > 4 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
    let i = 2;
    while (i + 9 < buf.length) {
      if (buf[i] !== 0xff) {
        i++;
        continue;
      }
      const m = buf[i + 1];
      if (m >= 0xc0 && m <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(m)) return { ext: 'jpg', height: buf.readUInt16BE(i + 5), width: buf.readUInt16BE(i + 7) };
      i += 2 + buf.readUInt16BE(i + 2);
    }
    return { ext: 'jpg' };
  }
  return null;
}

interface Job {
  id: string;
  ownerId: string;
  status: 'queued' | 'running' | 'done' | 'failed';
  progress: number;
  mode: ExportMode;
  file?: string;
  error?: string;
  createdAt: number;
}

const MIME: Record<string, string> = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.ico': 'image/x-icon', '.json': 'application/json; charset=utf-8', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.otf': 'font/otf', '.map': 'application/json' };

const defaultRunner =
  (root: string): RenderRunner =>
  ({ projectFile, mode, outFile, mediaDir, onProgress }) =>
    new Promise((resolve) => {
      // CLI 와 같은 진입점을 별도 프로세스로 실행한다 (게시용 검증이 CLI 안에서 다시 실행되므로 앱과 CLI 의 검증이 항상 동일하다)
      const child = spawn(process.execPath, ['--use-system-ca', '--disable-warning=ExperimentalWarning', '--import', 'tsx', 'scripts/render.ts', '--project', projectFile, '--mode', mode, '--out', outFile, '--media-dir', mediaDir], { cwd: root });
      let tail = '';
      child.stdout.on('data', (d: Buffer) => {
        const m = [...d.toString().matchAll(/렌더링 (\d+)%/g)].pop();
        if (m) onProgress(Number(m[1]) / 100);
      });
      child.stderr.on('data', (d: Buffer) => (tail = (tail + d.toString()).slice(-1500)));
      child.on('error', (e) => resolve({ ok: false, code: null, message: e.message }));
      child.on('close', (code) => resolve(code === 0 && fs.existsSync(outFile) ? { ok: true } : { ok: false, code, message: code === 2 ? '검증 실패로 렌더가 차단되었습니다' : tail.trim().split('\n').slice(-6).join('\n') || `종료 코드 ${code}` }));
    });

export async function createApp(cfg: AppConfig): Promise<App> {
  const env = cfg.env;
  const production = cfg.production ?? env.NODE_ENV === 'production';
  const appOrigin = env.APP_ORIGIN?.trim() || undefined;
  if (production && !appOrigin) throw new Error('운영 환경에서는 APP_ORIGIN(사이트 공개 주소, 예: https://example.com)이 필요합니다');
  const http_: HttpConfig = { production, appOrigin, trustProxy: env.TRUST_PROXY === '1', cookieSecure: production ? env.COOKIE_SECURE !== '0' : false };
  const log = cfg.log ?? ((m) => console.log(m));

  fs.mkdirSync(cfg.dataDir, { recursive: true });
  // 설정 오류는 DB 를 열기 전에 드러낸다 (실패한 시작이 파일을 붙잡지 않게)
  const secret = cfg.secret ?? loadAppSecret({ dataDir: cfg.dataDir, env });
  const db = openDb(path.join(cfg.dataDir, 'app.db'));
  const auth = new AuthService(db, { hashParams: cfg.hashParams });
  const vault = new KeyVault(db, secret);
  const repo = new ProjectRepo(db);
  const devRedirect = `http://127.0.0.1:${env.VITE_PORT ?? 5273}/api/youtube/callback`;
  const net = createAiNetwork(env);
  const yt = new YoutubeService({
    db,
    secret,
    fetch: cfg.youtubeFetch ?? net.fetch,
    config: readYoutubeConfig(env, { appOrigin, devRedirect }),
    devRedirect,
    log,
  });
  const narration = new NarrationService({ fetch: cfg.ttsFetch ?? net.fetch, run: cfg.ttsRunner, platform: cfg.ttsPlatform });
  const musicDir = path.join(cfg.root, 'public', 'music');
  const narrationBusy = new Set<string>();
  const aiLimiter = new Semaphore(cfg.aiMaxConcurrent ?? 4);
  const quota = cfg.maxUserMediaBytes ?? Number(env.MAX_USER_MEDIA_MB ?? 500) * 1024 * 1024;
  const runRender = cfg.runRender ?? defaultRunner(cfg.root);
  const samplesDir = path.join(cfg.root, 'samples');
  const distDir = path.join(cfg.root, 'dist', 'app');
  const tmpDir = path.join(cfg.dataDir, 'tmp');
  fs.mkdirSync(tmpDir, { recursive: true });

  const userDir = (uid: string, sub: 'media' | 'out') => {
    const d = path.join(cfg.dataDir, 'users', uid, sub);
    fs.mkdirSync(d, { recursive: true });
    return d;
  };

  const bootstrap = await auth.ensureBootstrapAdmin(env);
  if (bootstrap.created) log('[auth] 첫 관리자 계정을 만들었습니다. 로그인 후 비밀번호를 바꿔야 합니다.');
  else if (bootstrap.reason) log(`[auth] ${bootstrap.reason}`);
  const purgeTimer = setInterval(() => auth.purgeExpiredSessions(), 3_600_000);
  purgeTimer.unref();

  // ---------- 렌더 작업 큐 (Chrome 렌더링은 무거우므로 동시 실행을 제한한다) ----------
  const jobs = new Map<string, Job>();
  const queue: (() => Promise<void>)[] = [];
  let running = 0;
  const maxRender = cfg.renderConcurrency ?? Number(env.RENDER_CONCURRENCY ?? 1);
  const pump = () => {
    while (running < maxRender && queue.length) {
      const next = queue.shift()!;
      running++;
      next().finally(() => {
        running--;
        pump();
      });
    }
  };
  const gcJobs = () => {
    const cutoff = Date.now() - 3_600_000;
    for (const [id, j] of jobs) if (j.status !== 'queued' && j.status !== 'running' && j.createdAt < cutoff) jobs.delete(id);
  };

  // ---------- AI: 요청한 사용자 기준으로 구성 ----------
  const aiFor = (user: SessionUser) => {
    const isAdmin = user.role === 'admin';
    const compat = isAdmin ? readStoredCompat(db, user.id) : null;
    const registry = (cfg.aiRegistry ?? ((c) => buildRegistry({ env, compat: c.compat })))({ isAdmin, compat });
    const store = new DbSettingsStore(db, user.id, registry);
    const creds: Record<string, string | undefined> = {};
    for (const p of registry.selectable()) {
      const k = vault.get(user.id, p.id);
      if (k) creds[p.keyEnvName] = k;
    }
    const service = new AiService({
      registry,
      store,
      env: creds,
      limiter: aiLimiter,
      readProject: (id) => (PROJECT_ID_RE.test(id) ? (repo.get(user.id, id)?.project ?? null) : null),
      readPhotoFile: async (src) => {
        if (isUserMedia(src)) {
          const name = userMediaFile(src);
          if (!USER_MEDIA_FILE_RE.test(name)) return null;
          const f = path.join(userDir(user.id, 'media'), name);
          return fs.existsSync(f) ? new Uint8Array(fs.readFileSync(f)) : null;
        }
        if (!SAMPLE_MEDIA_RE.test(src)) return null;
        const f = path.join(cfg.root, 'public', ...src.split('/'));
        return fs.existsSync(f) ? new Uint8Array(fs.readFileSync(f)) : null;
      },
      log: (m, f) => log(`[ai] ${m} ${JSON.stringify({ ...f, user: user.id })}`),
    });
    return { service, registry, store, isAdmin };
  };
  const publicAi = (user: SessionUser): PublicAiSettings => {
    const { service, isAdmin } = aiFor(user);
    const s = service.publicSettings();
    return isAdmin ? { ...s, compat: readStoredCompat(db, user.id) } : s;
  };

  // ---------- 핸들러 ----------
  const sec = securityHeaders(http_);

  async function handleApi(req: http.IncomingMessage, res: http.ServerResponse, url: URL) {
    const parts = url.pathname.split('/').filter(Boolean); // ['api', ...]
    const method = req.method ?? 'GET';
    const ip = clientIp(req, http_);
    const mutating = method !== 'GET' && method !== 'HEAD';
    if (mutating && !csrfOk(req, http_)) return apiError(res, 403, 'CSRF', '요청을 확인할 수 없습니다. 페이지를 새로고침한 뒤 다시 시도하세요');

    if (parts[1] === 'health') return send(res, 200, { ok: true });

    // ---- 로그인 (세션 불필요) ----
    if (parts[1] === 'auth' && parts[2] === 'login' && method === 'POST') {
      const body = await readJson(req, 10_000);
      if (typeof body.username !== 'string' || typeof body.password !== 'string' || body.username.length > 64 || body.password.length > 256) return apiError(res, 400, 'BAD_REQUEST', '아이디와 비밀번호를 입력하세요');
      try {
        const user = await auth.authenticate(body.username, body.password, ip);
        const s = auth.createSession(user.id);
        log(`[auth] 로그인 user=${user.id}`);
        return send(res, 200, { user }, { 'set-cookie': sessionCookie(s.token, s.expiresAt, http_) });
      } catch (e) {
        if (e instanceof AuthError) {
          log(`[auth] 로그인 실패 code=${e.code} ip=${ip}`);
          return apiError(res, e.status, e.code, e.message, e.retryAfterSec ? { 'retry-after': String(e.retryAfterSec) } : {});
        }
        throw e;
      }
    }

    const token = parseCookies(req.headers.cookie)[SESSION_COOKIE];
    const user = auth.getSession(token);
    if (!user) return apiError(res, 401, 'UNAUTHENTICATED', '로그인이 필요합니다', { 'set-cookie': clearCookie(http_) });

    if (parts[1] === 'auth' && parts[2] === 'me' && method === 'GET') return send(res, 200, { user });
    if (parts[1] === 'auth' && parts[2] === 'logout' && method === 'POST') {
      auth.destroySession(token);
      return send(res, 200, { ok: true }, { 'set-cookie': clearCookie(http_) });
    }
    if (parts[1] === 'auth' && parts[2] === 'change-password' && method === 'POST') {
      const b = await readJson(req, 10_000);
      try {
        const updated = await auth.changePassword(user.id, String(b.currentPassword ?? ''), String(b.newPassword ?? ''), token);
        return send(res, 200, { user: updated });
      } catch (e) {
        if (e instanceof AuthError) return apiError(res, e.status === 401 ? 400 : e.status, e.code, e.message);
        throw e;
      }
    }
    // 임시 비밀번호로 로그인한 사용자는 비밀번호를 바꾸기 전에는 다른 기능을 쓸 수 없다
    if (user.mustChangePassword) return apiError(res, 403, 'PASSWORD_CHANGE_REQUIRED', '임시 비밀번호입니다. 먼저 비밀번호를 변경하세요');

    // ---- 관리자: 사용자 관리 ----
    if (parts[1] === 'admin') {
      if (user.role !== 'admin') return apiError(res, 403, 'FORBIDDEN', '관리자만 사용할 수 있습니다');
      try {
        if (parts[2] === 'users' && !parts[3] && method === 'GET') return send(res, 200, { users: auth.listUsers() });
        if (parts[2] === 'users' && !parts[3] && method === 'POST') {
          const b = await readJson(req, 10_000);
          const created = await auth.createUser({ username: String(b.username ?? ''), displayName: String(b.displayName ?? ''), password: String(b.password ?? ''), role: b.role === 'admin' ? 'admin' : 'user', mustChangePassword: true });
          log(`[admin] 사용자 생성 actor=${user.id} target=${created.id} role=${created.role}`);
          return send(res, 201, { user: auth.adminView(created.id) });
        }
        if (parts[2] === 'users' && parts[3] && method === 'PATCH') {
          const b = await readJson(req, 10_000);
          const patch: { displayName?: string; role?: 'admin' | 'user'; disabled?: boolean; password?: string } = {};
          if (typeof b.displayName === 'string') patch.displayName = b.displayName;
          if (b.role === 'admin' || b.role === 'user') patch.role = b.role;
          if (typeof b.disabled === 'boolean') patch.disabled = b.disabled;
          if (typeof b.password === 'string') patch.password = b.password;
          const updated = await auth.updateUser(user.id, parts[3], patch);
          log(`[admin] 사용자 수정 actor=${user.id} target=${parts[3]} fields=${Object.keys(patch).join(',')}`);
          return send(res, 200, { user: updated });
        }
        if (parts[2] === 'users' && parts[3] && method === 'DELETE') {
          auth.deleteUser(user.id, parts[3]);
          fs.rmSync(path.join(cfg.dataDir, 'users', path.basename(parts[3])), { recursive: true, force: true });
          log(`[admin] 사용자 삭제 actor=${user.id} target=${parts[3]}`);
          return send(res, 200, { ok: true });
        }
      } catch (e) {
        if (e instanceof AuthError) return apiError(res, e.status, e.code, e.message);
        throw e;
      }
      return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    }

    // ---- AI 설정 (사용자별) ----
    if (parts[1] === 'settings' && parts[2] === 'ai') {
      try {
        const ctx = aiFor(user);
        if (!parts[3] && method === 'GET') return send(res, 200, publicAi(user));
        if (!parts[3] && method === 'PUT') {
          const b = await readJson(req, 10_000);
          ctx.service.updateSettings({ enabled: typeof b.enabled === 'boolean' ? b.enabled : undefined, provider: typeof b.provider === 'string' ? b.provider : undefined, model: typeof b.model === 'string' ? b.model : undefined });
          return send(res, 200, publicAi(user));
        }
        if (parts[3] === 'keys' && parts[4] && (method === 'PUT' || method === 'DELETE')) {
          const provider = parts[4];
          // 일반 사용자의 레지스트리에는 OpenAI 호환 API 가 없으므로 그 공급자의 키는 관리자만 저장할 수 있다 (주소를 저장하기 전에도 키를 먼저 넣을 수 있게 관리자는 예외)
          const known = !!ctx.registry.get(provider) || (ctx.isAdmin && provider === 'openai-compatible');
          if (!known) return apiError(res, 400, 'UNKNOWN_PROVIDER', '선택할 수 없는 공급자입니다');
          if (method === 'DELETE') vault.delete(user.id, provider);
          else {
            const v = validateApiKeyInput((await readJson(req, 10_000)).apiKey);
            if (!v.ok) return apiError(res, 400, 'INVALID_KEY', v.message);
            vault.set(user.id, provider, v.key);
          }
          // 키가 바뀌면 그 공급자의 연결 테스트 결과는 더 이상 유효하지 않다
          const cur = ctx.store.load();
          if (cur.provider === provider) ctx.store.save({ ...cur, connection: { status: 'untested' } });
          log(`[ai] 키 ${method === 'DELETE' ? '삭제' : '저장'} user=${user.id} provider=${provider}`);
          return send(res, 200, publicAi(user));
        }
        if (parts[3] === 'compat' && method === 'PUT') {
          if (!ctx.isAdmin) return apiError(res, 403, 'FORBIDDEN', 'OpenAI 호환 API 는 관리자만 설정할 수 있습니다');
          const v = validateCompatInput(await readJson(req, 10_000), { allowLoopbackHttp: !production });
          if (!v.ok) return apiError(res, 400, 'INVALID_COMPAT', v.message);
          ctx.store.saveCompat(v.config);
          const after = aiFor(user);
          const cur = after.store.load();
          if (cur.provider === 'openai-compatible') after.store.save({ ...cur, connection: { status: 'untested' } });
          log(`[ai] 호환 API 설정 user=${user.id} host=${new URL(v.config.baseUrl).host}`);
          return send(res, 200, publicAi(user));
        }
        if (parts[3] === 'consent' && method === 'POST') {
          const b = await readJson(req, 10_000);
          ctx.service.acknowledgeConsent(String(b.provider ?? ''), b.kind === 'text' ? 'text' : 'photo');
          return send(res, 200, publicAi(user));
        }
        if (parts[3] === 'test' && method === 'POST') return send(res, 200, await ctx.service.testConnection());
      } catch (e) {
        const r = errorBody(e);
        return send(res, r.status, r.body);
      }
      return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    }

    // ---- YouTube 채널 연결 (사용자별 OAuth) ----
    if (parts[1] === 'youtube') {
      try {
        if (parts[2] === 'status' && method === 'GET') return send(res, 200, yt.status(user.id));
        if (parts[2] === 'connect' && method === 'POST') return send(res, 200, yt.beginConnect(user.id));
        if (parts[2] === 'disconnect' && method === 'POST') {
          await yt.disconnect(user.id);
          return send(res, 200, { ok: true });
        }
        if (parts[2] === 'callback' && method === 'GET') {
          const back = (q: string) => void res.writeHead(302, { location: `/#/settings?youtube=${q}`, 'cache-control': 'no-store' }).end();
          const code = url.searchParams.get('code');
          const state = url.searchParams.get('state');
          if (url.searchParams.get('error') || !code || !state) return back('error&reason=' + encodeURIComponent('연결이 취소되었거나 허용되지 않았습니다'));
          try {
            await yt.completeConnect(user.id, state, code);
            return back('connected');
          } catch (e) {
            if (e instanceof YoutubeError) return back('error&reason=' + encodeURIComponent(e.message));
            throw e;
          }
        }
      } catch (e) {
        if (e instanceof YoutubeError) return send(res, e.status, { error: { code: e.code, message: e.message } });
        throw e;
      }
      return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    }

    // ---- 매물 메모 → 기초 데이터 초안 (저장하지 않는다. 사용자가 확인한 항목만 새 매물에 들어간다) ----
    if (parts[1] === 'intake' && parts[2] === 'analyze' && method === 'POST') {
      try {
        const b = await readJson(req, 20_000);
        if (typeof b.text !== 'string') return apiError(res, 400, 'BAD_REQUEST', '매물 메모를 입력하세요');
        return send(res, 200, await aiFor(user).service.extractListing(b.text));
      } catch (e) {
        const r = errorBody(e);
        return send(res, r.status, r.body);
      }
    }

    // ---- 배경 음악·아나운서 음성 ----
    if (parts[1] === 'music' && !parts[2] && method === 'GET') {
      const labels: Record<string, string> = { 'bright-morning.wav': '밝은 아침 (내장 합성음)', 'calm-evening.wav': '차분한 저녁 (내장 합성음)' };
      const files = fs.existsSync(musicDir) ? fs.readdirSync(musicDir).filter((f) => MUSIC_FILE_RE.test(f)).sort() : [];
      return send(res, 200, { tracks: files.map((id) => ({ id, label: labels[id] ?? id })) });
    }
    if (parts[1] === 'narration' && parts[2] === 'voices' && method === 'GET') {
      const consent = new DbSettingsStore(db, user.id, aiFor(user).registry).loadTtsConsent();
      return send(res, 200, { voices: await narration.voices({ openaiKey: vault.has(user.id, 'openai') }), openaiConsent: consent?.provider === 'openai' });
    }
    if (parts[1] === 'narration' && parts[2] === 'consent' && method === 'POST') {
      if ((await readJson(req, 10_000)).provider !== 'openai') return apiError(res, 400, 'BAD_REQUEST', '확인할 수 있는 공급자는 openai 뿐입니다');
      new DbSettingsStore(db, user.id, aiFor(user).registry).saveTtsConsent({ provider: 'openai', acknowledgedAt: new Date().toISOString() });
      return send(res, 200, { openaiConsent: true });
    }

    // ---- 샘플 ----
    if (parts[1] === 'samples' && method === 'GET' && !parts[2]) return send(res, 200, fs.existsSync(samplesDir) ? fs.readdirSync(samplesDir).filter((f) => SAMPLE_RE.test(f)) : []);

    // ---- 매물 ----
    if (parts[1] === 'projects') {
      if (!parts[2] && method === 'GET') {
        const st = url.searchParams.get('status');
        if (st && !isWorkflowStatus(st)) return apiError(res, 400, 'BAD_STATUS', '상태 값이 올바르지 않습니다');
        return send(res, 200, { projects: repo.list(user.id, (st as WorkflowStatus | null) ?? undefined), counts: repo.counts(user.id) });
      }
      if (!parts[2] && method === 'POST') {
        const b = await readJson(req, 10_000);
        let project: Project;
        if (typeof b.sample === 'string') {
          if (!SAMPLE_RE.test(b.sample) || !fs.existsSync(path.join(samplesDir, b.sample))) return apiError(res, 404, 'NOT_FOUND', '샘플이 없습니다');
          const parsed = parseProject(JSON.parse(fs.readFileSync(path.join(samplesDir, b.sample), 'utf8')));
          if (!parsed.project) return apiError(res, 500, 'BAD_SAMPLE', '샘플 형식 오류');
          project = { ...parsed.project, approval: undefined };
        } else {
          // 빈 매물: 사무소 정보는 가장 최근 매물에서 이어받아 반복 입력을 줄인다
          const latest = repo.list(user.id).at(0);
          const office = latest ? (repo.get(user.id, latest.id)?.project.office ?? {}) : {};
          project = ProjectSchema.parse({ listing: { listingId: 'L-' + crypto.randomBytes(4).toString('hex'), dealType: 'SALE', isTestData: false }, office });
          // 메모 정리(AI) 결과 중 사용자가 확인해 체크한 항목만 적용한다 (허용 경로만, 스키마 재검증)
          const it = b.intake;
          if (it && typeof it === 'object') {
            const m = (it as any).meta ?? {};
            const applied = applyIntakeToProject(project, {
              fields: Array.isArray((it as any).fields) ? (it as any).fields.slice(0, 40).map((f: any) => ({ path: String(f?.path ?? ''), value: f?.value })) : [],
              photoFacts: Array.isArray((it as any).photoFacts) ? (it as any).photoFacts.slice(0, 20).map((f: any) => ({ space: String(f?.space ?? ''), text: String(f?.text ?? '') })) : [],
              notes: Array.isArray((it as any).notes) ? (it as any).notes.slice(0, 12).map((n: any) => String(n ?? '')) : [],
              meta: { provider: String(m.provider ?? '').slice(0, 40), model: String(m.model ?? '').slice(0, 100), analyzedAt: String(m.analyzedAt ?? new Date().toISOString()).slice(0, 40) },
            });
            if (!applied.project) return apiError(res, 400, 'BAD_INTAKE', applied.error ?? '적용할 수 없습니다');
            project = applied.project;
          }
        }
        const rec = repo.create(user.id, project, 'saved');
        return send(res, 201, { id: rec.id, project: rec.project, workflowStatus: rec.workflowStatus, updatedAt: rec.updatedAt });
      }
      const id = parts[2];
      if (!PROJECT_ID_RE.test(id)) return apiError(res, 404, 'NOT_FOUND', '매물을 찾을 수 없습니다');
      const rec = repo.get(user.id, id);
      if (!rec) return apiError(res, 404, 'NOT_FOUND', '매물을 찾을 수 없습니다'); // 남의 매물도 같은 응답

      if (!parts[3] && method === 'GET') return send(res, 200, { id: rec.id, project: rec.project, workflowStatus: rec.workflowStatus, updatedAt: rec.updatedAt });
      if (!parts[3] && method === 'PUT') {
        const parsed = parseProject(JSON.parse((await readBody(req, MAX_PROJECT_BYTES)).toString('utf8') || '{}'));
        if (!parsed.project) return apiError(res, 400, 'BAD_PROJECT', '매물 형식 오류: ' + parsed.errors.slice(0, 5).join('; '));
        // 승인 이후 대상 데이터가 바뀌었으면 기존 승인을 무효화하여 저장한다
        const saved = invalidateApprovalIfChanged(parsed.project);
        const updated = repo.save(user.id, id, saved)!;
        return send(res, 200, { project: updated.project, approvalInvalidated: !!parsed.project.approval && !saved.approval, summary: summarizeProject(id, updated.project, updated) });
      }
      if (parts[3] === 'status' && method === 'PATCH') {
        const status = (await readJson(req, 10_000)).status;
        if (!isWorkflowStatus(status)) return apiError(res, 400, 'BAD_STATUS', `상태는 ${WORKFLOW_STATUSES.join(', ')} 중 하나여야 합니다`);
        repo.setStatus(user.id, id, status);
        return send(res, 200, { summary: repo.summary(user.id, id) });
      }
      if (!parts[3] && method === 'DELETE') {
        // 이미 YouTube 에 올린 영상이 남아 있으면 기록을 잃지 않도록 먼저 영상을 삭제하게 한다
        if (yt.hasLiveUploads(user.id, id)) return apiError(res, 409, 'YOUTUBE_LIVE', 'YouTube 에 올린 영상이 남아 있습니다. 먼저 ‘영상 삭제’로 YouTube 에서 지운 뒤 영구 삭제하세요');
        const r = repo.purge(user.id, id);
        if (!r.ok) return apiError(res, r.reason === 'NOT_DELETED' ? 409 : 404, r.reason ?? 'NOT_FOUND', r.reason === 'NOT_DELETED' ? '먼저 삭제 상태로 옮긴 매물만 영구 삭제할 수 있습니다' : '매물을 찾을 수 없습니다');
        for (const f of r.orphanFiles) fs.rmSync(path.join(userDir(user.id, 'media'), f), { force: true });
        return send(res, 200, { ok: true });
      }
      if (parts[3] === 'photos' && !parts[4] && method === 'POST') {
        const body = await readBody(req, MAX_PHOTO_BYTES);
        const info = imageInfo(body);
        if (!info) return apiError(res, 400, 'BAD_IMAGE', 'JPG 또는 PNG 파일만 올릴 수 있습니다');
        const sha256 = crypto.createHash('sha256').update(body).digest('hex');
        const file = `${sha256.slice(0, 32)}.${info.ext}`;
        const target = path.join(userDir(user.id, 'media'), file);
        // 이미 저장된 같은 사진(내용 해시가 같음)은 용량을 더 쓰지 않는다
        if (!fs.existsSync(target)) {
          const dir = userDir(user.id, 'media');
          const used = fs.readdirSync(dir).reduce((n, f) => n + fs.statSync(path.join(dir, f)).size, 0);
          if (used + body.length > quota) return apiError(res, 413, 'QUOTA_EXCEEDED', '사진 저장 용량을 초과했습니다. 사용하지 않는 매물을 영구 삭제해 공간을 확보하세요');
          fs.writeFileSync(target, body);
        }
        return send(res, 200, { photoId: `ph-${sha256.slice(0, 10)}`, src: `${USER_MEDIA_PREFIX}${file}`, width: info.width, height: info.height, sha256 });
      }
      if (parts[3] === 'photos' && parts[4] && parts[5] === 'caption' && method === 'POST') {
        try {
          const b = await readJson(req, 10_000);
          return send(res, 200, await aiFor(user).service.generateCaption(id, parts[4], typeof b.imageVersion === 'string' ? b.imageVersion : undefined));
        } catch (e) {
          const r = errorBody(e);
          return send(res, r.status, r.body);
        }
      }
      if (parts[3] === 'render' && method === 'POST') {
        const mode = ((await readJson(req, 10_000)).mode ?? 'review') as ExportMode;
        if (mode !== 'review' && mode !== 'publish') return apiError(res, 400, 'BAD_MODE', 'mode 는 review 또는 publish');
        // CLI 와 같은 검증(planRender → validateListingForExport)
        const plan = planRender(rec.project, mode, { now: new Date() });
        if (!plan.allowed) return send(res, 422, { error: { code: 'EXPORT_BLOCKED', message: plan.blockedReason ?? '내보내기가 차단되었습니다' }, blockingErrors: plan.validation.blockingErrors, warnings: plan.validation.warnings });
        gcJobs();
        const mine = [...jobs.values()].filter((j) => j.ownerId === user.id && (j.status === 'queued' || j.status === 'running')).length;
        if (mine >= 2) return apiError(res, 429, 'TOO_MANY_JOBS', '진행 중인 렌더가 이미 있습니다. 끝난 뒤 다시 시도하세요');
        const job: Job = { id: crypto.randomUUID(), ownerId: user.id, status: 'queued', progress: 0, mode, createdAt: Date.now() };
        jobs.set(job.id, job);
        const projectFile = path.join(tmpDir, `${job.id}.json`);
        const outName = `${id}-${plan.effectiveMode}-${Date.now()}.mp4`;
        const outFile = path.join(userDir(user.id, 'out'), outName);
        fs.writeFileSync(projectFile, JSON.stringify(rec.project));
        queue.push(async () => {
          job.status = 'running';
          const r = await runRender({ projectFile, mode, outFile, mediaDir: userDir(user.id, 'media'), onProgress: (p) => (job.progress = p) });
          fs.rmSync(projectFile, { force: true });
          if (r.ok) {
            // 게시용 렌더는 만든 시점의 승인 대상 버전을 기록한다 (YouTube 업로드는 현재 버전과 같은 렌더만 허용)
            yt.recordRender(user.id, id, outName, plan.effectiveMode, rec.project);
            Object.assign(job, { status: 'done', progress: 1, file: outName });
          } else Object.assign(job, { status: 'failed', error: r.message });
        });
        pump();
        return send(res, 202, { jobId: job.id });
      }
      // ---- 아나운서 음성 만들기 (장면별 낭독문을 미리 합성해 저장. 렌더·미리보기에서는 합성하지 않는다) ----
      if (parts[3] === 'narration' && !parts[4] && method === 'POST') {
        try {
          const b = await readJson(req, 10_000);
          const voice = typeof b.voice === 'string' ? b.voice : '';
          const list = await narration.voices({ openaiKey: vault.has(user.id, 'openai') });
          const v = list.find((x) => x.id === voice);
          if (!v) return apiError(res, 400, 'BAD_VOICE', '선택할 수 없는 목소리입니다');
          if (!v.available) return apiError(res, 409, 'VOICE_UNAVAILABLE', v.note);
          if (v.provider === 'openai' && new DbSettingsStore(db, user.id, aiFor(user).registry).loadTtsConsent()?.provider !== 'openai') throw new CaptionError('TEXT_CONSENT_REQUIRED', undefined, '낭독문(주소·금액 포함)을 OpenAI 에 보내기 전에 확인이 필요합니다');
          if (narrationBusy.has(user.id)) return apiError(res, 429, 'BUSY', '음성을 만드는 중입니다. 끝난 뒤 다시 시도하세요');
          narrationBusy.add(user.id);
          try {
            const mediaDir = userDir(user.id, 'media');
            const texts = [...new Set(planRender(rec.project, 'review').storyboard.scenes.map((s) => sceneNarrationText(s, rec.project)).filter(Boolean))].slice(0, 40);
            const prior = new Map(rec.project.audio.narration.voice === voice ? rec.project.audio.narration.clips.map((c) => [c.textHash, c]) : []);
            const clips: AudioConfig['narration']['clips'] = [];
            const key = vault.get(user.id, 'openai');
            let used = fs.readdirSync(mediaDir).reduce((n, f) => n + fs.statSync(path.join(mediaDir, f)).size, 0);
            for (const text of texts) {
              const h = narrationHash(text, voice);
              const had = prior.get(h);
              if (had && isUserMedia(had.src) && fs.existsSync(path.join(mediaDir, userMediaFile(had.src)))) {
                clips.push(had);
                continue;
              }
              const wav = await narration.synthesize(voice, text, { apiKey: key });
              const seconds = wavSeconds(wav);
              if (!seconds || seconds <= 0) throw new CaptionError('INVALID_RESPONSE', 'tts-duration', '음성 길이를 알 수 없습니다');
              const file = `${crypto.createHash('sha256').update(wav).digest('hex').slice(0, 32)}.wav`;
              const target = path.join(mediaDir, file);
              if (!fs.existsSync(target)) {
                if (used + wav.length > quota) return apiError(res, 413, 'QUOTA_EXCEEDED', '저장 용량을 초과했습니다. 사용하지 않는 매물을 영구 삭제해 공간을 확보하세요');
                fs.writeFileSync(target, wav);
                used += wav.length;
              }
              clips.push({ textHash: h, src: `${USER_MEDIA_PREFIX}${file}`, seconds: Math.round(seconds * 100) / 100 });
            }
            const next: AudioConfig['narration'] = { enabled: true, voice, generatedAt: new Date().toISOString(), clips };
            repo.save(user.id, id, { ...rec.project, audio: { ...rec.project.audio, narration: next } });
            log(`[narration] 음성 생성 user=${user.id} project=${id} voice=${v.provider} clips=${clips.length}`);
            return send(res, 200, { narration: next, scenes: texts.length });
          } finally {
            narrationBusy.delete(user.id);
          }
        } catch (e) {
          const r = errorBody(e);
          return send(res, r.status, r.body);
        }
      }

      // ---- YouTube 게시 (승인된 게시용 렌더만, 항상 비공개) ----
      if (parts[3] === 'youtube') {
        const ctx = { deleted: rec.workflowStatus === 'deleted', fileExists: (f: string) => OUT_FILE_RE.test(f) && fs.existsSync(path.join(userDir(user.id, 'out'), f)), filePath: (f: string) => path.join(userDir(user.id, 'out'), f) };
        try {
          if (!parts[4] && method === 'GET') return send(res, 200, yt.projectState(user.id, id, rec.project, ctx));
          if (parts[4] === 'upload' && method === 'POST') {
            if ((await readJson(req, 10_000)).confirm !== true) return apiError(res, 400, 'CONFIRM_REQUIRED', '업로드 확인이 필요합니다');
            return send(res, 202, { upload: yt.startUpload(user.id, id, rec.project, ctx) });
          }
          if (parts[4] && parts[5] === 'private' && method === 'POST') return send(res, 200, { upload: await yt.makePrivate(user.id, id, parts[4], rec.project) });
          if (parts[4] && !parts[5] && method === 'DELETE') return send(res, 200, { upload: await yt.remove(user.id, id, parts[4], rec.project) });
        } catch (e) {
          if (e instanceof YoutubeError) return send(res, e.status, { error: { code: e.code, message: e.message }, ...(e.blockers ? { blockers: e.blockers } : {}) });
          throw e;
        }
        return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
      }
      return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    }

    if (parts[1] === 'jobs' && parts[2] && method === 'GET') {
      const job = jobs.get(parts[2]);
      if (!job || job.ownerId !== user.id) return apiError(res, 404, 'NOT_FOUND', '작업이 없습니다');
      const { ownerId: _o, createdAt: _c, ...pub } = job;
      return send(res, 200, pub);
    }

    // ---- 사진·결과물 파일 (소유자만) ----
    if ((parts[1] === 'media' || parts[1] === 'out') && parts[2] && !parts[3] && (method === 'GET' || method === 'HEAD')) {
      const name = parts[2];
      const ok = parts[1] === 'media' ? USER_MEDIA_FILE_RE.test(name) : OUT_FILE_RE.test(name);
      const f = ok ? path.join(userDir(user.id, parts[1] === 'media' ? 'media' : 'out'), name) : '';
      if (!ok || !fs.existsSync(f)) return apiError(res, 404, 'NOT_FOUND', '파일이 없습니다');
      return serveFile(req, res, f, parts[1] === 'media' ? mediaMime(name) : 'video/mp4', { 'cache-control': 'private, max-age=3600' });
    }

    return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
  }

  function serveFile(req: http.IncomingMessage, res: http.ServerResponse, file: string, type: string, extra: Record<string, string> = {}) {
    const stat = fs.statSync(file);
    const range = /^bytes=(\d*)-(\d*)$/.exec(String(req.headers.range ?? ''));
    if (range && stat.size > 0) {
      let start = range[1] === '' ? Math.max(0, stat.size - Number(range[2])) : Number(range[1]);
      let end = range[1] === '' || range[2] === '' ? stat.size - 1 : Math.min(Number(range[2]), stat.size - 1);
      if (start > end || start >= stat.size) return void res.writeHead(416, { 'content-range': `bytes */${stat.size}` }).end();
      res.writeHead(206, { 'content-type': type, 'content-length': end - start + 1, 'content-range': `bytes ${start}-${end}/${stat.size}`, 'accept-ranges': 'bytes', ...extra });
      return void (req.method === 'HEAD' ? res.end() : fs.createReadStream(file, { start, end }).pipe(res));
    }
    res.writeHead(200, { 'content-type': type, 'content-length': stat.size, 'accept-ranges': 'bytes', ...extra });
    if (req.method === 'HEAD') return void res.end();
    fs.createReadStream(file).pipe(res);
  }

  /** 운영: 빌드된 화면(dist/app)을 같은 서버에서 제공한다. 해시 파일은 오래 캐시하고 index.html 은 캐시하지 않는다. 해시 라우팅이라 서버 쪽 SPA 설정이 필요 없다. */
  function serveStatic(req: http.IncomingMessage, res: http.ServerResponse, url: URL) {
    if (!production || !fs.existsSync(distDir)) return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    let rel = decodeURIComponent(url.pathname);
    if (rel.includes('\0')) return apiError(res, 400, 'BAD_REQUEST', '잘못된 요청');
    let file = path.join(distDir, rel);
    if (!file.startsWith(distDir + path.sep) && file !== distDir) return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(distDir, 'index.html');
    const ext = path.extname(file).toLowerCase();
    // 업로드 사진 폴더나 개발용 폴더가 빌드 결과에 섞여 공개되지 않도록 local-media 는 제공하지 않는다
    if (file.includes(`${path.sep}local-media${path.sep}`)) return apiError(res, 404, 'NOT_FOUND', '찾을 수 없습니다');
    const immutable = /[\\/]assets[\\/]/.test(file) && /-[A-Za-z0-9_]{6,}\./.test(path.basename(file));
    return serveFile(req, res, file, MIME[ext] ?? 'application/octet-stream', { 'cache-control': immutable ? 'public, max-age=31536000, immutable' : 'no-cache' });
  }

  const server = http.createServer((req, res) => {
    for (const [k, v] of Object.entries(sec)) res.setHeader(k, v);
    if (!hostAllowed(req, http_)) return apiError(res, 403, 'BAD_HOST', '허용되지 않은 주소입니다');
    const url = new URL(req.url ?? '/', 'http://localhost');
    const run = url.pathname.startsWith('/api/') ? handleApi(req, res, url) : Promise.resolve(serveStatic(req, res, url));
    run.catch((e) => {
      if (res.headersSent) return void res.destroy();
      if (e instanceof HttpError) return apiError(res, e.status, e.code, e.message);
      log(`[server] 오류 ${(e as Error)?.stack?.split('\n')[0] ?? e}`); // 요청 본문·키는 기록하지 않는다
      apiError(res, 500, 'INTERNAL', '서버 오류가 발생했습니다');
    });
  });

  return {
    server,
    db,
    auth,
    vault,
    repo,
    youtube: yt,
    close: () =>
      new Promise<void>((resolve) => {
        clearInterval(purgeTimer);
        server.closeAllConnections?.();
        server.close(() => {
          try {
            db.close();
          } catch {
            /* 이미 닫힘 */
          }
          resolve();
        });
      }),
  };
}
