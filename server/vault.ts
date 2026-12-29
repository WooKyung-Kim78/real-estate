import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import type { Db } from './db';
import { nowIso } from './db';

/**
 * 사용자별 AI API 키 보관소. 키는 서버에서만 복호화되며 어떤 API 응답·로그에도 원문이 나가지 않는다.
 * AES-256-GCM, 키마다 새 IV, AAD = "사용자ID:공급자" 라서 다른 사용자/공급자의 행으로 옮겨 붙여도 복호화되지 않는다.
 * 마스터 시크릿(APP_SECRET)이 유출되면 보관된 키도 복호화될 수 있으므로 DB 파일과 시크릿을 따로 관리한다.
 */

const SALT = Buffer.from('real-estate-shorts/keyvault/v1');

export function deriveKey(secret: string): Buffer {
  return Buffer.from(crypto.hkdfSync('sha256', Buffer.from(secret, 'utf8'), SALT, Buffer.from('aes-256-gcm'), 32));
}

export function encryptSecret(plain: string, secret: string, aad: string): string {
  const key = deriveKey(secret);
  const iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv('aes-256-gcm', key, iv);
  c.setAAD(Buffer.from(aad));
  const ct = Buffer.concat([c.update(plain, 'utf8'), c.final()]);
  return ['v1', iv.toString('base64'), c.getAuthTag().toString('base64'), ct.toString('base64')].join('.');
}

export function decryptSecret(enc: string, secret: string, aad: string): string | null {
  const [v, iv, tag, ct] = enc.split('.');
  if (v !== 'v1' || !iv || !tag || !ct) return null;
  try {
    const d = crypto.createDecipheriv('aes-256-gcm', deriveKey(secret), Buffer.from(iv, 'base64'));
    d.setAAD(Buffer.from(aad));
    d.setAuthTag(Buffer.from(tag, 'base64'));
    return Buffer.concat([d.update(Buffer.from(ct, 'base64')), d.final()]).toString('utf8');
  } catch {
    return null; // 시크릿이 바뀌었거나 변조됨
  }
}

/**
 * 마스터 시크릿을 정한다. 운영(NODE_ENV=production)에서는 APP_SECRET(32자 이상)이 필수다.
 * 개발에서는 없으면 DATA_DIR/.dev-app-secret 을 한 번 만들어 재사용한다(Git 제외).
 */
export function loadAppSecret(opts: { dataDir: string; env: Record<string, string | undefined> }): string {
  const fromEnv = opts.env.APP_SECRET?.trim();
  if (fromEnv) {
    if (fromEnv.length < 32) throw new Error('APP_SECRET 은 32자 이상이어야 합니다 (예: PowerShell  [Convert]::ToBase64String((1..48 | % { Get-Random -Max 256 }))  )');
    return fromEnv;
  }
  if (opts.env.NODE_ENV === 'production') throw new Error('운영 환경에서는 APP_SECRET 환경 변수가 필요합니다 (API 키 암호화용, 32자 이상)');
  const file = path.join(opts.dataDir, '.dev-app-secret');
  try {
    const s = fs.readFileSync(file, 'utf8').trim();
    if (s.length >= 32) return s;
  } catch {
    /* 아래에서 새로 만든다 */
  }
  fs.mkdirSync(opts.dataDir, { recursive: true });
  const secret = crypto.randomBytes(48).toString('base64');
  fs.writeFileSync(file, secret, { mode: 0o600 });
  return secret;
}

export class KeyVault {
  constructor(
    private readonly db: Db,
    private readonly secret: string,
  ) {}

  set(userId: string, provider: string, apiKey: string): void {
    this.db
      .prepare('INSERT INTO ai_keys (user_id, provider, enc, updated_at) VALUES (?,?,?,?) ON CONFLICT(user_id, provider) DO UPDATE SET enc = excluded.enc, updated_at = excluded.updated_at')
      .run(userId, provider, encryptSecret(apiKey, this.secret, `${userId}:${provider}`), nowIso());
  }
  delete(userId: string, provider: string): void {
    this.db.prepare('DELETE FROM ai_keys WHERE user_id = ? AND provider = ?').run(userId, provider);
  }
  get(userId: string, provider: string): string | undefined {
    const r = this.db.prepare('SELECT enc FROM ai_keys WHERE user_id = ? AND provider = ?').get(userId, provider) as { enc: string } | undefined;
    return r ? (decryptSecret(r.enc, this.secret, `${userId}:${provider}`) ?? undefined) : undefined;
  }
  has(userId: string, provider: string): boolean {
    return this.get(userId, provider) !== undefined;
  }
  /** 해당 사용자가 키를 저장한 공급자 목록 (복호화에 실패한 키는 제외) */
  providers(userId: string): string[] {
    const rows = this.db.prepare('SELECT provider FROM ai_keys WHERE user_id = ?').all(userId) as { provider: string }[];
    return rows.map((r) => r.provider).filter((p) => this.has(userId, p));
  }
}

/** 키 형식을 가볍게 검사한다 (공백·줄바꿈·너무 짧거나 긴 값, 따옴표로 감싼 값을 거른다). 공급자별 접두어는 강제하지 않는다. */
export function validateApiKeyInput(raw: unknown): { ok: true; key: string } | { ok: false; message: string } {
  if (typeof raw !== 'string') return { ok: false, message: 'API 키가 올바르지 않습니다' };
  const key = raw.trim();
  if (key.length < 16) return { ok: false, message: 'API 키가 너무 짧습니다' };
  if (key.length > 400) return { ok: false, message: 'API 키가 너무 깁니다' };
  if (/\s/.test(key)) return { ok: false, message: 'API 키에 공백이나 줄바꿈이 있습니다. 복사한 값을 다시 확인하세요' };
  if (/^["'`]|["'`]$/.test(key)) return { ok: false, message: 'API 키를 따옴표 없이 붙여넣으세요' };
  if (!/^[\x21-\x7e]+$/.test(key)) return { ok: false, message: 'API 키에 허용되지 않는 문자가 있습니다' };
  return { ok: true, key };
}
