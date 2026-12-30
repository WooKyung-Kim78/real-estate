import crypto from 'node:crypto';
import fs from 'node:fs';
import type { YoutubeBlocker, YoutubeProjectState, YoutubeStatus, YoutubeUpload } from '../src/lib/app-types';
import { computeVersions } from '../src/lib/approval';
import { planRender } from '../src/lib/exportGuard';
import { hashOf } from '../src/lib/hash';
import type { Project } from '../src/lib/schema';
import { generateYoutubeCopy } from '../src/lib/youtube';
import type { FetchLike } from './ai/network';
import type { Db } from './db';
import { nowIso } from './db';
import { decryptSecret, encryptSecret } from './vault';

/**
 * YouTube 게시(사용자별 OAuth). 원칙:
 *  - 승인된 매물의 "현재 승인 버전과 같은 게시용 렌더"만 올린다 (렌더 기록의 버전 해시 = 현재 해시).
 *  - 항상 비공개(private)로 올린다. 공개 전환은 사용자가 YouTube Studio 에서 직접 한다.
 *  - 제목·설명은 서버가 승인된 같은 데이터로 생성한다. 사용자 입력으로 바꿀 수 없다.
 *  - 리프레시 토큰은 AES-256-GCM 으로 암호화해 저장하고 어떤 응답·로그에도 내보내지 않는다.
 */

export const YOUTUBE_SCOPE = 'https://www.googleapis.com/auth/youtube';
const SCOPE_NOTE = '이 앱은 영상 업로드, 비공개 전환, 삭제를 위해 ‘YouTube 계정 관리’ 권한(youtube)을 요청합니다. 다른 사람의 채널이나 구글 계정의 다른 정보에는 접근하지 않습니다.';
const AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth';
const TOKEN_URL = 'https://oauth2.googleapis.com/token';
const REVOKE_URL = 'https://oauth2.googleapis.com/revoke';
const API = 'https://www.googleapis.com/youtube/v3';
const UPLOAD_API = 'https://www.googleapis.com/upload/youtube/v3/videos';
export const DESCRIPTION_MAX_BYTES = 5000;
const TITLE_MAX = 100;
const MAX_VIDEO_BYTES = 256 * 1024 * 1024;
const STATE_TTL_MS = 10 * 60_000;

export interface YoutubeConfig {
  clientId: string;
  clientSecret: string;
  redirectUri: string;
}

export class YoutubeError extends Error {
  constructor(
    public code: string,
    message: string,
    public status = 502,
    public blockers?: YoutubeBlocker[],
  ) {
    super(message);
  }
}

export function readYoutubeConfig(env: Record<string, string | undefined>, defaults: { appOrigin?: string; devRedirect: string }): YoutubeConfig | null {
  const clientId = env.GOOGLE_CLIENT_ID?.trim();
  const clientSecret = env.GOOGLE_CLIENT_SECRET?.trim();
  if (!clientId || !clientSecret) return null;
  const redirectUri = env.GOOGLE_REDIRECT_URI?.trim() || (defaults.appOrigin ? `${defaults.appOrigin.replace(/\/$/, '')}/api/youtube/callback` : defaults.devRedirect);
  return { clientId, clientSecret, redirectUri };
}

const b64url = (b: Buffer) => b.toString('base64url');

/** 업로드용 제목·설명. 승인된 데이터로 만든 초안에 Shorts 표시를 붙이고 YouTube 가 허용하지 않는 문자를 제거한다. */
export function buildUploadCopy(project: Project): { title: string; description: string; bytes: number; warnings: string[] } {
  const c = generateYoutubeCopy(project);
  const clean = (s: string) => s.replace(/[<>]/g, '');
  const title = clean(c.title).slice(0, TITLE_MAX);
  const description = `${clean(c.description)}\n\n#Shorts`;
  return { title, description, bytes: Buffer.byteLength(description, 'utf8'), warnings: c.warnings };
}

interface UploadRow {
  id: string;
  user_id: string;
  project_id: string;
  file: string;
  status: YoutubeUpload['status'];
  video_id: string | null;
  title: string;
  versions_hash: string;
  error: string | null;
  created_at: string;
}

