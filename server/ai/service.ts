import crypto from 'node:crypto';
import { imageVersionOf, aiSendEligibility, makeDraft, parseModelJson } from '../../src/lib/ai/guard';
import { CaptionError, ERROR_MESSAGE, type AiDraft, type CaptionErrorCode } from '../../src/lib/ai/types';
import type { Project } from '../../src/lib/schema';
import { sanitizeForUpload } from './sanitize';
import { makeConnectionTestImage } from './testImage';
import type { ProviderRegistry } from './registry';
import { patchSettings, type AiSettings, type ConnectionState, type SettingsStore } from './settings';

export interface AiServiceDeps {
  registry: ProviderRegistry;
  store: SettingsStore;
  /** 보통 process.env. 키는 여기서만 읽는다. */
  env: Record<string, string | undefined>;
  readProject(id: string): Project | null;
  /** public/ 기준 상대 경로의 파일을 읽는다 (허용 폴더 밖이면 null) */
  readPhotoFile(src: string): Promise<Uint8Array | null>;
  sanitize?: typeof sanitizeForUpload;
  makeTestImage?: typeof makeConnectionTestImage;
  now?: () => Date;
  timeoutMs?: number;
  /** 동시에 공급자에 보내는 요청 수 (기본 2) */
  maxConcurrent?: number;
  log?: (msg: string, fields: Record<string, unknown>) => void;
}

export interface PublicAiSettings {
  enabled: boolean;
  provider: string;
  model: string;
  /** 선택 가능한 공급자(구현·등록된 것만) */
  providers: { id: string; label: string; defaultModel: string; keyEnvName: string; destination: string; dataNotice: string; keyConfigured: boolean }[];
  /** ‘설정됨/미설정’ 여부만. 키 원문은 어디에도 없다. */
  keyConfigured: boolean;
  consentAcknowledged: boolean;
  /** 공급자 호출 경로: direct | proxy | pac (프록시 주소 자체는 노출하지 않는다) */
  network: 'direct' | 'proxy' | 'pac';
  connection: ConnectionState;
}

export type GenerateResult =
  | { ok: true; draft: AiDraft; request: { photoId: string; imageVersion: string } }
  | { ok: false; discarded: true; reason: 'PHOTO_REPLACED' | 'PHOTO_NOT_FOUND' };

class Semaphore {
  private active = 0;
  private queue: (() => void)[] = [];
  constructor(private readonly max: number) {}
  async run<T>(fn: () => Promise<T>): Promise<T> {
    if (this.active >= this.max) await new Promise<void>((r) => this.queue.push(r));
    this.active++;
    try {
      return await fn();
    } finally {
      this.active--;
      this.queue.shift()?.();
    }
  }
}

export const sha256Hex = (b: Uint8Array) => crypto.createHash('sha256').update(b).digest('hex');

export class AiService {
  private readonly limiter: Semaphore;
  constructor(private readonly d: AiServiceDeps) {
    this.limiter = new Semaphore(d.maxConcurrent ?? 2);
  }
  private now = () => (this.d.now ?? (() => new Date()))();
  private log = (msg: string, f: Record<string, unknown>) => (this.d.log ?? ((m, x) => console.log(`[ai] ${m}`, JSON.stringify(x))))(msg, f);

  publicSettings(): PublicAiSettings {
    const s = this.d.store.load();
    const p = this.d.registry.get(s.provider);
    return {
      enabled: s.enabled,
      provider: s.provider,
      model: s.model,
      providers: this.d.registry.selectable().map((x) => ({ id: x.id, label: x.label, defaultModel: x.defaultModel, keyEnvName: x.keyEnvName, destination: x.destination(), dataNotice: x.dataNotice, keyConfigured: x.isKeyConfigured(this.d.env) })),
      keyConfigured: !!p?.isKeyConfigured(this.d.env),
      consentAcknowledged: s.consent?.provider === s.provider,
      network: this.d.registry.networkMode,
      connection: s.connection,
    };
  }

  updateSettings(patch: { enabled?: boolean; provider?: string; model?: string }): PublicAiSettings {
    this.d.store.save(patchSettings(this.d.store.load(), patch, this.d.registry));
    return this.publicSettings();
  }

  acknowledgeConsent(provider: string): PublicAiSettings {
    const s = this.d.store.load();
    if (provider !== s.provider) throw new Error('현재 선택된 공급자에 대해서만 확인할 수 있습니다');
    this.d.store.save({ ...s, consent: { provider, acknowledgedAt: this.now().toISOString() } });
    return this.publicSettings();
  }

  private requireReady(s: AiSettings) {
    if (!s.enabled) throw new CaptionError('AI_DISABLED');
    const provider = this.d.registry.get(s.provider);
    if (!provider) throw new CaptionError('PROVIDER_UNAVAILABLE');
    if (!provider.isKeyConfigured(this.d.env)) throw new CaptionError('NO_KEY', undefined, `API 키가 설정되지 않았습니다. 백엔드 환경 변수 ${provider.keyEnvName} 를 설정한 뒤 서버를 다시 시작하세요.`);
    return provider;
  }

