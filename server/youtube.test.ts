import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { createApproval } from '../src/lib/approval';
import { sampleProject } from '../src/lib/samples';
import type { Project } from '../src/lib/schema';
import { createApp, type App, type RenderRunner } from './app';
import { openDb } from './db';
import { YoutubeService, YOUTUBE_SCOPE } from './youtube';

const FAST = { N: 1024, r: 8, p: 1, maxmem: 64 * 1024 * 1024 };
const ADMIN_PW = 'Admin-pass-1234';
const USER_PW = 'User-pass-12345';
const REFRESH = 'rt-SECRET-refresh-token-value';

interface Res {
  status: number;
  headers: http.IncomingHttpHeaders;
  body: any;
  text: string;
}

class Client {
  cookie = '';
  constructor(private readonly base: string) {}
  req(method: string, url: string, body?: unknown): Promise<Res> {
    return new Promise((resolve, reject) => {
      const u = new URL(url, this.base);
      const payload = body !== undefined ? Buffer.from(JSON.stringify(body)) : undefined;
      const headers: Record<string, string> = { 'x-requested-with': 'fetch', ...(payload ? { 'content-type': 'application/json', 'content-length': String(payload.length) } : {}), ...(this.cookie ? { cookie: this.cookie } : {}) };
      const r = http.request({ host: u.hostname, port: u.port, path: u.pathname + u.search, method, headers }, (res) => {
        const chunks: Buffer[] = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8');
          let parsed: any = null;
          try {
            parsed = JSON.parse(text);
          } catch {
            /* JSON 아님 */
          }
          const sc = res.headers['set-cookie']?.[0];
          if (sc) this.cookie = sc.split(';')[0];
          resolve({ status: res.statusCode ?? 0, headers: res.headers, body: parsed, text });
        });
      });
      r.on('error', reject);
      if (payload) r.write(payload);
      r.end();
    });
  }
  get = (u: string) => this.req('GET', u);
  post = (u: string, b: unknown = {}) => this.req('POST', u, b);
  put = (u: string, b: unknown = {}) => this.req('PUT', u, b);
  patch = (u: string, b: unknown = {}) => this.req('PATCH', u, b);
  del = (u: string) => this.req('DELETE', u);
}

interface GoogleCall {
  url: string;
  method: string;
  auth?: string;
  body?: any;
  bytes?: number;
}
let google: GoogleCall[] = [];
let failUpload: 'none' | 'quota' = 'none';
let refreshFails = false;

const googleFetch = async (url: string, init: RequestInit): Promise<Response> => {
  const h = (init.headers ?? {}) as Record<string, string>;
  const method = init.method ?? 'GET';
  const raw = init.body;
  const body = typeof raw === 'string' ? (raw.startsWith('{') ? JSON.parse(raw) : Object.fromEntries(new URLSearchParams(raw))) : undefined;
  google.push({ url, method, auth: h.authorization, body, bytes: raw && typeof raw !== 'string' ? (raw as Buffer).length : undefined });
  if (url.startsWith('https://oauth2.googleapis.com/token')) {
    if (body.grant_type === 'refresh_token') return refreshFails ? new Response(JSON.stringify({ error: 'invalid_grant' }), { status: 400 }) : new Response(JSON.stringify({ access_token: 'at-refreshed', expires_in: 3600 }));
    return new Response(JSON.stringify({ access_token: 'at-first', refresh_token: REFRESH, scope: YOUTUBE_SCOPE, expires_in: 3600 }));
  }
  if (url.startsWith('https://oauth2.googleapis.com/revoke')) return new Response('{}');
  if (url.includes('/channels?')) return new Response(JSON.stringify({ items: [{ id: 'UC-test-1', snippet: { title: '테스트 부동산 채널' } }] }));
  if (url.includes('uploadType=resumable')) {
    if (failUpload === 'quota') return new Response(JSON.stringify({ error: { code: 403, message: 'RAW-GOOGLE-TEXT', errors: [{ reason: 'quotaExceeded' }] } }), { status: 403 });
    return new Response('{}', { status: 200, headers: { location: 'https://upload.googleapis.com/upload/session/1' } });
  }
  if (url.startsWith('https://upload.googleapis.com/upload/session/')) return new Response(JSON.stringify({ id: 'abcDEF12345' }));
  if (url.includes('/videos?part=status&id=')) return new Response(JSON.stringify({ items: [{ status: { privacyStatus: 'public', embeddable: true, selfDeclaredMadeForKids: false } }] }));
  if (url.includes('/videos?part=status')) return new Response('{}');
  if (url.includes('/videos?id=') && method === 'DELETE') return new Response(null, { status: 204 });
  return new Response('{}', { status: 404 });
};

