import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { AuthError, AuthService } from './auth';
import { openDb } from './db';
import { csrfOk } from './http';
import { hashPassword, verifyPassword } from './password';
import { KeyVault, decryptSecret, encryptSecret, loadAppSecret, validateApiKeyInput } from './vault';

const FAST = { N: 1024, r: 8, p: 1, maxmem: 64 * 1024 * 1024 };
const PW = 'Correct-horse-9';
const SECRET = 's'.repeat(40);

const mkAuth = (over: ConstructorParameters<typeof AuthService>[1] = {}) => {
  const db = openDb(':memory:');
  let t = Date.parse('2026-12-30T00:00:00Z');
  const clock = { now: () => new Date(t), advance: (ms: number) => (t += ms) };
  return { db, auth: new AuthService(db, { hashParams: FAST, now: clock.now, ...over }), clock };
};
const code = async (p: Promise<unknown>) => {
  try {
    await p;
    return null;
  } catch (e) {
    return (e as AuthError).code ?? `other:${(e as Error).message}`;
  }
};

describe('CSRF Origin 검사', () => {
  const req = (host: string, origin: string) => ({ headers: { 'x-requested-with': 'fetch', host, origin } }) as never;
  const dev = { production: false, trustProxy: false, cookieSecure: false };

  it('개발: Vite 프록시가 Host 를 바꿔도 루프백 출처는 허용하고 외부 출처는 거부한다', () => {
    expect(csrfOk(req('127.0.0.1:8787', 'http://127.0.0.1:5273'), dev)).toBe(true);
    expect(csrfOk(req('127.0.0.1:8787', 'https://evil.example'), dev)).toBe(false);
  });

  it('운영: 루프백 예외 없이 Host 또는 APP_ORIGIN 과 같은 출처만 허용한다', () => {
    const prod = { ...dev, production: true, appOrigin: 'https://shorts.example.com' };
    expect(csrfOk(req('shorts.example.com', 'https://shorts.example.com'), prod)).toBe(true);
    expect(csrfOk(req('shorts.example.com', 'http://127.0.0.1:5273'), prod)).toBe(false);
  });
});

describe('비밀번호 해시', () => {
  it('솔트가 달라 같은 비밀번호도 해시가 다르고, 검증은 정확히 통과·실패한다', async () => {
    const a = await hashPassword(PW, FAST);
    const b = await hashPassword(PW, FAST);
    expect(a).not.toBe(b);
    expect(a.startsWith('scrypt$1024$8$1$')).toBe(true);
    expect(a).not.toContain(PW);
    expect(await verifyPassword(PW, a)).toBe(true);
    expect(await verifyPassword(PW + 'x', a)).toBe(false);
    expect(await verifyPassword('', a)).toBe(false);
    expect(await verifyPassword(PW, 'plaintext')).toBe(false);
    expect(await verifyPassword(PW, 'scrypt$x$y$z$AA==$AA==')).toBe(false);
  });
});

