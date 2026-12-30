import type { ConnectionState } from '../../src/lib/app-types';
import type { Db } from '../db';
import type { ProviderRegistry } from './registry';
import type { CompatConfig } from './openaiCompat';

/**
 * AI 사진 설명 설정은 사용자별로 DB(ai_settings)에 저장한다.
 * API 키는 여기에 저장하지 않는다 (암호화 보관소 server/vault.ts). 설정에는 ‘설정됨/미설정’ 여부조차 두지 않는다.
 */

export type { ConnectionState };

export interface AiSettings {
  /** 기본값 꺼짐 */
  enabled: boolean;
  provider: string;
  model: string;
  /** 사진 외부 전송 안내를 확인한 공급자. 공급자가 바뀌면 초기화되어 다시 확인받는다. */
  consent: { provider: string; acknowledgedAt: string } | null;
  /** 매물 메모(텍스트)를 공급자에 보내는 것에 대한 확인. 사진 전송 확인과 별개 */
  textConsent: { provider: string; acknowledgedAt: string } | null;
  connection: ConnectionState;
}

export const MODEL_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$/;

export function defaultSettings(registry: ProviderRegistry): AiSettings {
  const p = registry.get(registry.defaultId)!;
  return { enabled: false, provider: p.id, model: p.defaultModel, consent: null, textConsent: null, connection: { status: 'untested' } };
}

export function patchSettings(cur: AiSettings, patch: { enabled?: boolean; provider?: string; model?: string }, registry: ProviderRegistry): AiSettings {
  let next: AiSettings = { ...cur };
  if (typeof patch.enabled === 'boolean') next.enabled = patch.enabled;
  if (patch.provider !== undefined && patch.provider !== cur.provider) {
    const p = registry.get(patch.provider);
    if (!p) throw new Error('선택할 수 없는 공급자입니다');
    next = { ...next, provider: p.id, model: p.defaultModel, consent: null, textConsent: null, connection: { status: 'untested' } };
  }
  if (patch.model !== undefined) {
    const model = patch.model.trim();
    if (!MODEL_ID_RE.test(model)) throw new Error('모델 ID 형식이 올바르지 않습니다');
    // 모델을 바꾸면 기존 연결 테스트 상태를 초기화한다
    if (model !== next.model) next = { ...next, model, connection: { status: 'untested' } };
  }
  return next;
}

export interface SettingsStore {
  load(): AiSettings;
  save(s: AiSettings): void;
}

export class MemorySettingsStore implements SettingsStore {
  constructor(private s: AiSettings) {}
  load() {
    return structuredClone(this.s);
  }
  save(s: AiSettings) {
    this.s = structuredClone(s);
  }
}

type Stored = Partial<AiSettings> & { compat?: CompatConfig | null; ttsConsent?: { provider: string; acknowledgedAt: string } | null };

/** 사용자 한 명의 설정(+ 관리자의 OpenAI 호환 API 구성)을 DB 한 행에 보관한다. */
export class DbSettingsStore implements SettingsStore {
  constructor(
    private readonly db: Db,
    private readonly userId: string,
    private readonly registry: ProviderRegistry,
  ) {}

  private raw(): Stored {
    const r = this.db.prepare('SELECT data FROM ai_settings WHERE user_id = ?').get(this.userId) as { data: string } | undefined;
    try {
      return r ? (JSON.parse(r.data) as Stored) : {};
    } catch {
      return {};
    }
  }
  private write(s: Stored) {
    this.db.prepare('INSERT INTO ai_settings (user_id, data) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET data = excluded.data').run(this.userId, JSON.stringify(s));
  }

  load(): AiSettings {
    const base = defaultSettings(this.registry);
    const raw = this.raw();
    // 저장된 공급자를 더 이상 쓸 수 없으면(예: 관리자 권한을 잃음) 기본값으로 되돌린다
    const provider = typeof raw.provider === 'string' && this.registry.get(raw.provider) ? raw.provider : base.provider;
    const keepModel = provider === raw.provider && typeof raw.model === 'string' && MODEL_ID_RE.test(raw.model);
    return {
      enabled: raw.enabled === true,
      provider,
      model: keepModel ? (raw.model as string) : this.registry.get(provider)!.defaultModel,
      consent: raw.consent && raw.consent.provider === provider ? { provider, acknowledgedAt: String(raw.consent.acknowledgedAt) } : null,
      textConsent: raw.textConsent && raw.textConsent.provider === provider ? { provider, acknowledgedAt: String(raw.textConsent.acknowledgedAt) } : null,
      connection: provider === raw.provider && raw.connection?.status ? raw.connection : { status: 'untested' },
    };
  }
  save(s: AiSettings): void {
    this.write({ ...this.raw(), ...s });
  }

  loadCompat(): CompatConfig | null {
    return this.raw().compat ?? null;
  }
  saveCompat(c: CompatConfig | null): void {
    this.write({ ...this.raw(), compat: c });
  }

  /** 아나운서 음성(TTS)을 외부 공급자에 보내는 것에 대한 확인. AI 사진 설명 공급자 선택과 별개다. */
  loadTtsConsent(): { provider: string; acknowledgedAt: string } | null {
    const c = this.raw().ttsConsent;
    return c && typeof c.provider === 'string' ? c : null;
  }
  saveTtsConsent(c: { provider: string; acknowledgedAt: string } | null): void {
    this.write({ ...this.raw(), ttsConsent: c });
  }
}

/** 레지스트리를 만들기 전에 관리자의 OpenAI 호환 API 구성만 읽는다 */
export function readStoredCompat(db: Db, userId: string): CompatConfig | null {
  const r = db.prepare('SELECT data FROM ai_settings WHERE user_id = ?').get(userId) as { data: string } | undefined;
  try {
    return r ? ((JSON.parse(r.data) as Stored).compat ?? null) : null;
  } catch {
    return null;
  }
}