  /** 연결 테스트: 개인정보 없는 테스트 이미지 1장으로 인증·이미지 입력·구조화 응답을 확인한다. 매물 사진은 보내지 않는다. */
  async testConnection(): Promise<ConnectionState> {
    const s = this.d.store.load();
    const provider = this.requireReady(s);
    const image = await (this.d.makeTestImage ?? makeConnectionTestImage)();
    let conn: ConnectionState;
    try {
      const raw = await this.limiter.run(() => provider.generate({ model: s.model, image, timeoutMs: this.d.timeoutMs ?? 30_000 }, this.d.env));
      parseModelJson(raw.rawText);
      conn = { status: 'ok', testedAt: this.now().toISOString(), provider: s.provider, model: s.model };
    } catch (e) {
      const ce = e instanceof CaptionError ? e : new CaptionError('NETWORK');
      this.log('connection-test failed', { provider: s.provider, model: s.model, code: ce.code, detail: ce.detail });
      conn = { status: 'failed', testedAt: this.now().toISOString(), provider: s.provider, model: s.model, errorCode: ce.code, message: ce.message };
    }
    // 테스트 중 모델·공급자가 바뀌었다면 결과를 저장하지 않는다
    const cur = this.d.store.load();
    if (cur.provider !== s.provider || cur.model !== s.model) return { status: 'untested' };
    this.d.store.save({ ...cur, connection: conn });
    return conn;
  }

  /**
   * 사진 1장 = 요청 1건. 저장된 프로젝트의 사진만 사용하며(사용자가 편집 중인 미저장 상태는 쓰지 않음),
   * 응답 전에 사진이 교체되었으면 결과를 폐기한다. 이 메서드는 프로젝트를 수정하지 않는다.
   */
  async generateCaption(projectId: string, photoId: string, expectedVersion?: string): Promise<GenerateResult> {
    const s = this.d.store.load();
    const provider = this.requireReady(s);
    if (s.consent?.provider !== s.provider) throw new CaptionError('CONSENT_REQUIRED');

    const project = this.d.readProject(projectId);
    const photo = project?.photos.find((p) => p.photoId === photoId);
    if (!project || !photo) throw new CaptionError('PHOTO_NOT_FOUND');
    const eligibility = aiSendEligibility(photo);
    if (!eligibility.ok) throw new CaptionError('PHOTO_NOT_ALLOWED', undefined, `${ERROR_MESSAGE.PHOTO_NOT_ALLOWED} (${eligibility.reason})`);

    const version = imageVersionOf(photo);
    if (expectedVersion && expectedVersion !== version) return { ok: false, discarded: true, reason: 'PHOTO_REPLACED' };

    const original = await this.d.readPhotoFile(eligibility.src);
    if (!original) throw new CaptionError('PHOTO_NOT_FOUND');
    const recorded = eligibility.source === 'masked' ? photo.ai.maskedSha256 : photo.sha256;
    if (recorded && sha256Hex(original) !== recorded) return { ok: false, discarded: true, reason: 'PHOTO_REPLACED' };

    // 모델에는 처리한 사진(메타데이터 제거)과 사용자가 고른 공간 라벨만 보낸다
    const image = await (this.d.sanitize ?? sanitizeForUpload)(original);
    const spaceLabel = photo.spaceLabel !== '기타 실내' ? photo.spaceLabel : undefined;

    let rawText: string;
    try {
      ({ rawText } = await this.limiter.run(() => provider.generate({ model: s.model, image: { mimeType: image.mimeType, bytes: image.bytes }, spaceLabel, timeoutMs: this.d.timeoutMs ?? 30_000 }, this.d.env)));
    } catch (e) {
      const ce = e instanceof CaptionError ? e : new CaptionError('NETWORK');
      this.log('caption failed', { provider: s.provider, model: s.model, photoId, code: ce.code, detail: ce.detail });
      throw ce;
    }
    const result = parseModelJson(rawText);

    // 응답을 기다리는 동안 사진이 교체·변경되었는지 다시 확인한다
    const latest = this.d.readProject(projectId)?.photos.find((p) => p.photoId === photoId);
    if (!latest) return { ok: false, discarded: true, reason: 'PHOTO_NOT_FOUND' };
    if (imageVersionOf(latest) !== version || !aiSendEligibility(latest).ok) return { ok: false, discarded: true, reason: 'PHOTO_REPLACED' };

    this.log('caption ok', { provider: s.provider, model: s.model, photoId });
    return { ok: true, draft: makeDraft(result, { provider: s.provider, model: s.model, imageVersion: version, now: this.now() }), request: { photoId, imageVersion: version } };
  }
}

export const errorBody = (e: unknown): { status: number; body: { error: { code: CaptionErrorCode | 'BAD_REQUEST'; message: string } } } => {
  if (e instanceof CaptionError) {
    const status = ['AI_DISABLED', 'CONSENT_REQUIRED', 'NO_KEY', 'PHOTO_NOT_ALLOWED', 'PROVIDER_UNAVAILABLE'].includes(e.code) ? 409 : e.code === 'PHOTO_NOT_FOUND' ? 404 : 502;
    return { status, body: { error: { code: e.code, message: e.message } } };
  }
  return { status: 400, body: { error: { code: 'BAD_REQUEST', message: (e as Error)?.message ?? '요청이 올바르지 않습니다' } } };
};