describe('API 키 암호화 보관소', () => {
  it('암호문에는 평문이 없고, 같은 키도 매번 다른 암호문이며, 복호화된다', () => {
    const key = 'sk-test-AAAAAAAAAAAAAAAAAAAA';
    const e1 = encryptSecret(key, SECRET, 'u1:openai');
    const e2 = encryptSecret(key, SECRET, 'u1:openai');
    expect(e1).not.toBe(e2);
    expect(e1).not.toContain(key);
    expect(decryptSecret(e1, SECRET, 'u1:openai')).toBe(key);
  });

  it('다른 사용자·공급자 행으로 옮기거나 시크릿이 틀리거나 변조되면 복호화되지 않는다', () => {
    const e = encryptSecret('sk-test-AAAAAAAAAAAAAAAAAAAA', SECRET, 'u1:openai');
    expect(decryptSecret(e, SECRET, 'u2:openai')).toBeNull();
    expect(decryptSecret(e, SECRET, 'u1:gemini')).toBeNull();
    expect(decryptSecret(e, 'x'.repeat(40), 'u1:openai')).toBeNull();
    const parts = e.split('.');
    parts[3] = Buffer.from('tampered').toString('base64');
    expect(decryptSecret(parts.join('.'), SECRET, 'u1:openai')).toBeNull();
    expect(decryptSecret('garbage', SECRET, 'u1:openai')).toBeNull();
  });

  it('DB 에 저장된 값에는 키 원문이 없고 사용자별로 분리되며 삭제할 수 있다', async () => {
    const { db, auth } = mkAuth();
    const u1 = await auth.createUser({ username: 'user1', displayName: 'A', password: PW, role: 'user' });
    const u2 = await auth.createUser({ username: 'user2', displayName: 'B', password: PW, role: 'user' });
    const vault = new KeyVault(db, SECRET);
    vault.set(u1.id, 'openai', 'sk-user1-SECRET-1234567890');
    expect(vault.get(u1.id, 'openai')).toBe('sk-user1-SECRET-1234567890');
    expect(vault.get(u2.id, 'openai')).toBeUndefined();
    expect(JSON.stringify(db.prepare('SELECT * FROM ai_keys').all())).not.toContain('SECRET-1234567890');
    vault.set(u1.id, 'openai', 'sk-user1-ROTATED-1234567890');
    expect(vault.get(u1.id, 'openai')).toBe('sk-user1-ROTATED-1234567890');
    expect(vault.providers(u1.id)).toEqual(['openai']);
    vault.delete(u1.id, 'openai');
    expect(vault.has(u1.id, 'openai')).toBe(false);
    // 시크릿이 바뀌면 보관된 키는 못 읽고 ‘없음’으로 취급된다 (잘못된 값을 돌려주지 않는다)
    vault.set(u2.id, 'gemini', 'AIza-test-key-1234567890');
    expect(new KeyVault(db, 'y'.repeat(40)).get(u2.id, 'gemini')).toBeUndefined();
  });

  it('입력 검증: 공백·따옴표·너무 짧은/긴 값을 거부한다', () => {
    expect(validateApiKeyInput('  sk-valid-KEY-1234567890  ')).toEqual({ ok: true, key: 'sk-valid-KEY-1234567890' });
    for (const bad of ['short', 'sk-has space-1234567890', '"sk-quoted-1234567890"', 'sk-line\nbreak-1234567890', 'x'.repeat(401), '한글키-1234567890-abcdef', 12345, null, undefined])
      expect(validateApiKeyInput(bad).ok, String(bad)).toBe(false);
  });

  it('시크릿: 운영에서는 APP_SECRET 필수(32자 이상), 개발에서는 파일로 한 번 만들어 재사용', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'secret-'));
    expect(() => loadAppSecret({ dataDir: dir, env: { NODE_ENV: 'production' } })).toThrow(/APP_SECRET/);
    expect(() => loadAppSecret({ dataDir: dir, env: { APP_SECRET: 'short' } })).toThrow(/32/);
    expect(loadAppSecret({ dataDir: dir, env: { APP_SECRET: SECRET } })).toBe(SECRET);
    const dev1 = loadAppSecret({ dataDir: dir, env: {} });
    expect(dev1.length).toBeGreaterThanOrEqual(32);
    expect(loadAppSecret({ dataDir: dir, env: {} })).toBe(dev1);
    fs.rmSync(dir, { recursive: true, force: true });
  });
});

