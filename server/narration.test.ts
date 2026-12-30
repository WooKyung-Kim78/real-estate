import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { createApp, type App } from './app';
import { wavSeconds } from './narration';

const FAST = { N: 1024, r: 8, p: 1, maxmem: 64 * 1024 * 1024 };
const KEY = 'sk-narration-test-KEY-0123456789abcdef';

/** 모의 음성: 22.05kHz 모노 16비트 WAV (길이는 초 단위) */
function wav(seconds: number, sr = 22050): Buffer {
  const data = Buffer.alloc(Math.round(seconds * sr) * 2);
  const h = Buffer.alloc(44);
  h.write('RIFF', 0);
  h.writeUInt32LE(36 + data.length, 4);
  h.write('WAVEfmt ', 8);
  h.writeUInt32LE(16, 16);
  h.writeUInt16LE(1, 20);
  h.writeUInt16LE(1, 22);
  h.writeUInt32LE(sr, 24);
  h.writeUInt32LE(sr * 2, 28);
  h.writeUInt16LE(2, 32);
  h.writeUInt16LE(16, 34);
  h.write('data', 36);
  h.writeUInt32LE(data.length, 40);
  return Buffer.concat([h, data]);
}

class Client {
  cookie = '';
  constructor(private readonly base: string) {}
  req(method: string, url: string, body?: unknown): Promise<{ status: number; body: any; headers: http.IncomingHttpHeaders; text: string }> {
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
          resolve({ status: res.statusCode ?? 0, body: parsed, headers: res.headers, text });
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
let sapiCalls = 0;
let speechCalls: { auth?: string; body: any }[] = [];

beforeAll(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'narr-test-'));
  app = await createApp({
    dataDir: dir,
    root: process.cwd(),
    env: { ADMIN_USERNAME: 'admin', ADMIN_INITIAL_PASSWORD: 'Admin-pass-1234' },
    secret: 'k'.repeat(40),
    hashParams: FAST,
    log: () => undefined,
    ttsPlatform: 'win32',
    ttsRunner: async (script, env) => {
      if (script.includes('GetInstalledVoices')) return 'Microsoft Heami Desktop|ko-KR\r\nMicrosoft Zira Desktop|en-US\r\n';
      sapiCalls++;
      fs.writeFileSync(env.NARR_OUT, wav(2 + (fs.readFileSync(env.NARR_IN, 'utf8').length % 3)));
      return '';
    },
    ttsFetch: async (_url, init) => {
      const h = init.headers as Record<string, string>;
      speechCalls.push({ auth: h.authorization, body: JSON.parse(String(init.body)) });
      return new Response(new Uint8Array(wav(3)), { status: 200, headers: { 'content-type': 'audio/wav' } });
    },
  });
  await new Promise<void>((r) => app.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${(app.server.address() as AddressInfo).port}`;
});
afterAll(async () => {
  await app.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

let n = 0;
async function newUser(withKey = false) {
  const admin = new Client(base);
  const r = await admin.post('/api/auth/login', { username: 'admin', password: 'Admin-pass-1234' });
  if (r.body?.user?.mustChangePassword) await admin.post('/api/auth/change-password', { currentPassword: 'Admin-pass-1234', newPassword: 'Admin-new-pass-1' });
  else if (r.status !== 200) await admin.post('/api/auth/login', { username: 'admin', password: 'Admin-new-pass-1' });
  const username = `na${++n}`;
  await admin.post('/api/admin/users', { username, displayName: username, password: 'Temp-pass-12345', role: 'user' });
  const c = new Client(base);
  await c.post('/api/auth/login', { username, password: 'Temp-pass-12345' });
  await c.post('/api/auth/change-password', { currentPassword: 'Temp-pass-12345', newPassword: 'User-pass-12345' });
  if (withKey) await c.put('/api/settings/ai/keys/openai', { apiKey: KEY });
  return c;
}
const sampleId = async (c: Client) => (await c.post('/api/projects', { sample: 'project-with-compare.json' })).body.id as string;

describe('음성·음악 목록', () => {
  it('내 PC 의 한국어 음성만 보여 주고, OpenAI 목소리는 키가 있을 때만 사용 가능하다. 내장 음악도 나온다', async () => {
    const c = await newUser();
    const v = (await c.get('/api/narration/voices')).body;
    expect(v.voices.find((x: any) => x.id === 'sapi:Microsoft Heami Desktop')).toMatchObject({ available: true, provider: 'sapi' });
    expect(v.voices.some((x: any) => x.id.includes('Zira'))).toBe(false); // 한국어가 아닌 음성은 제외
    expect(v.voices.find((x: any) => x.id === 'openai:alloy')).toMatchObject({ available: false });
    expect(v.openaiConsent).toBe(false);
    const k = await newUser(true);
    expect((await k.get('/api/narration/voices')).body.voices.find((x: any) => x.id === 'openai:alloy').available).toBe(true);
    expect((await c.get('/api/music')).body.tracks.map((t: any) => t.id)).toEqual(expect.arrayContaining(['bright-morning.wav', 'calm-evening.wav']));
  });
});

describe('아나운서 음성 만들기', () => {
  it('내 PC 음성으로 장면별 클립을 만들어 저장하고, 같은 문장은 다시 합성하지 않으며, 파일은 소유자만 받을 수 있다', async () => {
    const c = await newUser();
    const other = await newUser();
    const id = await sampleId(c);
    sapiCalls = 0;
    const r = await c.post(`/api/projects/${id}/narration`, { voice: 'sapi:Microsoft Heami Desktop' });
    expect(r.status).toBe(200);
    const nar = r.body.narration;
    expect(nar).toMatchObject({ enabled: true, voice: 'sapi:Microsoft Heami Desktop' });
    expect(nar.clips.length).toBe(r.body.scenes);
    expect(sapiCalls).toBe(r.body.scenes);
    expect(nar.clips.every((x: any) => /^user-media\/[a-f0-9]{32}\.wav$/.test(x.src) && x.seconds >= 2)).toBe(true);

    // 서버가 매물에 저장해 둔다
    const saved = (await c.get(`/api/projects/${id}`)).body.project;
    expect(saved.audio.narration.clips).toHaveLength(nar.clips.length);

    const file = nar.clips[0].src.replace('user-media/', '');
    const got = await c.get(`/api/media/${file}`);
    expect([got.status, got.headers['content-type']]).toEqual([200, 'audio/wav']);
    expect((await other.get(`/api/media/${file}`)).status).toBe(404);

    // 다시 만들면 이미 있는 클립을 재사용한다
    await c.post(`/api/projects/${id}/narration`, { voice: 'sapi:Microsoft Heami Desktop' });
    expect(sapiCalls).toBe(r.body.scenes);
  });

  it('낭독문(주소·금액)을 OpenAI 로 보내려면 사용자 확인이 필요하고, 확인 뒤에는 본인 키로 합성한다', async () => {
    const c = await newUser(true);
    const id = await sampleId(c);
    speechCalls = [];
    const blocked = await c.post(`/api/projects/${id}/narration`, { voice: 'openai:alloy' });
    expect([blocked.status, blocked.body.error.code]).toEqual([409, 'TEXT_CONSENT_REQUIRED']);
    expect(speechCalls).toHaveLength(0);

    expect((await c.post('/api/narration/consent', { provider: 'openai' })).body.openaiConsent).toBe(true);
    const ok = await c.post(`/api/projects/${id}/narration`, { voice: 'openai:alloy' });
    expect(ok.status).toBe(200);
    expect(speechCalls.length).toBe(ok.body.scenes);
    expect(speechCalls[0].auth).toBe(`Bearer ${KEY}`);
    expect(speechCalls[0].body).toMatchObject({ voice: 'alloy', response_format: 'wav' });
    expect(speechCalls[0].body.input).toContain('마포구 상암동');
    expect(ok.text).not.toContain(KEY);
    expect(ok.body.narration.clips[0].seconds).toBeCloseTo(3, 1);
  });

  it('잘못된 목소리·사용할 수 없는 목소리·키 없는 OpenAI 는 거부한다', async () => {
    const c = await newUser();
    const id = await sampleId(c);
    expect((await c.post(`/api/projects/${id}/narration`, { voice: 'sapi:Nobody' })).body.error.code).toBe('BAD_VOICE');
    const noKey = await c.post(`/api/projects/${id}/narration`, { voice: 'openai:alloy' });
    expect([noKey.status, noKey.body.error.code]).toEqual([409, 'VOICE_UNAVAILABLE']);
    expect((await (await newUser()).post(`/api/projects/${id}/narration`, { voice: 'sapi:Microsoft Heami Desktop' })).status).toBe(404); // 남의 매물
  });
});

describe('WAV 길이', () => {
  it('헤더의 data 크기가 비정상이어도 실제 바이트 수로 길이를 계산한다', () => {
    const b = wav(1.5);
    expect(wavSeconds(b)).toBeCloseTo(1.5, 2);
    b.writeUInt32LE(0xffffffff, 40); // 스트리밍 응답처럼 크기를 모르는 경우
    expect(wavSeconds(b)).toBeCloseTo(1.5, 2);
    expect(wavSeconds(Buffer.from('not wav'))).toBeNull();
  });
});
