import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import sharp from 'sharp';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import type { IntakeResult } from '../../src/lib/ai/intake';
import { sampleProject } from '../../src/lib/samples';
import type { Project } from '../../src/lib/schema';
import { createApp, type App } from '../app';
import { buildRegistry } from './registry';

const FAST = { N: 1024, r: 8, p: 1, maxmem: 64 * 1024 * 1024 };
const NOTE = '엠베시애비뉴빌 동빙고동1-70 302호\n전용 68평\n방4화3\n주차2대\n(월세: 보증금2억/1200)/즉시입주\n관리비 50만원\n문의 010-1234-5678';
const KEY = 'sk-intake-test-KEY-0123456789abcdef';

const INTAKE: IntakeResult = {
  propertyType: 'UNKNOWN',
  sido: '서울특별시',
  sigungu: '용산구',
  legalDong: '동빙고동',
  jibun: '1-70',
  complexName: '엠베시애비뉴빌',
  buildingDong: null,
  addressInferred: true,
  area: { text: '전용 68평', value: 68, unit: '평', isExclusive: true },
  rooms: 4,
  bathrooms: 3,
  parkingSpaces: 2,
  offers: [{ kind: 'MONTHLY_RENT', text: '(월세: 보증금2억/1200)', priceManwon: null, depositManwon: 20000, monthlyRentManwon: 1200 }],
  maintenanceFee: { text: '관리비 50만원', monthlyKrw: 500000 },
  moveIn: { text: '즉시입주', kind: 'IMMEDIATE', date: null },
  photoFacts: [],
  notes: [],
};