describe('인증 서비스', () => {
  afterEach(() => undefined);

  it('사용자 생성 검증: 아이디 형식·비밀번호 정책·중복', async () => {
    const { auth } = mkAuth();
    expect(await code(auth.createUser({ username: 'AB', displayName: '', password: PW, role: 'user' }))).toBe('INVALID_USERNAME');
    expect(await code(auth.createUser({ username: 'bad name', displayName: '', password: PW, role: 'user' }))).toBe('INVALID_USERNAME');
    expect(await code(auth.createUser({ username: 'okname', displayName: '', password: 'short1', role: 'user' }))).toBe('WEAK_PASSWORD');
    expect(await code(auth.createUser({ username: 'okname', displayName: '', password: 'onlyletterspassword', role: 'user' }))).toBe('WEAK_PASSWORD');
    const u = await auth.createUser({ username: 'OkName', displayName: '', password: PW, role: 'user' });
    expect(u).toMatchObject({ username: 'okname', displayName: 'okname', role: 'user', mustChangePassword: false });
    expect(await code(auth.createUser({ username: 'okname', displayName: '', password: PW, role: 'user' }))).toBe('USERNAME_TAKEN');
  });

  it('로그인: 아이디 대소문자 무시, 실패 사유는 같은 메시지, 비활성 계정은 비밀번호가 맞을 때만 안내', async () => {
    const { auth } = mkAuth();
    const admin = await auth.createUser({ username: 'admin', displayName: '관리자', password: PW, role: 'admin' });
    const u = await auth.createUser({ username: 'kim', displayName: '김', password: PW, role: 'user' });
    expect((await auth.authenticate(' ADMIN ', PW, '1.1.1.1')).id).toBe(admin.id);
    const wrongPw = (await auth.authenticate('kim', 'Wrong-pass-1', '1.1.1.1').catch((e) => e)) as AuthError;
    const noUser = (await auth.authenticate('nobody', 'Wrong-pass-1', '1.1.1.1').catch((e) => e)) as AuthError;
    expect([wrongPw.code, wrongPw.message, wrongPw.status]).toEqual([noUser.code, noUser.message, noUser.status]);
    await auth.updateUser(admin.id, u.id, { disabled: true });
    expect(await code(auth.authenticate('kim', 'Wrong-pass-1', '2.2.2.2'))).toBe('INVALID_CREDENTIALS');
    expect(await code(auth.authenticate('kim', PW, '2.2.2.2'))).toBe('ACCOUNT_DISABLED');
  });

  it('로그인 실패가 반복되면 잠그고(429, Retry-After) 시간이 지나면 풀리며, 성공하면 초기화된다', async () => {
    const { auth, clock } = mkAuth({ maxFailures: 3, lockMs: 60_000 });
    await auth.createUser({ username: 'kim', displayName: '김', password: PW, role: 'user' });
    for (let i = 0; i < 3; i++) expect(await code(auth.authenticate('kim', 'Wrong-pass-1', '9.9.9.9'))).toBe('INVALID_CREDENTIALS');
    const locked = (await auth.authenticate('kim', PW, '9.9.9.9').catch((e) => e)) as AuthError;
    expect(locked).toMatchObject({ code: 'RATE_LIMITED', status: 429 });
    expect(locked.retryAfterSec).toBeGreaterThan(0);
    // 다른 IP 에서는 영향이 없다
    expect((await auth.authenticate('kim', PW, '8.8.8.8')).username).toBe('kim');
    clock.advance(61_000);
    expect((await auth.authenticate('kim', PW, '9.9.9.9')).username).toBe('kim');
    await auth.authenticate('kim', 'Wrong-pass-1', '9.9.9.9').catch(() => undefined);
    expect((await auth.authenticate('kim', PW, '9.9.9.9')).username).toBe('kim');
  });

  it('세션: 토큰 원문은 저장하지 않고, 만료·로그아웃·비활성화·비밀번호 재설정 시 무효가 된다', async () => {
    const { db, auth, clock } = mkAuth({ sessionIdleMs: 1000 * 60, sessionMaxMs: 1000 * 600 });
    const admin = await auth.createUser({ username: 'admin', displayName: 'A', password: PW, role: 'admin' });
    const u = await auth.createUser({ username: 'kim', displayName: '김', password: PW, role: 'user' });
    const s = auth.createSession(u.id);
    expect(JSON.stringify(db.prepare('SELECT * FROM sessions').all())).not.toContain(s.token);
    expect(auth.getSession(s.token)?.id).toBe(u.id);
    expect(auth.getSession(undefined)).toBeNull();
    expect(auth.getSession('x'.repeat(43))).toBeNull();
    auth.destroySession(s.token);
    expect(auth.getSession(s.token)).toBeNull();

    const s2 = auth.createSession(u.id);
    clock.advance(61_000);
    expect(auth.getSession(s2.token)).toBeNull(); // 유휴 만료

    const s3 = auth.createSession(u.id);
    await auth.updateUser(admin.id, u.id, { disabled: true });
    expect(auth.getSession(s3.token)).toBeNull();
    await auth.updateUser(admin.id, u.id, { disabled: false });
    const s4 = auth.createSession(u.id);
    await auth.updateUser(admin.id, u.id, { password: 'Temp-pass-12345' });
    expect(auth.getSession(s4.token)).toBeNull(); // 임시 비밀번호 재설정 시 기존 세션 종료
    expect(auth.getUser(u.id)?.mustChangePassword).toBe(true);
  });

  it('비밀번호 변경: 현재 비밀번호 확인, 정책, 다른 세션 종료, 임시 비밀번호 플래그 해제', async () => {
    const { auth } = mkAuth();
    const u = await auth.createUser({ username: 'kim', displayName: '김', password: PW, role: 'user', mustChangePassword: true });
    const keep = auth.createSession(u.id);
    const other = auth.createSession(u.id);
    expect(await code(auth.changePassword(u.id, 'Wrong-pass-1', 'New-passw0rd-1', keep.token))).toBe('INVALID_CREDENTIALS');
    expect(await code(auth.changePassword(u.id, PW, 'weak', keep.token))).toBe('WEAK_PASSWORD');
    expect(await code(auth.changePassword(u.id, PW, PW, keep.token))).toBe('SAME_PASSWORD');
    const updated = await auth.changePassword(u.id, PW, 'New-passw0rd-1', keep.token);
    expect(updated.mustChangePassword).toBe(false);
    expect(auth.getSession(keep.token)).not.toBeNull();
    expect(auth.getSession(other.token)).toBeNull();
    expect((await auth.authenticate('kim', 'New-passw0rd-1', '1.1.1.1')).id).toBe(u.id);
    expect(await code(auth.authenticate('kim', PW, '1.1.1.1'))).toBe('INVALID_CREDENTIALS');
  });

  it('관리자 보호: 마지막 관리자·자기 자신은 강등/비활성화/삭제할 수 없고, 다른 관리자가 있으면 가능하다', async () => {
    const { auth } = mkAuth();
    const a1 = await auth.createUser({ username: 'admin1', displayName: 'A1', password: PW, role: 'admin' });
    const a2 = await auth.createUser({ username: 'admin2', displayName: 'A2', password: PW, role: 'admin' });
    const u = await auth.createUser({ username: 'kim', displayName: '김', password: PW, role: 'user' });
    expect(await code(auth.updateUser(a1.id, a1.id, { role: 'user' }))).toBe('SELF_ACTION');
    expect(await code(auth.updateUser(a1.id, a1.id, { disabled: true }))).toBe('SELF_ACTION');
    expect(await code(Promise.resolve().then(() => auth.deleteUser(a1.id, a1.id)))).toBe('SELF_ACTION');
    await auth.updateUser(a1.id, a2.id, { role: 'user' }); // a1 이 남아 있으므로 가능
    expect(await code(auth.updateUser(u.id, a1.id, { role: 'user' }))).toBe('LAST_ADMIN');
    expect(await code(auth.updateUser(u.id, a1.id, { disabled: true }))).toBe('LAST_ADMIN');
    expect(await code(Promise.resolve().then(() => auth.deleteUser(u.id, a1.id)))).toBe('LAST_ADMIN');
    expect(await code(Promise.resolve().then(() => auth.deleteUser(a1.id, u.id)))).toBeNull();
    expect(auth.listUsers().map((x) => x.username)).toEqual(['admin1', 'admin2']);
  });

  it('첫 관리자는 환경 변수로만 만들고(기본 비밀번호 없음), 사용자가 있으면 만들지 않는다', async () => {
    const { auth } = mkAuth();
    expect((await auth.ensureBootstrapAdmin({})).created).toBe(false);
    expect((await auth.ensureBootstrapAdmin({ ADMIN_INITIAL_PASSWORD: 'weak' })).reason).toMatch(/정책/);
    expect(auth.userCount()).toBe(0);
    expect((await auth.ensureBootstrapAdmin({ ADMIN_USERNAME: 'Boss', ADMIN_INITIAL_PASSWORD: 'Initial-pass-1' })).created).toBe(true);
    expect(auth.getUser(auth.listUsers()[0].id)).toMatchObject({ username: 'boss', role: 'admin', mustChangePassword: true });
    expect((await auth.ensureBootstrapAdmin({ ADMIN_INITIAL_PASSWORD: 'Another-pass-1' })).created).toBe(false);
  });
});
