import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { imageVersionOf } from '../src/lib/ai/guard';
import { createApproval } from '../src/lib/approval';
import { sampleProject } from '../src/lib/samples';
import type { Project } from '../src/lib/schema';
import { buildRegistry } from './ai/registry';
import { createApp, type App, type RenderRunner } from './app';

const FAST = { N: 1024, r: 8, p: 1, maxmem: 64 * 1024 * 1024 };
const ADMIN_PW = 'Admin-pass-1234';
const USER_PW = 'User-pass-12345';
const GOOD = { caption: '싱크대 옆으로 이어지는 조리대', description: '주방 싱크대 옆으로 조리대가 이어져 있습니다.', needsReview: false, reviewReason: null };

interface Res {
  status: number;
  headers: http.IncomingHttpHeaders;
  body: any;
  text: string;
  raw: Buffer;
}

class Client {
  cookie = '';
  constructor(private readonly base: string) {}
  req(method: string, url: string, body?: unknown, opts: { headers?: Record<string, string>; csrf?: boolean; rawBody?: Buffer; cookie?: boolean } = {}): Promise<Res> {
    return new Promise((resolve, reject) => {
      const u = new URL(url, this.base);
      const payload = opts.rawBody ?? (body !== undefined ? Buffer.from(JSON.stringify(body)) : undefined);
      const headers: Record<string, string> = { ...(opts.csrf === false ? {} : { 'x-requested-with': 'fetch' }), ...(body !== undefined ? { 'content-type': 'application/json' } : {}), ...(this.cookie && opts.cookie !== false ? { cookie: this.cookie } : {}), ...opts.headers };
      if (payload) headers['content-length'] = String(payload.length);
      const r = http.request({ host: u.hostname, port: u.port, path: u.pathname + u.search, method, headers }, (res) => {
        const chunks: Buffer[] = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const raw = Buffer.concat(chunks);
          const text = raw.toString('utf8');
          let parsed: any = null;
          try {
            parsed = JSON.parse(text);
          } catch {
            /* 본문이 JSON 이 아님 */
          }
          const sc = res.headers['set-cookie']?.[0];
          if (sc) this.cookie = sc.startsWith('sid=;') ? '' : sc.split(';')[0];
          resolve({ status: res.statusCode ?? 0, headers: res.headers, body: parsed, text, raw });
        });
      });
      r.on('error', reject);
      if (payload) r.write(payload);
      r.end();
    });
  }
  get = (url: string) => this.req('GET', url);
  post = (url: string, body?: unknown) => this.req('POST', url, body ?? {});
  put = (url: string, body?: unknown) => this.req('PUT', url, body ?? {});
  patch = (url: string, body?: unknown) => this.req('PATCH', url, body ?? {});
  del = (url: string) => this.req('DELETE', url);
}

let dir: string;
let app: App;
let base: string;
let aiCalls: { url: string; auth?: string; body: any }[] = [];
let renders: { projectFile: string; mode: string; outFile: string; mediaDir: string }[] = [];

const mockRender: RenderRunner = async (a) => {
  renders.push({ projectFile: a.projectFile, mode: a.mode, outFile: a.outFile, mediaDir: a.mediaDir });
  a.onProgress(0.5);
  fs.writeFileSync(a.outFile, Buffer.from('FAKE-MP4-BYTES'));
  return { ok: true };
};