export interface YoutubeOptions {
  db: Db;
  secret: string;
  fetch: FetchLike;
  config: YoutubeConfig | null;
  devRedirect: string;
  log?: (m: string) => void;
}

export const versionsHashOf = (project: Project) => hashOf(computeVersions({ ...project, approval: undefined }));

export class YoutubeService {
  private readonly pendingStates = new Map<string, { userId: string; verifier: string; exp: number }>();
  private readonly tokens = new Map<string, { token: string; exp: number }>();
  private readonly running = new Set<Promise<void>>();
  private readonly log: (m: string) => void;

  constructor(private readonly o: YoutubeOptions) {
    this.log = o.log ?? (() => {});
    // 서버가 꺼지면서 중단된 업로드는 실패로 정리한다 (같은 파일을 다시 올릴 수 있게)
    o.db.prepare("UPDATE youtube_uploads SET status = 'failed', error = ?, updated_at = ? WHERE status = 'uploading'").run('서버가 재시작되어 업로드가 중단되었습니다. 다시 시도하세요', nowIso());
  }

  get configured(): boolean {
    return !!this.o.config;
  }

  /** 시험용: 진행 중인 백그라운드 업로드가 끝나기를 기다린다 */
  async idle(): Promise<void> {
    await Promise.allSettled([...this.running]);
  }

  // ---------- 연결 ----------
  status(userId: string): YoutubeStatus {
    const a = this.o.db.prepare('SELECT channel_id, channel_title, connected_at FROM youtube_accounts WHERE user_id = ?').get(userId) as { channel_id: string; channel_title: string; connected_at: string } | undefined;
    return {
      configured: this.configured,
      connected: !!a,
      ...(a ? { channel: { id: a.channel_id, title: a.channel_title }, connectedAt: a.connected_at } : {}),
      redirectUri: this.o.config?.redirectUri ?? this.o.devRedirect,
      scopeNote: SCOPE_NOTE,
    };
  }

  beginConnect(userId: string): { url: string } {
    const cfg = this.o.config;
    if (!cfg) throw new YoutubeError('NOT_CONFIGURED', '서버에 Google OAuth 클라이언트가 설정되지 않았습니다 (관리자: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET)', 409);
    const now = Date.now();
    for (const [k, v] of this.pendingStates) if (v.exp < now) this.pendingStates.delete(k);
    if (this.pendingStates.size > 200) throw new YoutubeError('BUSY', '잠시 후 다시 시도하세요', 429);
    const state = b64url(crypto.randomBytes(32));
    const verifier = b64url(crypto.randomBytes(48));
    this.pendingStates.set(state, { userId, verifier, exp: now + STATE_TTL_MS });
    const q = new URLSearchParams({
      client_id: cfg.clientId,
      redirect_uri: cfg.redirectUri,
      response_type: 'code',
      scope: YOUTUBE_SCOPE,
      access_type: 'offline',
      prompt: 'consent',
      include_granted_scopes: 'false',
      state,
      code_challenge: b64url(crypto.createHash('sha256').update(verifier).digest()),
      code_challenge_method: 'S256',
    });
    return { url: `${AUTH_URL}?${q}` };
  }