class Client {
  cookie = '';
  constructor(private readonly base: string) {}
  req(method: string, url: string, body?: unknown): Promise<{ status: number; body: any; text: string }> {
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
          resolve({ status: res.statusCode ?? 0, body: parsed, text });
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
}

let dir: string;
let app: App;
let base: string;
let sent: any[] = [];
let intakeReply: () => string = () => JSON.stringify(INTAKE);
let captionReply: () => object = () => ({ caption: '욕실 세면대와 거울', description: '욕실에 세면대가 있습니다.', needsReview: false, reviewReason: null, spaceLabel: '욕실', noteFactsUsed: ['욕실 3개', '지어낸 사실'] });

beforeAll(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'intake-test-'));
  const net = {
    mode: 'direct' as const,
    choices: async () => [],
    fetch: async (_url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      sent.push(body);
      const text = body.text.format.name === 'listing_intake' ? intakeReply() : JSON.stringify(captionReply());
      return new Response(JSON.stringify({ status: 'completed', output: [{ type: 'message', content: [{ type: 'output_text', text }] }] }));
    },
  };
  app = await createApp({
    dataDir: dir,
    root: process.cwd(),
    env: { ADMIN_USERNAME: 'admin', ADMIN_INITIAL_PASSWORD: 'Admin-pass-1234' },
    secret: 'k'.repeat(40),
    hashParams: FAST,
    log: () => undefined,
    aiRegistry: ({ compat }) => buildRegistry({ env: {}, network: net, compat }),
  });
  await new Promise<void>((r) => app.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${(app.server.address() as AddressInfo).port}`;
});
afterAll(async () => {
  await app.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

let n = 0;
async function newUser(opts: { ai?: boolean } = { ai: true }) {
  const admin = new Client(base);
  let r = await admin.post('/api/auth/login', { username: 'admin', password: 'Admin-pass-1234' });
  if (r.body?.user?.mustChangePassword) await admin.post('/api/auth/change-password', { currentPassword: 'Admin-pass-1234', newPassword: 'Admin-new-pass-1' });
  else if (r.status !== 200) await admin.post('/api/auth/login', { username: 'admin', password: 'Admin-new-pass-1' });
  const username = `in${++n}`;
  await admin.post('/api/admin/users', { username, displayName: username, password: 'Temp-pass-12345', role: 'user' });
  const c = new Client(base);
  await c.post('/api/auth/login', { username, password: 'Temp-pass-12345' });
  await c.post('/api/auth/change-password', { currentPassword: 'Temp-pass-12345', newPassword: 'User-pass-12345' });
  if (opts.ai) {
    await c.put('/api/settings/ai/keys/openai', { apiKey: KEY });
    await c.put('/api/settings/ai', { enabled: true });
  }
  return c;
}

describe('매물 메모 분석 (텍스트 전송 동의·연락처 제거·검증)', () => {
  it('AI 가 꺼져 있거나 키가 없으면 보내지 않는다', async () => {
    sent = [];
    const off = await newUser({ ai: false });
    expect((await off.post('/api/intake/analyze', { text: NOTE })).body.error.code).toBe('AI_DISABLED');
    await off.put('/api/settings/ai', { enabled: true });
    expect((await off.post('/api/intake/analyze', { text: NOTE })).body.error.code).toBe('NO_KEY');
    expect(sent).toHaveLength(0);
  });

  it('텍스트 전송 동의 없이는 메모를 보내지 않고, 사진 전송 동의로는 대신할 수 없다', async () => {
    sent = [];
    const c = await newUser();
    expect((await c.get('/api/settings/ai')).body).toMatchObject({ consentAcknowledged: false, textConsentAcknowledged: false });
    const blocked = await c.post('/api/intake/analyze', { text: NOTE });
    expect([blocked.status, blocked.body.error.code]).toEqual([409, 'TEXT_CONSENT_REQUIRED']);
    await c.post('/api/settings/ai/consent', { provider: 'openai' }); // 사진 동의
    expect((await c.post('/api/intake/analyze', { text: NOTE })).body.error.code).toBe('TEXT_CONSENT_REQUIRED');
    expect(sent).toHaveLength(0);
    const ack = await c.post('/api/settings/ai/consent', { provider: 'openai', kind: 'text' });
    expect(ack.body).toMatchObject({ consentAcknowledged: true, textConsentAcknowledged: true });
  });

  it('동의 후: 연락처는 지우고 메모만 보내며(사진·키 없음), 결과는 미리보기로만 돌려준다', async () => {
    sent = [];
    const c = await newUser();
    await c.post('/api/settings/ai/consent', { provider: 'openai', kind: 'text' });
    const r = await c.post('/api/intake/analyze', { text: NOTE });
    expect(r.status).toBe(200);
    expect(sent).toHaveLength(1);
    const body = sent[0];
    expect(body.store).toBe(false);
    expect(body.tools).toBeUndefined();
    const msg = JSON.stringify(body.input);
    expect(msg).toContain('동빙고동1-70');
    expect(msg).not.toContain('010-1234-5678');
    expect(msg).toContain('[연락처]');
    expect(msg).not.toContain('input_image');
    expect(r.text).not.toContain(KEY);
    expect(r.body.preview.contactsRedacted).toBe(true);
    const f = (p: string) => r.body.preview.fields.find((x: any) => x.path === p);
    expect(f('listing.monthlyDepositManwon')).toMatchObject({ value: 20000, defaultChecked: true });
    expect(f('listing.exclusiveAreaM2')).toMatchObject({ value: 224.79, basis: 'converted' });
    expect(f('listing.location.sido')).toMatchObject({ basis: 'inferred', defaultChecked: false });
    // 분석만으로는 매물이 만들어지지 않는다
    expect((await c.get('/api/projects')).body.projects).toHaveLength(0);
  });

  it('공급자를 바꾸면 텍스트 전송 동의도 다시 받는다', async () => {
    const c = await newUser();
    await c.post('/api/settings/ai/consent', { provider: 'openai', kind: 'text' });
    await c.put('/api/settings/ai', { provider: 'gemini' });
    expect((await c.get('/api/settings/ai')).body.textConsentAcknowledged).toBe(false);
  });

  it('잘못된 모델 응답·빈 메모·너무 긴 메모는 거부한다', async () => {
    const c = await newUser();
    await c.post('/api/settings/ai/consent', { provider: 'openai', kind: 'text' });
    intakeReply = () => '이건 JSON 이 아닙니다';
    const notJson = await c.post('/api/intake/analyze', { text: NOTE });
    expect([notJson.body.error.code, notJson.body.error.message]).toEqual(['INVALID_RESPONSE', expect.stringContaining('JSON 형식')]);
    intakeReply = () => JSON.stringify([1, 2]);
    expect((await c.post('/api/intake/analyze', { text: NOTE })).body.error.code).toBe('INVALID_RESPONSE');
    // 설명 문장·코드 펜스로 감싼 JSON 은 읽는다
    intakeReply = () => '결과입니다:\n```json\n' + JSON.stringify(INTAKE) + '\n```';
    expect((await c.post('/api/intake/analyze', { text: NOTE })).status).toBe(200);
    intakeReply = () => JSON.stringify(INTAKE);
    expect((await c.post('/api/intake/analyze', { text: '   ' })).status).toBe(400);
    expect((await c.post('/api/intake/analyze', { text: 'a'.repeat(3001) })).status).toBe(400);
  });
});

describe('새 매물 만들기 (확인한 항목만 적용)', () => {
  it('체크한 항목만 들어가고, 중개의뢰·거래 상태·승인은 비어 있으며, 허용되지 않은 경로는 거부한다', async () => {
    const c = await newUser();
    await c.post('/api/settings/ai/consent', { provider: 'openai', kind: 'text' });
    const a = (await c.post('/api/intake/analyze', { text: NOTE })).body;
    const picked = a.preview.fields.filter((f: any) => f.defaultChecked).map((f: any) => ({ path: f.path, value: f.value }));
    const meta = { provider: a.provider, model: a.model, analyzedAt: a.analyzedAt };

    const created = await c.post('/api/projects', { intake: { fields: picked, photoFacts: a.preview.photoFacts.map((f: any) => ({ space: f.space, text: f.text })), notes: ['( 렌트가능)3천3백/1200년 2년선납'], meta } });
    expect(created.status).toBe(201);
    expect(created.body.project.intake.notes).toEqual(['( 렌트가능)3천3백/1200년 2년선납']);
    const l = created.body.project.listing;
    expect([l.dealType, l.monthlyDepositManwon, l.monthlyRentManwon, l.rooms, l.bathrooms, l.exclusiveAreaM2]).toEqual(['MONTHLY_RENT', 20000, 1200, 4, 3, 224.79]);
    expect(l.location).toMatchObject({ legalDong: '동빙고동', jibun: '1-70', complexName: '엠베시애비뉴빌', sido: '' });
    expect(l.brokerageRequest.confirmed).toBe(false);
    expect(l.status).toBe('UNKNOWN');
    expect(created.body.project.approval).toBeUndefined();
    expect(created.body.project.intake.photoFacts.map((f: any) => f.text)).toEqual(expect.arrayContaining(['욕실 3개', '방 4개']));
    expect(JSON.stringify(created.body.project)).not.toContain('010-1234'); // 원문 메모는 보관하지 않는다

    const forged = await c.post('/api/projects', { intake: { fields: [{ path: 'listing.status', value: 'AVAILABLE' }], photoFacts: [], meta } });
    expect([forged.status, forged.body.error.code]).toEqual([400, 'BAD_INTAKE']);
  });
});

describe('사진 AI 분석: 공간 라벨 제안 + 메모 사실', () => {
  it('메모에서 가져온 사실은 라벨이 맞는 것만 보내고, 지어낸 문장은 버리며, 사용하면 확인 필요로 만든다', async () => {
    sent = [];
    const c = await newUser();
    await c.post('/api/settings/ai/consent', { provider: 'openai' });
    const photoBytes = await sharp(fs.readFileSync(path.join(process.cwd(), 'public', 'sample-media', 'room-1.png'))).jpeg().toBuffer();
    const pid = (await c.post('/api/projects', {})).body.id as string;
    const up = (await new Promise<any>((resolve, reject) => {
      const u = new URL(`/api/projects/${pid}/photos`, base);
      const r = http.request({ host: u.hostname, port: u.port, path: u.pathname, method: 'POST', headers: { 'x-requested-with': 'fetch', cookie: c.cookie, 'content-length': String(photoBytes.length) } }, (res) => {
        const ch: Buffer[] = [];
        res.on('data', (x) => ch.push(x));
        res.on('end', () => resolve(JSON.parse(Buffer.concat(ch).toString('utf8'))));
      });
      r.on('error', reject);
      r.end(photoBytes);
    })) as { photoId: string; src: string; sha256: string };

    const proj: Project = sampleProject({ approved: false });
    const photo = { ...proj.photos[0], photoId: up.photoId, src: up.src, sha256: up.sha256, spaceLabel: '욕실' as const, order: 0, caption: '', description: '', ai: { ...proj.photos[0].ai, sendAllowed: true }, privacy: { ...proj.photos[0].privacy, status: 'CLEARED' as const, checked: { faces: true, mail: true, vehiclePlate: true, doorLock: true } } };
    const saved = await c.put(`/api/projects/${pid}`, { ...proj, photos: [photo], intake: { analyzedAt: 'x', provider: 'openai', model: 'm', photoFacts: [{ space: '욕실', text: '욕실 3개' }, { space: '침실', text: '방 4개' }] } });
    expect(saved.status).toBe(200);

    const v = (await c.get(`/api/projects/${pid}`)).body.project.photos[0];
    const { imageVersionOf } = await import('../../src/lib/ai/guard');
    const r = await c.post(`/api/projects/${pid}/photos/${up.photoId}/caption`, { imageVersion: imageVersionOf(v) });
    expect(r.status).toBe(200);
    const userText: string = sent.at(-1).input[0].content[0].text;
    expect(userText).toContain('사용자가 확인한 공간 라벨: 욕실');
    expect(userText).toContain('욕실 3개');
    expect(userText).not.toContain('방 4개'); // 다른 공간의 사실은 보내지 않는다
    expect(userText).not.toMatch(/동빙고|010-|서울|가상한빛/); // 주소·연락처·매물 정보 없음
    expect(r.body.draft).toMatchObject({ spaceLabel: '욕실', noteFactsUsed: ['욕실 3개'], needsReview: true });
    expect(r.body.draft.reviewReason).toContain('메모');
  });
});