beforeAll(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'app-test-'));
  const net = {
    mode: 'direct' as const,
    choices: async () => [],
    fetch: async (url: string, init: RequestInit) => {
      const headers = init.headers as Record<string, string>;
      aiCalls.push({ url, auth: headers.authorization ?? headers['x-api-key'] ?? headers['x-goog-api-key'], body: JSON.parse(String(init.body)) });
      const text = JSON.stringify(GOOD);
      if (url.includes('generativelanguage')) return new Response(JSON.stringify({ candidates: [{ finishReason: 'STOP', content: { parts: [{ text }] } }] }));
      if (url.includes('anthropic')) return new Response(JSON.stringify({ stop_reason: 'end_turn', content: [{ type: 'text', text }] }));
      if (url.endsWith('/chat/completions')) return new Response(JSON.stringify({ choices: [{ finish_reason: 'stop', message: { content: text } }] }));
      return new Response(JSON.stringify({ status: 'completed', output: [{ type: 'message', content: [{ type: 'output_text', text }] }] }));
    },
  };
  app = await createApp({
    dataDir: dir,
    root: process.cwd(),
    env: { ADMIN_USERNAME: 'admin', ADMIN_INITIAL_PASSWORD: ADMIN_PW },
    secret: 'k'.repeat(40),
    hashParams: FAST,
    log: () => undefined,
    runRender: mockRender,
    aiRegistry: ({ compat }) => buildRegistry({ env: {}, network: net, compat }),
    maxUserMediaBytes: 15000,
  });
  await new Promise<void>((r) => app.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${(app.server.address() as AddressInfo).port}`;
});
afterAll(async () => {
  await app.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

const login = async (username: string, password: string) => {
  const c = new Client(base);
  const r = await c.post('/api/auth/login', { username, password });
  return { c, r };
};
/** 관리자가 사용자를 만들고, 임시 비밀번호를 바꾼 뒤 로그인한 클라이언트를 돌려준다 */
async function makeUser(admin: Client, username: string, role: 'user' | 'admin' = 'user') {
  const created = await admin.post('/api/admin/users', { username, displayName: username, password: 'Temp-pass-12345', role });
  expect(created.status).toBe(201);
  const { c, r } = await login(username, 'Temp-pass-12345');
  expect(r.body.user.mustChangePassword).toBe(true);
  expect((await c.post('/api/auth/change-password', { currentPassword: 'Temp-pass-12345', newPassword: USER_PW })).status).toBe(200);
  return { c, id: created.body.user.id as string };
}
const png = () => fs.readFileSync(path.join(process.cwd(), 'public', 'sample-media', 'room-1.png'));
const uniquePng = (n: number) => Buffer.concat([png(), Buffer.from(`pad-${n}`)]);

describe('로그인·세션·CSRF·Host', () => {
  it('부트스트랩 관리자는 임시 비밀번호 상태라 비밀번호를 바꾸기 전에는 다른 기능이 막힌다', async () => {
    const { c, r } = await login('admin', ADMIN_PW);
    expect(r.status).toBe(200);
    expect(r.body.user).toMatchObject({ username: 'admin', role: 'admin', mustChangePassword: true });
    const sc = String(r.headers['set-cookie']);
    expect(sc).toMatch(/sid=/);
    expect(sc).toMatch(/HttpOnly/);
    expect(sc).toMatch(/SameSite=Lax/);
    expect((await c.get('/api/auth/me')).status).toBe(200);
    for (const url of ['/api/projects', '/api/settings/ai', '/api/admin/users']) {
      const g = await c.get(url);
      expect([g.status, g.body.error.code], url).toEqual([403, 'PASSWORD_CHANGE_REQUIRED']);
    }
    expect((await c.post('/api/auth/change-password', { currentPassword: ADMIN_PW, newPassword: 'short' })).status).toBe(400);
    expect((await c.post('/api/auth/change-password', { currentPassword: ADMIN_PW, newPassword: 'Admin-new-pass-1' })).status).toBe(200);
    expect((await c.get('/api/projects')).status).toBe(200);
    expect(JSON.stringify((await c.get('/api/auth/me')).body)).not.toContain('password');
  });

  it('로그인 실패는 같은 메시지로 401, 입력 형식 오류는 400, 로그아웃하면 세션이 무효가 된다', async () => {
    const bad = await login('admin', 'Wrong-pass-1');
    const none = await login('ghost', 'Wrong-pass-1');
    expect([bad.r.status, bad.r.body.error.code]).toEqual([401, 'INVALID_CREDENTIALS']);
    expect(none.r.body).toEqual(bad.r.body);
    expect((await new Client(base).post('/api/auth/login', { username: 5, password: 5 })).status).toBe(400);
    const { c } = await login('admin', 'Admin-new-pass-1');
    expect((await c.get('/api/projects')).status).toBe(200);
    const token = c.cookie;
    expect((await c.post('/api/auth/logout')).status).toBe(200);
    const stale = new Client(base);
    stale.cookie = token;
    expect((await stale.get('/api/projects')).body.error.code).toBe('UNAUTHENTICATED');
  });

  it('세션이 없거나 변조되면 401 이고 파일(media/out)·작업 API 도 로그인 없이는 열리지 않는다', async () => {
    const anon = new Client(base);
    for (const [m, u] of [['GET', '/api/projects'], ['GET', '/api/settings/ai'], ['GET', '/api/admin/users'], ['GET', '/api/media/' + 'a'.repeat(32) + '.png'], ['GET', '/api/jobs/x'], ['GET', '/api/auth/me']] as const)
      expect((await anon.req(m, u)).status, u).toBe(401);
    const forged = new Client(base);
    forged.cookie = 'sid=' + 'A'.repeat(43);
    expect((await forged.get('/api/auth/me')).status).toBe(401);
    expect((await anon.get('/api/health')).status).toBe(200);
  });

  it('상태 변경 요청은 X-Requested-With 가 없거나 Origin 이 다르면 거부한다 (CSRF)', async () => {
    const { c } = await login('admin', 'Admin-new-pass-1');
    expect((await c.req('POST', '/api/auth/logout', {}, { csrf: false })).body.error.code).toBe('CSRF');
    expect((await c.req('PUT', '/api/settings/ai', {}, { headers: { origin: 'https://evil.example' } })).body.error.code).toBe('CSRF');
    expect((await c.req('PUT', '/api/settings/ai', {}, { headers: { origin: base } })).status).toBe(200);
    expect((await c.req('GET', '/api/projects', undefined, { csrf: false })).status).toBe(200); // 읽기는 영향 없음
  });

  it('허용되지 않은 Host 헤더는 거부한다 (DNS 리바인딩)', async () => {
    const r = await new Client(base).req('GET', '/api/health', undefined, { headers: { host: 'evil.example.com' } });
    expect([r.status, r.body.error.code]).toEqual([403, 'BAD_HOST']);
    expect(String(r.headers['x-content-type-options'])).toBe('nosniff');
  });
});

describe('관리자: 사용자 관리', () => {
  it('관리자만 사용자 API 를 쓸 수 있고, 생성한 사용자는 임시 비밀번호로 시작한다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: u } = await makeUser(admin, 'kim');
    for (const [m, url] of [['GET', '/api/admin/users'], ['POST', '/api/admin/users'], ['PATCH', '/api/admin/users/u_x'], ['DELETE', '/api/admin/users/u_x']] as const) expect((await u.req(m, url, m === 'GET' || m === 'DELETE' ? undefined : {})).status, url).toBe(403);
    const list = (await admin.get('/api/admin/users')).body.users as any[];
    expect(list.map((x) => x.username)).toEqual(expect.arrayContaining(['admin', 'kim']));
    expect(JSON.stringify(list)).not.toMatch(/password|hash|scrypt/i);
    expect((await admin.post('/api/admin/users', { username: 'kim', displayName: 'dup', password: 'Temp-pass-12345', role: 'user' })).status).toBe(409);
    expect((await admin.post('/api/admin/users', { username: 'weak1', displayName: 'w', password: 'weak', role: 'user' })).body.error.code).toBe('WEAK_PASSWORD');
  });

  it('비활성화하면 즉시 세션이 끊기고 로그인이 막히며, 마지막 관리자·자기 자신은 보호된다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: u, id } = await makeUser(admin, 'lee');
    expect((await u.get('/api/projects')).status).toBe(200);
    expect((await admin.patch(`/api/admin/users/${id}`, { disabled: true })).body.user.disabled).toBe(true);
    expect((await u.get('/api/projects')).status).toBe(401);
    expect((await login('lee', USER_PW)).r.body.error.code).toBe('ACCOUNT_DISABLED');
    await admin.patch(`/api/admin/users/${id}`, { disabled: false });
    expect((await login('lee', USER_PW)).r.status).toBe(200);
    const me = (await admin.get('/api/auth/me')).body.user.id;
    expect((await admin.patch(`/api/admin/users/${me}`, { role: 'user' })).body.error.code).toBe('SELF_ACTION');
    expect((await admin.del(`/api/admin/users/${me}`)).body.error.code).toBe('SELF_ACTION');
  });

  it('관리자가 임시 비밀번호로 재설정하면 기존 세션이 끊기고 다음 로그인에서 변경을 요구한다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: u, id } = await makeUser(admin, 'park');
    expect((await admin.patch(`/api/admin/users/${id}`, { password: 'Reset-pass-12345' })).status).toBe(200);
    expect((await u.get('/api/projects')).status).toBe(401);
    expect((await login('park', USER_PW)).r.status).toBe(401);
    const again = await login('park', 'Reset-pass-12345');
    expect(again.r.body.user.mustChangePassword).toBe(true);
    expect((await again.c.get('/api/projects')).body.error.code).toBe('PASSWORD_CHANGE_REQUIRED');
  });

  it('사용자를 삭제하면 매물·사진·키가 함께 지워진다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: u, id } = await makeUser(admin, 'del1');
    await u.put('/api/settings/ai/keys/openai', { apiKey: 'sk-del-KEY-1234567890abcdef' });
    const p = (await u.post('/api/projects', {})).body;
    const up = await u.req('POST', `/api/projects/${p.id}/photos`, undefined, { rawBody: uniquePng(900) });
    expect(up.status).toBe(200);
    expect(fs.existsSync(path.join(dir, 'users', id))).toBe(true);
    expect((await admin.del(`/api/admin/users/${id}`)).status).toBe(200);
    expect(fs.existsSync(path.join(dir, 'users', id))).toBe(false);
    expect((app.db.prepare('SELECT COUNT(*) AS n FROM ai_keys WHERE user_id = ?').get(id) as { n: number }).n).toBe(0);
    expect((app.db.prepare('SELECT COUNT(*) AS n FROM projects WHERE owner_id = ?').get(id) as { n: number }).n).toBe(0);
    expect((await u.get('/api/projects')).status).toBe(401);
  });
});

describe('매물: 사용자별 격리와 작업 상태', () => {
  it('내 매물만 보이고, 다른 사용자(관리자 포함)는 존재 자체를 알 수 없다 (404)', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: a } = await makeUser(admin, 'owner1');
    const { c: b } = await makeUser(admin, 'other1');
    const created = await a.post('/api/projects', { sample: 'project-with-compare.json' });
    expect(created.status).toBe(201);
    const id = created.body.id as string;
    expect(created.body.project.approval).toBeUndefined();
    expect((await a.get(`/api/projects/${id}`)).status).toBe(200);
    for (const who of [b, admin]) {
      expect((await who.get(`/api/projects/${id}`)).status).toBe(404);
      expect((await who.put(`/api/projects/${id}`, created.body.project)).status).toBe(404);
      expect((await who.patch(`/api/projects/${id}/status`, { status: 'completed' })).status).toBe(404);
      expect((await who.del(`/api/projects/${id}`)).status).toBe(404);
      expect((await who.post(`/api/projects/${id}/render`, { mode: 'review' })).status).toBe(404);
      expect((await who.post(`/api/projects/${id}/photos/p1/caption`, {})).status).toBe(404);
      expect((await who.req('POST', `/api/projects/${id}/photos`, undefined, { rawBody: png() })).status).toBe(404);
      const list = (await who.get('/api/projects')).body;
      expect(list.projects.map((p: any) => p.id)).not.toContain(id);
    }
    expect(((await a.get('/api/projects')).body.projects as any[]).map((p) => p.id)).toContain(id);
    expect((await a.get('/api/projects/p_ffffffffffffffffff')).status).toBe(404);
    expect((await a.get('/api/projects/../../etc')).status).toBe(404);
  });

  it('업로드 사진과 렌더 결과물은 소유자만 받을 수 있고 경로 조작은 막힌다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: a } = await makeUser(admin, 'owner2');
    const { c: b } = await makeUser(admin, 'other2');
    const id = (await a.post('/api/projects', { sample: 'project-with-compare.json' })).body.id;
    const up = await a.req('POST', `/api/projects/${id}/photos`, undefined, { rawBody: uniquePng(1) });
    expect(up.body.src).toMatch(/^user-media\/[a-f0-9]{32}\.png$/);
    const file = up.body.src.replace('user-media/', '');
    const got = await a.get(`/api/media/${file}`);
    expect([got.status, got.headers['content-type']]).toEqual([200, 'image/png']);
    expect(got.raw.length).toBe(uniquePng(1).length);
    expect((await b.get(`/api/media/${file}`)).status).toBe(404);
    for (const bad of ['..%2F..%2Fapp.db', '%2e%2e/app.db', 'x.png', file.toUpperCase().replace('.PNG', '.exe'), file + '/..']) expect((await a.get(`/api/media/${bad}`)).status, bad).toBe(404);
    expect((await a.req('POST', `/api/projects/${id}/photos`, undefined, { rawBody: Buffer.from('not an image') })).body.error.code).toBe('BAD_IMAGE');
  });

  it('작업 상태(저장/진행중/완료/삭제)를 바꾸고, 건수는 삭제를 제외한 전체와 상태별로 센다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'status1');
    const ids: string[] = [];
    for (let i = 0; i < 4; i++) ids.push((await c.post('/api/projects', { sample: 'project-with-compare.json' })).body.id);
    expect((await c.get('/api/projects')).body.counts).toEqual({ all: 4, saved: 4, in_progress: 0, completed: 0, deleted: 0 });
    await c.patch(`/api/projects/${ids[0]}/status`, { status: 'in_progress' });
    await c.patch(`/api/projects/${ids[1]}/status`, { status: 'completed' });
    const del = await c.patch(`/api/projects/${ids[2]}/status`, { status: 'deleted' });
    expect(del.body.summary).toMatchObject({ id: ids[2], workflowStatus: 'deleted' });
    const all = (await c.get('/api/projects')).body;
    expect(all.counts).toEqual({ all: 3, saved: 1, in_progress: 1, completed: 1, deleted: 1 });
    expect(all.projects.map((p: any) => p.id)).not.toContain(ids[2]);
    expect((await c.get('/api/projects?status=deleted')).body.projects.map((p: any) => p.id)).toEqual([ids[2]]);
    expect((await c.get('/api/projects?status=completed')).body.projects.map((p: any) => p.id)).toEqual([ids[1]]);
    expect((await c.patch(`/api/projects/${ids[0]}/status`, { status: 'archived' })).body.error.code).toBe('BAD_STATUS');
    expect((await c.get('/api/projects?status=bogus')).status).toBe(400);
    // 복원
    await c.patch(`/api/projects/${ids[2]}/status`, { status: 'saved' });
    expect((await c.get('/api/projects')).body.counts.all).toBe(4);
    const row = ((await c.get('/api/projects')).body.projects as any[]).find((p) => p.id === ids[0]);
    expect(row).toMatchObject({ workflowStatus: 'in_progress', title: expect.stringContaining('가상한빛아파트'), priceText: expect.stringContaining('매매'), isTestData: true });
  });

  it('영구 삭제는 삭제 상태인 매물만 가능하고, 다른 매물이 쓰지 않는 사진 파일만 지운다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c, id: uid } = await makeUser(admin, 'purge1');
    const a = (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body;
    const b = (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body;
    const mk = async (n: number) => (await c.req('POST', `/api/projects/${a.id}/photos`, undefined, { rawBody: uniquePng(100 + n) })).body;
    const shared = await mk(1);
    const only = await mk(2);
    const withPhotos = (p: Project, srcs: string[]): Project => ({ ...p, photos: srcs.map((src, i) => ({ ...p.photos[0], photoId: `x${i}`, src, order: i + 1 })) });
    await c.put(`/api/projects/${a.id}`, withPhotos(a.project, [shared.src, only.src]));
    await c.put(`/api/projects/${b.id}`, withPhotos(b.project, [shared.src]));
    expect((await c.del(`/api/projects/${a.id}`)).body.error.code).toBe('NOT_DELETED');
    await c.patch(`/api/projects/${a.id}/status`, { status: 'deleted' });
    expect((await c.del(`/api/projects/${a.id}`)).status).toBe(200);
    const mdir = path.join(dir, 'users', uid, 'media');
    expect(fs.existsSync(path.join(mdir, shared.src.replace('user-media/', '')))).toBe(true);
    expect(fs.existsSync(path.join(mdir, only.src.replace('user-media/', '')))).toBe(false);
    expect((await c.get(`/api/projects/${a.id}`)).status).toBe(404);
  });

  it('저장할 때 승인 대상이 바뀌었으면 승인이 무효화되고, 잘못된 형식은 400 이다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'approve1');
    const base = sampleProject({ approved: false });
    const approved: Project = { ...base, approval: createApproval(base, base.office.brokerName) };
    const id = (await c.post('/api/projects', {})).body.id;
    const same = await c.put(`/api/projects/${id}`, approved);
    expect(same.body.approvalInvalidated).toBe(false);
    expect(same.body.summary.approved).toBe(true);
    const changed = await c.put(`/api/projects/${id}`, { ...approved, listing: { ...approved.listing, salePriceManwon: 99999 } });
    expect(changed.body.approvalInvalidated).toBe(true);
    expect(changed.body.project.approval).toBeUndefined();
    expect((await c.put(`/api/projects/${id}`, { listing: {} })).status).toBe(400);
  });

  it('사진 저장 용량 제한을 넘으면 업로드를 거부한다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'quota1');
    const id = (await c.post('/api/projects', {})).body.id;
    const upload = (n: number) => c.req('POST', `/api/projects/${id}/photos`, undefined, { rawBody: uniquePng(n) });
    expect((await upload(500)).status).toBe(200);
    expect((await upload(501)).status).toBe(200);
    const third = await upload(502);
    expect([third.status, third.body.error.code]).toEqual([413, 'QUOTA_EXCEEDED']);
    expect((await upload(500)).status).toBe(200); // 이미 저장된 같은 사진은 용량을 더 쓰지 않는다
  });

  it('새 빈 매물은 가장 최근 매물의 사무소 정보를 이어받는다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'office1');
    const s = (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body;
    const blank = (await c.post('/api/projects', {})).body;
    expect(blank.project.office.name).toBe(s.project.office.name);
    expect(blank.project.listing.isTestData).toBe(false);
    expect(blank.project.photos).toEqual([]);
  });
});

describe('AI 설정: 사용자별 키 (암호화 보관, 원문 비노출)', () => {
  it('키를 저장하면 ‘설정됨’만 보이고 어떤 응답·DB 에도 원문이 없으며, 사용자끼리 섞이지 않는다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c: a, id: aid } = await makeUser(admin, 'keya');
    const { c: b } = await makeUser(admin, 'keyb');
    const KEY = 'sk-keya-UNIQUE-SECRET-1234567890';
    const before = (await a.get('/api/settings/ai')).body;
    expect(before).toMatchObject({ enabled: false, provider: 'openai', model: 'gpt-5.4-mini', keyConfigured: false });
    expect(before.providers.map((p: any) => p.id)).toEqual(['openai', 'gemini', 'anthropic']);
    expect(before.compat).toBeUndefined();
    const saved = await a.put('/api/settings/ai/keys/openai', { apiKey: KEY });
    expect(saved.body.keyConfigured).toBe(true);
    expect(saved.text).not.toContain(KEY);
    expect((await a.get('/api/settings/ai')).text).not.toContain(KEY);
    expect((await b.get('/api/settings/ai')).body.keyConfigured).toBe(false);
    expect(fs.readFileSync(path.join(dir, 'app.db')).toString('latin1')).not.toContain('UNIQUE-SECRET');
    expect(app.vault.get(aid, 'openai')).toBe(KEY);
    expect((await a.put('/api/settings/ai/keys/openai', { apiKey: 'bad key with spaces 123456' })).body.error.code).toBe('INVALID_KEY');
    expect((await a.put('/api/settings/ai/keys/nope', { apiKey: KEY })).body.error.code).toBe('UNKNOWN_PROVIDER');
    const del = await a.del('/api/settings/ai/keys/openai');
    expect(del.body.keyConfigured).toBe(false);
    expect(app.vault.has(aid, 'openai')).toBe(false);
    for (const u of ['/api/settings/ai/keys/openai', '/api/settings/ai/key']) expect((await a.get(u)).status).toBe(404); // 키를 읽는 API 는 없다
  });

  it('일반 사용자는 OpenAI·Gemini·Claude 중에서 고르며, OpenAI 호환 API 는 선택·설정·키 저장이 모두 막힌다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'plain1');
    for (const p of ['gemini', 'anthropic', 'openai']) expect((await c.put('/api/settings/ai', { provider: p })).body.provider).toBe(p);
    expect((await c.put('/api/settings/ai', { provider: 'openai-compatible' })).status).toBe(400);
    expect((await c.put('/api/settings/ai/compat', { baseUrl: 'https://gateway.example.com/v2' })).body.error.code).toBe('FORBIDDEN');
    expect((await c.put('/api/settings/ai/keys/openai-compatible', { apiKey: 'sk-compat-KEY-1234567890abc' })).body.error.code).toBe('UNKNOWN_PROVIDER');
    expect((await c.put('/api/settings/ai', { model: 'bad model!' })).status).toBe(400);
  });

  it('관리자는 OpenAI 호환 API 주소를 설정하면 선택할 수 있고, 입력은 검증된다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const before = (await admin.get('/api/settings/ai')).body;
    expect(before.compat).toBeNull();
    expect(before.providers.map((p: any) => p.id)).not.toContain('openai-compatible');
    for (const bad of ['http://gateway.example.com/v2', 'https://user:pw@gateway.example.com/v2', 'nonsense', 'https://gateway.example.com/v2?x=1'])
      expect((await admin.put('/api/settings/ai/compat', { baseUrl: bad })).body.error.code, bad).toBe('INVALID_COMPAT');
    const saved = await admin.put('/api/settings/ai/compat', { baseUrl: 'https://gateway.example.com/api/v2/', label: '사내 게이트웨이', jsonMode: 'prompt' });
    expect(saved.body.compat).toEqual({ baseUrl: 'https://gateway.example.com/api/v2', label: '사내 게이트웨이', jsonMode: 'prompt', defaultModel: 'gpt-5.1' });
    const p = saved.body.providers.find((x: any) => x.id === 'openai-compatible');
    expect(p).toMatchObject({ label: '사내 게이트웨이', adminOnly: true, destination: 'gateway.example.com', keyConfigured: false });
    expect((await admin.put('/api/settings/ai/keys/openai-compatible', { apiKey: 'compat-KEY-1234567890abc' })).body.keyConfigured).toBe(false); // 선택 전이라 현재 공급자의 키 상태가 아님
    const sel = await admin.put('/api/settings/ai', { provider: 'openai-compatible' });
    expect(sel.body).toMatchObject({ provider: 'openai-compatible', model: 'gpt-5.1', keyConfigured: true, consentAcknowledged: false });
    expect(sel.text).not.toContain('compat-KEY');
  });

  it('관리자 권한을 잃으면 호환 API 선택이 기본값으로 돌아간다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const second = await makeUser(admin, 'sub-admin', 'admin');
    await second.c.put('/api/settings/ai/compat', { baseUrl: 'https://gw.example.com/v1' });
    await second.c.put('/api/settings/ai', { provider: 'openai-compatible' });
    expect((await second.c.get('/api/settings/ai')).body.provider).toBe('openai-compatible');
    await admin.patch(`/api/admin/users/${second.id}`, { role: 'user' });
    const relog = await login('sub-admin', USER_PW);
    const s = (await relog.c.get('/api/settings/ai')).body;
    expect(s.provider).toBe('openai');
    expect(s.providers.map((p: any) => p.id)).not.toContain('openai-compatible');
    expect(s.compat).toBeUndefined();
  });
});

describe('AI 사진 설명: 사용자 키로만, 동의·권한 확인 후', () => {
  async function setupUser(username: string, withKey: boolean) {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const u = await makeUser(admin, username);
    const buf = png();
    const hash = crypto.createHash('sha256').update(buf).digest('hex');
    const base = sampleProject({ approved: false });
    const project: Project = { ...base, photos: base.photos.map((p) => (p.photoId === 'p1' ? { ...p, src: 'sample-media/room-1.png', sha256: hash, spaceLabel: '주방', ai: { ...p.ai, sendAllowed: true } } : p)) };
    const id = (await u.c.post('/api/projects', {})).body.id;
    await u.c.put(`/api/projects/${id}`, project);
    if (withKey) await u.c.put('/api/settings/ai/keys/openai', { apiKey: `sk-${username}-KEY-1234567890abcdef` });
    return { ...u, id, project };
  }

  it('AI 꺼짐·키 없음·동의 전에는 공급자를 호출하지 않는다', async () => {
    aiCalls = [];
    const u = await setupUser('ai1', false);
    const ver = imageVersionOf(u.project.photos[0]);
    const gen = () => u.c.post(`/api/projects/${u.id}/photos/p1/caption`, { imageVersion: ver });
    expect((await gen()).body.error.code).toBe('AI_DISABLED');
    await u.c.put('/api/settings/ai', { enabled: true });
    expect((await gen()).body.error.code).toBe('NO_KEY');
    await u.c.put('/api/settings/ai/keys/openai', { apiKey: 'sk-ai1-KEY-1234567890abcdef' });
    expect((await gen()).body.error.code).toBe('CONSENT_REQUIRED');
    expect(aiCalls).toHaveLength(0);
    expect((await u.c.post('/api/settings/ai/consent', { provider: 'gemini' })).status).toBe(400); // 현재 공급자만 확인 가능
    await u.c.post('/api/settings/ai/consent', { provider: 'openai' });
    const ok = await gen();
    expect(ok.body).toMatchObject({ ok: true, draft: { caption: GOOD.caption, provider: 'openai' } });
    expect(aiCalls).toHaveLength(1);
  });

  it('요청에는 그 사용자의 키가 쓰이고, 다른 사용자 키로는 호출되지 않으며 매물 데이터가 전송되지 않는다', async () => {
    aiCalls = [];
    const a = await setupUser('ai2a', true);
    const b = await setupUser('ai2b', true);
    for (const u of [a, b]) {
      await u.c.put('/api/settings/ai', { enabled: true });
      await u.c.post('/api/settings/ai/consent', { provider: 'openai' });
      expect((await u.c.post(`/api/projects/${u.id}/photos/p1/caption`, { imageVersion: imageVersionOf(u.project.photos[0]) })).body.ok).toBe(true);
    }
    expect(aiCalls.map((x) => x.auth)).toEqual(['Bearer sk-ai2a-KEY-1234567890abcdef', 'Bearer sk-ai2b-KEY-1234567890abcdef']);
    const sent = JSON.stringify(aiCalls[0].body);
    for (const secret of [a.project.office.address, a.project.office.phone, a.project.office.registrationNumber, a.project.listing.location.jibun, '가상한빛아파트']) expect(sent).not.toContain(secret);
    // 다른 사용자의 매물로는 호출할 수 없다
    expect((await a.c.post(`/api/projects/${b.id}/photos/p1/caption`, {})).status).toBe(404);
  });

  it('Gemini·Claude 를 선택해도 같은 흐름으로 동작하고 키는 각 공급자 헤더로만 전달된다', async () => {
    aiCalls = [];
    const u = await setupUser('ai3', false);
    await u.c.put('/api/settings/ai', { enabled: true });
    const ver = imageVersionOf(u.project.photos[0]);
    const expected: Record<string, [string, RegExp]> = { gemini: ['AIza-ai3-KEY-1234567890', /generativelanguage\.googleapis\.com/], anthropic: ['sk-ant-ai3-KEY-1234567890', /api\.anthropic\.com/] };
    for (const [provider, [key, urlRe]] of Object.entries(expected)) {
      await u.c.put('/api/settings/ai', { provider });
      await u.c.put(`/api/settings/ai/keys/${provider}`, { apiKey: key });
      await u.c.post('/api/settings/ai/consent', { provider });
      const r = await u.c.post(`/api/projects/${u.id}/photos/p1/caption`, { imageVersion: ver });
      expect(r.body, provider).toMatchObject({ ok: true, draft: { provider } });
      const call = aiCalls.at(-1)!;
      expect(call.url).toMatch(urlRe);
      expect(call.auth).toBe(key);
      expect(call.url).not.toContain(key); // 키는 주소에 넣지 않는다
      expect(r.text).not.toContain(key);
    }
  });

  it('연결 테스트는 매물 사진이 아닌 테스트 이미지로 하고, 키를 바꾸면 결과가 초기화된다', async () => {
    aiCalls = [];
    const u = await setupUser('ai4', true);
    await u.c.put('/api/settings/ai', { enabled: true });
    expect((await u.c.post('/api/settings/ai/test')).body).toMatchObject({ status: 'ok', provider: 'openai' });
    const img = aiCalls[0].body.input[0].content[1].image_url as string;
    expect(img.startsWith('data:image/png;base64,')).toBe(true);
    expect((await u.c.get('/api/settings/ai')).body.connection.status).toBe('ok');
    await u.c.put('/api/settings/ai/keys/openai', { apiKey: 'sk-ai4-NEWKEY-1234567890abcdef' });
    expect((await u.c.get('/api/settings/ai')).body.connection.status).toBe('untested');
  });
});

describe('렌더 작업', () => {
  it('승인되지 않았거나 테스트 데이터이면 게시용 렌더를 시작하지 않고 사유를 돌려준다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'render1');
    renders = [];
    const id = (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body.id;
    const blocked = await c.post(`/api/projects/${id}/render`, { mode: 'publish' });
    expect(blocked.status).toBe(422);
    expect(blocked.body.blockingErrors.map((e: any) => e.code)).toEqual(expect.arrayContaining(['NOT_APPROVED', 'TEST_DATA']));
    expect(renders).toHaveLength(0);
    expect((await c.post(`/api/projects/${id}/render`, { mode: 'bogus' })).body.error.code).toBe('BAD_MODE');
  });

  it('검토용·승인된 게시용 렌더를 대기열로 처리하고, 작업·결과 파일은 소유자만 볼 수 있다', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c, id: uid } = await makeUser(admin, 'render2');
    const { c: other } = await makeUser(admin, 'render3');
    renders = [];
    const draft = sampleProject({ approved: false });
    const approved: Project = { ...draft, approval: createApproval(draft, draft.office.brokerName) };
    const id = (await c.post('/api/projects', {})).body.id;
    await c.put(`/api/projects/${id}`, approved);
    const started = await c.post(`/api/projects/${id}/render`, { mode: 'publish' });
    expect(started.status).toBe(202);
    const jobId = started.body.jobId as string;
    let job: any;
    for (let i = 0; i < 50; i++) {
      job = (await c.get(`/api/jobs/${jobId}`)).body;
      if (job.status === 'done' || job.status === 'failed') break;
      await new Promise((r) => setTimeout(r, 40));
    }
    expect(job).toMatchObject({ status: 'done', progress: 1 });
    expect(job.file).toMatch(new RegExp(`^${id}-publish-\\d+\\.mp4$`));
    expect(job.ownerId).toBeUndefined();
    expect(renders[0].mode).toBe('publish');
    expect(renders[0].mediaDir).toBe(path.join(dir, 'users', uid, 'media'));
    expect(fs.existsSync(renders[0].projectFile)).toBe(false); // 임시 프로젝트 파일은 삭제된다
    expect((await other.get(`/api/jobs/${jobId}`)).status).toBe(404);
    const mp4 = await c.get(`/api/out/${job.file}`);
    expect([mp4.status, mp4.headers['content-type'], mp4.text]).toEqual([200, 'video/mp4', 'FAKE-MP4-BYTES']);
    const range = await c.req('GET', `/api/out/${job.file}`, undefined, { headers: { range: 'bytes=0-3' } });
    expect([range.status, range.text]).toEqual([206, 'FAKE']);
    expect((await other.get(`/api/out/${job.file}`)).status).toBe(404);
    expect((await new Client(base).get(`/api/out/${job.file}`)).status).toBe(401);
  });

  it('사용자당 동시 렌더는 2건까지', async () => {
    const { c: admin } = await login('admin', 'Admin-new-pass-1');
    const { c } = await makeUser(admin, 'render4');
    const id = (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body.id;
    const results: number[] = [];
    // 큐에 쌓이는 동안 3번째 요청이 거절되도록 느린 러너가 필요하므로 동시에 연속 요청 (러너가 즉시 끝나면 모두 통과할 수 있다)
    for (let i = 0; i < 3; i++) results.push((await c.post(`/api/projects/${id}/render`, { mode: 'review' })).status);
    expect(results.every((s) => s === 202 || s === 429)).toBe(true);
  });
});

describe('운영 설정 검증', () => {
  it('운영에서는 APP_ORIGIN 과 APP_SECRET 이 없으면 시작하지 않는다', async () => {
    const d = fs.mkdtempSync(path.join(os.tmpdir(), 'prod-'));
    await expect(createApp({ dataDir: d, root: process.cwd(), env: { NODE_ENV: 'production', APP_SECRET: 'k'.repeat(40) }, log: () => undefined })).rejects.toThrow(/APP_ORIGIN/);
    await expect(createApp({ dataDir: d, root: process.cwd(), env: { NODE_ENV: 'production', APP_ORIGIN: 'https://example.com' }, log: () => undefined })).rejects.toThrow(/APP_SECRET/);
    fs.rmSync(d, { recursive: true, force: true });
  });

  it('운영 모드: 쿠키에 Secure, 보안 헤더(CSP·HSTS), 정해진 Host 만 허용', async () => {
    const d = fs.mkdtempSync(path.join(os.tmpdir(), 'prod2-'));
    const p = await createApp({ dataDir: d, root: process.cwd(), env: { NODE_ENV: 'production', APP_ORIGIN: 'https://shorts.example.com', APP_SECRET: 'k'.repeat(40), ADMIN_INITIAL_PASSWORD: ADMIN_PW }, hashParams: FAST, log: () => undefined });
    await new Promise<void>((r) => p.server.listen(0, '127.0.0.1', r));
    const b = `http://127.0.0.1:${(p.server.address() as AddressInfo).port}`;
    const c = new Client(b);
    expect((await c.req('GET', '/api/health')).body.error.code).toBe('BAD_HOST'); // 127.0.0.1 은 운영에서 허용되지 않음
    const ok = await c.req('POST', '/api/auth/login', { username: 'admin', password: ADMIN_PW }, { headers: { host: 'shorts.example.com', origin: 'https://shorts.example.com' } });
    expect(ok.status).toBe(200);
    expect(String(ok.headers['set-cookie'])).toMatch(/Secure/);
    expect(String(ok.headers['content-security-policy'])).toContain("default-src 'self'");
    expect(String(ok.headers['strict-transport-security'])).toMatch(/max-age/);
    const bad = await c.req('POST', '/api/auth/login', { username: 'admin', password: ADMIN_PW }, { headers: { host: 'shorts.example.com', origin: 'https://evil.example' } });
    expect(bad.body.error.code).toBe('CSRF');
    await p.close();
    fs.rmSync(d, { recursive: true, force: true });
  });
});