  /** Google 이 돌려보낸 code 를 교환하고 채널을 확인해 저장한다. state 는 시작한 사용자와 같아야 하며 한 번만 쓸 수 있다. */
  async completeConnect(userId: string, state: string, code: string): Promise<{ channelTitle: string }> {
    const cfg = this.o.config;
    if (!cfg) throw new YoutubeError('NOT_CONFIGURED', 'Google OAuth 가 설정되지 않았습니다', 409);
    const p = this.pendingStates.get(state);
    this.pendingStates.delete(state);
    if (!p || p.exp < Date.now() || p.userId !== userId) throw new YoutubeError('BAD_STATE', '연결 요청이 만료되었거나 올바르지 않습니다. 다시 시도하세요', 400);

    const tok = await this.tokenRequest({ grant_type: 'authorization_code', code, code_verifier: p.verifier, redirect_uri: cfg.redirectUri });
    if (!tok.refresh_token) throw new YoutubeError('NO_REFRESH_TOKEN', 'Google 이 갱신 토큰을 주지 않았습니다. Google 계정의 ‘서드파티 앱 액세스’에서 이 앱을 제거한 뒤 다시 연결하세요', 400);
    if (!String(tok.scope ?? '').split(' ').includes(YOUTUBE_SCOPE)) throw new YoutubeError('SCOPE_DENIED', '필요한 YouTube 권한이 허용되지 않았습니다. 동의 화면에서 권한을 모두 허용하세요', 400);

    const ch = await this.call(`${API}/channels?part=snippet&mine=true`, { headers: { authorization: `Bearer ${tok.access_token}` } }, 30_000);
    const item = ch?.items?.[0];
    if (!item?.id) throw new YoutubeError('NO_CHANNEL', '이 Google 계정에 YouTube 채널이 없습니다. YouTube 에서 채널을 먼저 만드세요', 400);
    const title = String(item.snippet?.title ?? '').slice(0, 100) || '(이름 없음)';

    this.o.db
      .prepare(
        'INSERT INTO youtube_accounts (user_id, channel_id, channel_title, refresh_enc, connected_at) VALUES (?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET channel_id = excluded.channel_id, channel_title = excluded.channel_title, refresh_enc = excluded.refresh_enc, connected_at = excluded.connected_at',
      )
      .run(userId, String(item.id), title, encryptSecret(tok.refresh_token, this.o.secret, `${userId}:youtube`), nowIso());
    this.tokens.set(userId, { token: tok.access_token, exp: Date.now() + Math.max(0, (Number(tok.expires_in) || 3600) - 60) * 1000 });
    this.log(`[youtube] 채널 연결 user=${userId}`);
    return { channelTitle: title };
  }