const mockRender: RenderRunner = async (a) => {
  a.onProgress(1);
  fs.writeFileSync(a.outFile, Buffer.from('FAKE-MP4-BYTES'));
  return { ok: true };
};

let dir: string;
let app: App;
let base: string;

beforeAll(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'yt-test-'));
  app = await createApp({
    dataDir: dir,
    root: process.cwd(),
    env: { ADMIN_USERNAME: 'admin', ADMIN_INITIAL_PASSWORD: ADMIN_PW, GOOGLE_CLIENT_ID: 'client-id.apps.googleusercontent.com', GOOGLE_CLIENT_SECRET: 'client-secret-value', GOOGLE_REDIRECT_URI: 'http://127.0.0.1:5273/api/youtube/callback' },
    secret: 'k'.repeat(40),
    hashParams: FAST,
    log: () => undefined,
    runRender: mockRender,
    youtubeFetch: googleFetch,
  });
  await new Promise<void>((r) => app.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${(app.server.address() as AddressInfo).port}`;
});
afterAll(async () => {
  await app.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

let n = 0;
async function newUser() {
  const admin = new Client(base);
  const first = await admin.post('/api/auth/login', { username: 'admin', password: ADMIN_PW });
  if (first.body?.user?.mustChangePassword) await admin.post('/api/auth/change-password', { currentPassword: ADMIN_PW, newPassword: 'Admin-new-pass-1' });
  else if (first.status !== 200) expect((await admin.post('/api/auth/login', { username: 'admin', password: 'Admin-new-pass-1' })).status).toBe(200);
  const username = `yt${++n}`;
  expect((await admin.post('/api/admin/users', { username, displayName: username, password: 'Temp-pass-12345', role: 'user' })).status).toBe(201);
  const c = new Client(base);
  await c.post('/api/auth/login', { username, password: 'Temp-pass-12345' });
  await c.post('/api/auth/change-password', { currentPassword: 'Temp-pass-12345', newPassword: USER_PW });
  return c;
}

/** Google 동의 화면을 거친 것처럼 채널을 연결한다 */
async function connect(c: Client) {
  const { url } = (await c.post('/api/youtube/connect')).body;
  const state = new URL(url).searchParams.get('state')!;
  const cb = await c.get(`/api/youtube/callback?code=auth-code&state=${state}`);
  expect(cb.headers.location).toBe('/#/settings?youtube=connected');
}

const approvedProject = (patch: (p: Project) => Project = (p) => p): Project => {
  const draft = patch(sampleProject({ approved: false }));
  return { ...draft, approval: createApproval(draft, draft.office.brokerName) };
};

async function projectWithPublishRender(c: Client, project = approvedProject()) {
  const id = (await c.post('/api/projects', {})).body.id as string;
  expect((await c.put(`/api/projects/${id}`, project)).status).toBe(200);
  const jobId = (await c.post(`/api/projects/${id}/render`, { mode: 'publish' })).body.jobId as string;
  for (let i = 0; i < 50; i++) {
    if ((await c.get(`/api/jobs/${jobId}`)).body.status === 'done') break;
    await new Promise((r) => setTimeout(r, 30));
  }
  return id;
}
const codes = (s: any) => s.publishable.blockers.map((b: any) => b.code);

describe('YouTube 채널 연결', () => {
  it('서버에 Google 클라이언트가 없으면 연결을 시작할 수 없다', () => {
    const svc = new YoutubeService({ db: openDb(':memory:'), secret: 'k'.repeat(40), fetch: googleFetch, config: null, devRedirect: 'http://127.0.0.1:5273/api/youtube/callback' });
    expect(svc.status('u1')).toMatchObject({ configured: false, connected: false });
    expect(() => svc.beginConnect('u1')).toThrow(/GOOGLE_CLIENT_ID/);
  });

  it('PKCE·state 가 붙은 주소를 만들고, 다른 사용자·재사용·잘못된 state 는 거부하며, 토큰은 어디에도 노출되지 않는다', async () => {
    google = [];
    const c = await newUser();
    const other = await newUser();
    const { url } = (await c.post('/api/youtube/connect')).body;
    const q = new URL(url).searchParams;
    expect(q.get('scope')).toBe(YOUTUBE_SCOPE);
    expect(q.get('code_challenge_method')).toBe('S256');
    expect(q.get('access_type')).toBe('offline');
    const state = q.get('state')!;

    // 다른 사용자의 세션으로는 이 state 를 완료할 수 없다
    expect((await other.get(`/api/youtube/callback?code=x&state=${state}`)).headers.location).toContain('youtube=error');
    // (위 시도로 state 는 소모됨) 새로 시작해서 정상 완료
    const state2 = new URL((await c.post('/api/youtube/connect')).body.url).searchParams.get('state')!;
    expect((await c.get('/api/youtube/callback?code=x&state=bad-state')).headers.location).toContain('youtube=error');
    const ok = await c.get(`/api/youtube/callback?code=auth-code&state=${state2}`);
    expect(ok.headers.location).toBe('/#/settings?youtube=connected');
    expect((await c.get(`/api/youtube/callback?code=auth-code&state=${state2}`)).headers.location).toContain('youtube=error'); // 재사용 불가

    const exchange = google.find((g) => g.url.startsWith('https://oauth2.googleapis.com/token'))!;
    expect(exchange.body).toMatchObject({ grant_type: 'authorization_code', code: 'auth-code' });
    expect(exchange.body.code_verifier).toBeTruthy();

    const st = await c.get('/api/youtube/status');
    expect(st.body).toMatchObject({ configured: true, connected: true, channel: { id: 'UC-test-1', title: '테스트 부동산 채널' } });
    expect(st.text).not.toContain(REFRESH);
    expect(st.text).not.toContain('client-secret-value');
    const stored = (app.db.prepare('SELECT refresh_enc FROM youtube_accounts').all() as { refresh_enc: string }[]).map((r) => r.refresh_enc).join('');
    expect(stored).not.toContain(REFRESH);
    expect((await other.get('/api/youtube/status')).body.connected).toBe(false);
  });

  it('연결 해제는 연결 정보를 지우고 Google 에 권한 취소를 요청한다', async () => {
    google = [];
    const c = await newUser();
    await connect(c);
    expect((await c.post('/api/youtube/disconnect')).status).toBe(200);
    expect((await c.get('/api/youtube/status')).body.connected).toBe(false);
    expect(google.some((g) => g.url.startsWith('https://oauth2.googleapis.com/revoke'))).toBe(true);
  });
});

describe('YouTube 업로드 게이트', () => {
  it('채널 미연결·승인 전·게시용 렌더 없음이면 업로드할 수 없고 사유를 돌려준다', async () => {
    const c = await newUser();
    const id = (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body.id; // 테스트 데이터·미승인
    const s = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(s.publishable.ok).toBe(false);
    expect(codes(s)).toEqual(expect.arrayContaining(['NOT_CONNECTED', 'EXPORT_BLOCKED', 'NO_RENDER']));
    const up = await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true });
    expect(up.status).toBe(422);
    expect(up.body.error.code).toBe('UPLOAD_BLOCKED');
    expect((await c.post(`/api/projects/${id}/youtube/upload`, {})).body.error.code).toBe('CONFIRM_REQUIRED');
  });

  it('승인된 게시용 렌더만 비공개로 올리고, 같은 영상의 중복 업로드와 다른 사용자의 접근은 막는다', async () => {
    google = [];
    const c = await newUser();
    const other = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    const before = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(before.publishable).toMatchObject({ ok: true, blockers: [] });
    expect(before.copy.title).toContain('아파트');
    expect(before.copy.description).toMatch(/#Shorts$/);

    const started = await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true });
    expect(started.status).toBe(202);
    await app.youtube.idle();

    const after = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(after.uploads[0]).toMatchObject({ status: 'uploaded', privacy: 'private', videoId: 'abcDEF12345', stale: false });
    expect(after.uploads[0].watchUrl).toBe('https://www.youtube.com/shorts/abcDEF12345');
    expect(codes(after)).toContain('ALREADY_UPLOADED');

    const init = google.find((g) => g.url.includes('uploadType=resumable'))!;
    expect(init.body.status).toEqual({ privacyStatus: 'private', selfDeclaredMadeForKids: false });
    expect(init.body.snippet.title).toBe(before.copy.title);
    expect(init.body.snippet.description).toBe(before.copy.description);
    expect(init.auth).toBe('Bearer at-first');
    expect(google.find((g) => g.method === 'PUT' && g.url.startsWith('https://upload.googleapis.com'))!.bytes).toBe('FAKE-MP4-BYTES'.length);

    expect((await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true })).status).toBe(422);
    expect((await other.get(`/api/projects/${id}/youtube`)).status).toBe(404);
    expect((await other.del(`/api/projects/${id}/youtube/${after.uploads[0].id}`)).status).toBe(404);
  });

  it('게시용 렌더 이후 가격이 바뀌면 업로드를 막고, 이미 올린 영상에는 수정·삭제 확인(stale)을 표시한다', async () => {
    const c = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    expect((await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true })).status).toBe(202);
    await app.youtube.idle();

    const cur = (await c.get(`/api/projects/${id}`)).body.project as Project;
    const changed = { ...cur, listing: { ...cur.listing, salePriceManwon: (cur.listing.salePriceManwon ?? 100000) + 1000 } };
    const saved = await c.put(`/api/projects/${id}`, changed);
    expect(saved.body.approvalInvalidated).toBe(true);

    const s = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(s.publishable.ok).toBe(false);
    expect(codes(s)).toEqual(expect.arrayContaining(['EXPORT_BLOCKED', 'STALE_RENDER']));
    expect(s.uploads[0].stale).toBe(true);
    expect((await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true })).status).toBe(422);
  });

  it('계약 완료로 바뀌면 업로드를 막고 남은 게시물에 대해 담당자 확인 문구를 보여준다', async () => {
    const c = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true });
    await app.youtube.idle();
    const cur = (await c.get(`/api/projects/${id}`)).body.project as Project;
    await c.put(`/api/projects/${id}`, { ...cur, listing: { ...cur.listing, status: 'CONTRACT_COMPLETED' } });
    const s = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(s.attention).toContain('계약이 완료');
    expect(s.publishable.ok).toBe(false);
  });

  it('삭제 상태의 매물은 올릴 수 없다', async () => {
    const c = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    await c.patch(`/api/projects/${id}/status`, { status: 'deleted' });
    expect(codes((await c.get(`/api/projects/${id}/youtube`)).body)).toContain('PROJECT_DELETED');
  });
});

describe('YouTube 게시물 관리와 오류', () => {
  it('비공개로 되돌리기·삭제를 하고, 영상이 남아 있는 매물은 영구 삭제할 수 없다', async () => {
    google = [];
    const c = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true });
    await app.youtube.idle();
    const uid = (await c.get(`/api/projects/${id}/youtube`)).body.uploads[0].id as string;

    expect((await c.post(`/api/projects/${id}/youtube/${uid}/private`)).status).toBe(200);
    const put = google.find((g) => g.method === 'PUT' && g.url.includes('/videos?part=status'))!;
    expect(put.body).toMatchObject({ id: 'abcDEF12345', status: { privacyStatus: 'private', embeddable: true } });

    await c.patch(`/api/projects/${id}/status`, { status: 'deleted' });
    const purge = await c.del(`/api/projects/${id}`);
    expect([purge.status, purge.body.error.code]).toEqual([409, 'YOUTUBE_LIVE']);

    const removed = await c.del(`/api/projects/${id}/youtube/${uid}`);
    expect(removed.body.upload.status).toBe('removed');
    expect(google.some((g) => g.method === 'DELETE' && g.url.includes('/videos?id=abcDEF12345'))).toBe(true);
    expect((await c.del(`/api/projects/${id}`)).status).toBe(200);
  });

  it('YouTube 한도 오류는 실패로 기록하되 Google 원문 메시지는 사용자에게 보이지 않는다', async () => {
    const c = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    failUpload = 'quota';
    try {
      await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true });
      await app.youtube.idle();
    } finally {
      failUpload = 'none';
    }
    const s = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(s.uploads[0].status).toBe('failed');
    expect(s.uploads[0].error).toContain('한도');
    expect(JSON.stringify(s)).not.toContain('RAW-GOOGLE-TEXT');
    expect(s.publishable.ok).toBe(true); // 실패한 시도는 다시 할 수 있다
  });

  it('권한이 취소된 연결(invalid_grant)은 실패로 기록하고 연결 정보를 지워 다시 연결하게 한다', async () => {
    const c = await newUser();
    await connect(c);
    const id = await projectWithPublishRender(c);
    // 캐시된 액세스 토큰이 없도록 서비스를 새로 거치게 한다
    (app.youtube as any).tokens.clear();
    refreshFails = true;
    try {
      await c.post(`/api/projects/${id}/youtube/upload`, { confirm: true });
      await app.youtube.idle();
    } finally {
      refreshFails = false;
    }
    const s = (await c.get(`/api/projects/${id}/youtube`)).body;
    expect(s.uploads[0].status).toBe('failed');
    expect(s.uploads[0].error).toContain('다시 연결');
    expect(s.status.connected).toBe(false);
  });
});
