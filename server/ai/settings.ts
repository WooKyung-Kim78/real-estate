import fs from 'node:fs';
import path from 'node:path';
import type { ProviderRegistry } from './registry';

/**
 * AI 사진 설명 설정 (서버 로컬 파일 data/settings.json, Git 제외).
 * API 키는 여기에 저장하지 않는다. 키는 백엔드 환경 변수에서만 읽고 ‘설정됨/미설정’ 여부만 노출한다.
 */

export interface ConnectionState {
  status: 'untested' | 'ok' | 'failed';
  testedAt?: string;
  provider?: string;
  model?: string;
  errorCode?: string;
  message?: string;
}

export interface AiSettings {
  /** 기본값 꺼짐 */
  enabled: boolean;
  provider: string;
  model: string;
  /** 사진 외부 전송 안내를 확인한 공급자. 공급자가 바뀌면 초기화되어 다시 확인받는다. */
  consent: { provider: string; acknowledgedAt: string } | null;
  connection: ConnectionState;
}

export const MODEL_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$/;

export function defaultSettings(registry: ProviderRegistry): AiSettings {
  const p = registry.get(registry.defaultId)!;
  return { enabled: false, provider: p.id, model: p.defaultModel, consent: null, connection: { status: 'untested' } };
}

export function patchSettings(cur: AiSettings, patch: { enabled?: boolean; provider?: string; model?: string }, registry: ProviderRegistry): AiSettings {
  let next: AiSettings = { ...cur };
  if (typeof patch.enabled === 'boolean') next.enabled = patch.enabled;
  if (patch.provider !== undefined && patch.provider !== cur.provider) {
    const p = registry.get(patch.provider);
    if (!p) throw new Error('선택할 수 없는 공급자입니다');
    next = { ...next, provider: p.id, model: p.defaultModel, consent: null, connection: { status: 'untested' } };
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

export class FileSettingsStore implements SettingsStore {
  constructor(
    private readonly file: string,
    private readonly registry: ProviderRegistry,
  ) {}
  load(): AiSettings {
    const base = defaultSettings(this.registry);
    try {
      const raw = JSON.parse(fs.readFileSync(this.file, 'utf8'));
      const provider = this.registry.get(raw.provider) ? raw.provider : base.provider;
      return {
        enabled: raw.enabled === true,
        provider,
        model: typeof raw.model === 'string' && MODEL_ID_RE.test(raw.model) ? raw.model : this.registry.get(provider)!.defaultModel,
        consent: raw.consent && raw.consent.provider === provider ? { provider, acknowledgedAt: String(raw.consent.acknowledgedAt) } : null,
        connection: raw.connection?.status ? raw.connection : { status: 'untested' },
      };
    } catch {
      return base;
    }
  }
  save(s: AiSettings): void {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    fs.writeFileSync(this.file, JSON.stringify(s, null, 2));
  }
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