  async disconnect(userId: string): Promise<void> {
    const rt = this.refreshToken(userId);
    this.o.db.prepare('DELETE FROM youtube_accounts WHERE user_id = ?').run(userId);
    this.tokens.delete(userId);
    this.log(`[youtube] 채널 연결 해제 user=${userId}`);
    // Google 쪽 권한 취소는 실패해도 로컬 연결 해제를 막지 않는다
    if (rt) {
      try {
        await this.call(REVOKE_URL, { method: 'POST', headers: { 'content-type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ token: rt }).toString() }, 15_000, true);
      } catch {
        /* 무시 */
      }
    }
  }

  private refreshToken(userId: string): string | null {
    const r = this.o.db.prepare('SELECT refresh_enc FROM youtube_accounts WHERE user_id = ?').get(userId) as { refresh_enc: string } | undefined;
    return r ? decryptSecret(r.refresh_enc, this.o.secret, `${userId}:youtube`) : null;
  }

  private async accessToken(userId: string): Promise<string> {
    const cached = this.tokens.get(userId);
    if (cached && cached.exp > Date.now()) return cached.token;
    const rt = this.refreshToken(userId);
    if (!rt) throw new YoutubeError('NOT_CONNECTED', 'YouTube 채널이 연결되어 있지 않습니다. 설정에서 다시 연결하세요', 409);
    try {
      const tok = await this.tokenRequest({ grant_type: 'refresh_token', refresh_token: rt });
      this.tokens.set(userId, { token: tok.access_token, exp: Date.now() + Math.max(0, (Number(tok.expires_in) || 3600) - 60) * 1000 });
      return tok.access_token;
    } catch (e) {
      if (e instanceof YoutubeError && e.code === 'TOKEN_REVOKED') {
        this.o.db.prepare('DELETE FROM youtube_accounts WHERE user_id = ?').run(userId);
        this.tokens.delete(userId);
      }
      throw e;
    }
  }

  private async tokenRequest(params: Record<string, string>): Promise<Record<string, any>> {
    const cfg = this.o.config!;
    const body = new URLSearchParams({ client_id: cfg.clientId, client_secret: cfg.clientSecret, ...params }).toString();
    const r = await this.call(TOKEN_URL, { method: 'POST', headers: { 'content-type': 'application/x-www-form-urlencoded' }, body }, 30_000);
    if (!r?.access_token) throw new YoutubeError('YOUTUBE_ERROR', 'Google 응답을 해석하지 못했습니다');
    return r;
  }

  /** JSON 호출 + 오류 분류. 응답 본문의 원문 메시지는 사용자에게 그대로 보여주지 않는다. rawOk 이면 본문을 읽지 않는다. */
  private async call(url: string, init: RequestInit, timeoutMs: number, rawOk = false): Promise<Record<string, any>> {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    let res: Response;
    try {
      res = await this.o.fetch(url, { ...init, signal: ctrl.signal });
    } catch (e) {
      if (ctrl.signal.aborted) throw new YoutubeError('TIMEOUT', 'YouTube 응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요', 504);
      const code = (e as { code?: string })?.code ?? '';
      throw new YoutubeError('NETWORK', `네트워크 오류로 Google 에 연결하지 못했습니다${code ? ` (${String(code).slice(0, 40)})` : ''}. 사내망이면 AI_PAC_URL / AI_PROXY_URL 설정을 확인하세요`, 502);
    } finally {
      clearTimeout(timer);
    }
    if (rawOk) return {};
    const body: any = await res.json().catch(() => null);
    if (res.ok) return body ?? {};
    throw classify(res.status, body);
  }

  // ---------- 매물별 상태 ----------
  recordRender(userId: string, projectId: string, file: string, mode: 'review' | 'publish', project: Project): void {
    this.o.db.prepare('INSERT OR REPLACE INTO renders (file, user_id, project_id, mode, versions_hash, created_at) VALUES (?,?,?,?,?,?)').run(file, userId, projectId, mode, versionsHashOf(project), nowIso());
  }

  private rows(userId: string, projectId: string): UploadRow[] {
    return this.o.db.prepare('SELECT * FROM youtube_uploads WHERE user_id = ? AND project_id = ? ORDER BY created_at DESC, rowid DESC').all(userId, projectId) as unknown as UploadRow[];
  }

  private toUpload(r: UploadRow, currentHash: string): YoutubeUpload {
    return {
      id: r.id,
      status: r.status,
      privacy: 'private',
      ...(r.video_id ? { videoId: r.video_id, watchUrl: `https://www.youtube.com/shorts/${r.video_id}` } : {}),
      file: r.file,
      title: r.title,
      createdAt: r.created_at,
      ...(r.error ? { error: r.error } : {}),
      stale: r.status === 'uploaded' && r.versions_hash !== currentHash,
    };
  }

  /** 영구 삭제 전 확인용: 아직 YouTube 에 남아 있는(삭제되지 않은) 게시물이 있는가 */
  hasLiveUploads(userId: string, projectId: string): boolean {
    return this.rows(userId, projectId).some((r) => r.status === 'uploaded' || r.status === 'uploading');
  }

  projectState(userId: string, projectId: string, project: Project, ctx: { deleted: boolean; fileExists: (file: string) => boolean }): YoutubeProjectState {
    const hash = versionsHashOf(project);
    const rows = this.rows(userId, projectId);
    const uploads = rows.map((r) => this.toUpload(r, hash));
    const copy = buildUploadCopy(project);
    const status = this.status(userId);
    const blockers: YoutubeBlocker[] = [];
    const add = (code: YoutubeBlocker['code'], message: string) => blockers.push({ code, message });

    if (!status.configured) add('NOT_CONFIGURED', '서버에 Google OAuth 클라이언트가 설정되지 않았습니다. 관리자에게 문의하세요');
    else if (!status.connected) add('NOT_CONNECTED', 'YouTube 채널이 연결되지 않았습니다. 설정에서 채널을 연결하세요');
    if (ctx.deleted) add('PROJECT_DELETED', '삭제 상태의 매물은 게시할 수 없습니다');

    const plan = planRender(project, 'publish', { now: new Date() });
    if (!plan.allowed || plan.effectiveMode !== 'publish') add('EXPORT_BLOCKED', `게시용 내보내기가 차단되어 있습니다: ${plan.blockedReason ?? '검증 차단 사유를 해결하세요'}`);

    const renders = this.o.db.prepare("SELECT file, versions_hash FROM renders WHERE user_id = ? AND project_id = ? AND mode = 'publish' ORDER BY created_at DESC, rowid DESC").all(userId, projectId) as { file: string; versions_hash: string }[];
    const fresh = renders.find((r) => r.versions_hash === hash && ctx.fileExists(r.file));
    if (!fresh) {
      if (renders.some((r) => ctx.fileExists(r.file))) add('STALE_RENDER', '게시용 MP4 를 만든 뒤 매물 정보·사진·비교 자료·조건이 바뀌었습니다. 게시용 MP4 를 다시 내보내세요');
      else add('NO_RENDER', '게시용 MP4 가 없습니다. 먼저 ‘게시용 MP4 내보내기’를 실행하세요');
    }
    if (copy.warnings.length) add('COPY_WARNING', `자동 생성 제목·설명에 금지 표현이 포함되어 올릴 수 없습니다: ${copy.warnings[0]}`);
    if (copy.bytes > DESCRIPTION_MAX_BYTES) add('DESCRIPTION_TOO_LONG', `설명란이 YouTube 한도(${DESCRIPTION_MAX_BYTES}바이트)를 넘습니다 (${copy.bytes}바이트). 필수 표시를 줄일 수 없으므로 비교 카드를 빼거나 정보를 줄이세요`);
    if (rows.some((r) => r.status === 'uploading')) add('UPLOAD_IN_PROGRESS', '업로드가 진행 중입니다');
    if (fresh && rows.some((r) => r.status === 'uploaded' && r.file === fresh.file)) add('ALREADY_UPLOADED', '이 게시용 영상은 이미 업로드했습니다. 내용을 바꾼 뒤 다시 내보내면 새로 올릴 수 있습니다');

    const closed = project.listing.status === 'CONTRACT_COMPLETED' || project.listing.status === 'REQUEST_WITHDRAWN';
    const live = uploads.some((u) => u.status === 'uploaded');
    const attention = closed && live ? `이 매물은 ${project.listing.status === 'CONTRACT_COMPLETED' ? '계약이 완료' : '중개의뢰가 철회'}되었지만 YouTube 에 올린 영상이 남아 있습니다. 담당 개업공인중개사가 기존 게시물을 수정·삭제할지 확인하세요.` : null;

    return {
      status,
      uploads,
      publishable: { ok: blockers.length === 0, blockers, file: fresh?.file ?? null },
      copy: { title: copy.title, description: copy.description, descriptionBytes: copy.bytes, descriptionMaxBytes: DESCRIPTION_MAX_BYTES },
      attention,
    };
  }

  // ---------- 업로드 ----------
  /** 검증을 다시 통과한 경우에만 업로드 행을 만들고 백그라운드로 올린다. 승인·렌더 상태는 요청 시점의 서버 데이터를 기준으로 한다. */
  startUpload(userId: string, projectId: string, project: Project, ctx: { deleted: boolean; filePath: (file: string) => string; fileExists: (file: string) => boolean }): YoutubeUpload {
    const st = this.projectState(userId, projectId, project, ctx);
    if (!st.publishable.ok || !st.publishable.file) throw new YoutubeError('UPLOAD_BLOCKED', st.publishable.blockers[0]?.message ?? '업로드할 수 없습니다', 422, st.publishable.blockers);
    const file = st.publishable.file;
    const id = `yt_${crypto.randomBytes(9).toString('hex')}`;
    const hash = versionsHashOf(project);
    const now = nowIso();
    this.o.db.prepare("INSERT INTO youtube_uploads (id, user_id, project_id, file, status, title, versions_hash, created_at, updated_at) VALUES (?,?,?,?, 'uploading', ?,?,?,?)").run(id, userId, projectId, file, st.copy.title, hash, now, now);

    const description = st.copy.description;
    const title = st.copy.title;
    const p = (async () => {
      try {
        const videoId = await this.uploadFile(userId, ctx.filePath(file), title, description);
        this.o.db.prepare("UPDATE youtube_uploads SET status = 'uploaded', video_id = ?, error = NULL, updated_at = ? WHERE id = ?").run(videoId, nowIso(), id);
        this.log(`[youtube] 업로드 완료 user=${userId} project=${projectId} video=${videoId} privacy=private`);
      } catch (e) {
        const msg = e instanceof YoutubeError ? e.message : '업로드 중 오류가 발생했습니다';
        this.o.db.prepare("UPDATE youtube_uploads SET status = 'failed', error = ?, updated_at = ? WHERE id = ?").run(msg, nowIso(), id);
        this.log(`[youtube] 업로드 실패 user=${userId} project=${projectId} code=${e instanceof YoutubeError ? e.code : 'UNKNOWN'}`);
      }
    })();
    this.running.add(p);
    void p.finally(() => this.running.delete(p));
    return this.toUpload(this.rows(userId, projectId).find((r) => r.id === id)!, hash);
  }

  private async uploadFile(userId: string, filePath: string, title: string, description: string): Promise<string> {
    const size = fs.statSync(filePath).size;
    if (size <= 0 || size > MAX_VIDEO_BYTES) throw new YoutubeError('BAD_FILE', '영상 파일 크기가 올바르지 않습니다', 422);
    const token = await this.accessToken(userId);
    const metadata = { snippet: { title, description, tags: ['Shorts'], categoryId: '22', defaultLanguage: 'ko' }, status: { privacyStatus: 'private', selfDeclaredMadeForKids: false } };

    // 1) 재개 가능한 업로드 세션 시작
    const ctrl = new AbortController();
    const t1 = setTimeout(() => ctrl.abort(), 30_000);
    let init: Response;
    try {
      init = await this.o.fetch(`${UPLOAD_API}?uploadType=resumable&part=snippet,status`, {
        method: 'POST',
        headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json; charset=UTF-8', 'x-upload-content-length': String(size), 'x-upload-content-type': 'video/mp4' },
        body: JSON.stringify(metadata),
        signal: ctrl.signal,
      });
    } catch (e) {
      throw networkError(e, ctrl.signal.aborted);
    } finally {
      clearTimeout(t1);
    }
    if (!init.ok) throw classify(init.status, await init.json().catch(() => null));
    const location = init.headers.get('location');
    if (!location || !/^https:\/\/[\w.-]*googleapis\.com\//.test(location)) throw new YoutubeError('YOUTUBE_ERROR', 'YouTube 가 업로드 주소를 주지 않았습니다');

    // 2) 본문 전송 (결과 영상은 수십 MB 이하라 한 번에 보낸다)
    const bytes = fs.readFileSync(filePath);
    const ctrl2 = new AbortController();
    const t2 = setTimeout(() => ctrl2.abort(), 15 * 60_000);
    let up: Response;
    try {
      up = await this.o.fetch(location, { method: 'PUT', headers: { 'content-type': 'video/mp4', 'content-length': String(bytes.length) }, body: bytes, signal: ctrl2.signal });
    } catch (e) {
      throw networkError(e, ctrl2.signal.aborted);
    } finally {
      clearTimeout(t2);
    }
    const body: any = await up.json().catch(() => null);
    if (!up.ok) throw classify(up.status, body);
    const id = body?.id;
    if (typeof id !== 'string' || !/^[\w-]{6,20}$/.test(id)) throw new YoutubeError('YOUTUBE_ERROR', 'YouTube 응답에 영상 ID 가 없습니다');
    return id;
  }

  private findUpload(userId: string, projectId: string, uploadId: string): UploadRow {
    const r = this.rows(userId, projectId).find((x) => x.id === uploadId);
    if (!r) throw new YoutubeError('NOT_FOUND', '게시 기록을 찾을 수 없습니다', 404);
    return r;
  }

  async makePrivate(userId: string, projectId: string, uploadId: string, project: Project): Promise<YoutubeUpload> {
    const r = this.findUpload(userId, projectId, uploadId);
    if (r.status !== 'uploaded' || !r.video_id) throw new YoutubeError('BAD_STATE', '업로드된 영상만 비공개로 되돌릴 수 있습니다', 409);
    const token = await this.accessToken(userId);
    const h = { authorization: `Bearer ${token}` };
    // 일부만 보내면 status 의 다른 값이 초기화될 수 있어 현재 값을 읽은 뒤 공개 범위만 바꾼다
    const cur = await this.call(`${API}/videos?part=status&id=${encodeURIComponent(r.video_id)}`, { headers: h }, 30_000);
    const item = cur?.items?.[0];
    if (!item) {
      this.o.db.prepare("UPDATE youtube_uploads SET status = 'removed', updated_at = ? WHERE id = ?").run(nowIso(), uploadId);
      throw new YoutubeError('NOT_FOUND', 'YouTube 에서 영상을 찾을 수 없습니다 (이미 삭제된 것으로 기록했습니다)', 404);
    }
    await this.call(`${API}/videos?part=status`, { method: 'PUT', headers: { ...h, 'content-type': 'application/json' }, body: JSON.stringify({ id: r.video_id, status: { ...item.status, privacyStatus: 'private' } }) }, 30_000);
    this.log(`[youtube] 비공개 전환 user=${userId} video=${r.video_id}`);
    return this.toUpload(r, versionsHashOf(project));
  }

  async remove(userId: string, projectId: string, uploadId: string, project: Project): Promise<YoutubeUpload> {
    const r = this.findUpload(userId, projectId, uploadId);
    if (r.status !== 'uploaded' || !r.video_id) throw new YoutubeError('BAD_STATE', '업로드된 영상만 삭제할 수 있습니다', 409);
    const token = await this.accessToken(userId);
    try {
      await this.call(`${API}/videos?id=${encodeURIComponent(r.video_id)}`, { method: 'DELETE', headers: { authorization: `Bearer ${token}` } }, 30_000);
    } catch (e) {
      // 이미 지워진 영상은 삭제된 것으로 정리한다
      if (!(e instanceof YoutubeError && e.code === 'NOT_FOUND')) throw e;
    }
    this.o.db.prepare("UPDATE youtube_uploads SET status = 'removed', updated_at = ? WHERE id = ?").run(nowIso(), uploadId);
    this.log(`[youtube] 영상 삭제 user=${userId} video=${r.video_id}`);
    return this.toUpload({ ...r, status: 'removed' }, versionsHashOf(project));
  }
}

function networkError(e: unknown, aborted: boolean): YoutubeError {
  if (aborted || (e as Error)?.name === 'AbortError') return new YoutubeError('TIMEOUT', 'YouTube 응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요', 504);
  return new YoutubeError('NETWORK', '네트워크 오류로 YouTube 에 연결하지 못했습니다', 502);
}

/** Google 오류 → 사용자 안내. 원문 메시지는 쓰지 않고 reason 코드만 본다. */
function classify(status: number, body: any): YoutubeError {
  const reason: string = body?.error?.errors?.[0]?.reason ?? (typeof body?.error === 'string' ? body.error : '');
  if (reason === 'invalid_grant' || status === 401) return new YoutubeError('TOKEN_REVOKED', 'YouTube 연결이 만료되었거나 취소되었습니다. 설정에서 채널을 다시 연결하세요', 409);
  if (reason === 'quotaExceeded' || reason === 'dailyLimitExceeded' || reason === 'uploadLimitExceeded' || reason === 'rateLimitExceeded') return new YoutubeError('QUOTA', 'YouTube 업로드 한도에 도달했습니다. 잠시 후 또는 내일 다시 시도하세요', 429);
  if (reason === 'youtubeSignupRequired' || reason === 'channelNotFound') return new YoutubeError('NO_CHANNEL', '이 Google 계정에 YouTube 채널이 없습니다', 409);
  if (status === 404) return new YoutubeError('NOT_FOUND', 'YouTube 에서 대상을 찾을 수 없습니다', 404);
  if (status === 403) return new YoutubeError('FORBIDDEN', `YouTube 가 요청을 거부했습니다${reason ? ` (${reason.slice(0, 40)})` : ''}. 채널 권한이나 인증 상태를 확인하세요`, 403);
  if (status >= 400 && status < 500) return new YoutubeError('REJECTED', `YouTube 가 요청을 받아들이지 않았습니다${reason ? ` (${reason.slice(0, 40)})` : ''}`, 422);
  return new YoutubeError('YOUTUBE_ERROR', 'YouTube 서버 오류입니다. 잠시 후 다시 시도하세요', 502);
}
