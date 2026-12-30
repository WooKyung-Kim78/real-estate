import crypto from 'node:crypto';
import type { ConnectionState, PublicAiSettings } from '../../src/lib/app-types';
import { imageVersionOf, aiSendEligibility, makeDraft, parseJsonText, parseModelJson } from '../../src/lib/ai/guard';
import { buildIntakePreview, INTAKE_TEXT_MAX, IntakeResultSchema, intakeTask, redactForAi, type IntakePreview } from '../../src/lib/ai/intake';
import { CaptionError, ERROR_MESSAGE, type AiDraft, type CaptionErrorCode } from '../../src/lib/ai/types';
import type { Project } from '../../src/lib/schema';
import { sanitizeForUpload } from './sanitize';
import { makeConnectionTestImage } from './testImage';
import type { ProviderRegistry } from './registry';
import { patchSettings, type AiSettings, type SettingsStore } from './settings';

export type { ConnectionState, PublicAiSettings };

export interface AiServiceDeps {
  registry: ProviderRegistry;
  store: SettingsStore;
  /** 사용자의 자격 증명 맵: 공급자의 keyEnvName → 복호화된 키. 서버 밖으로 나가지 않는다. */
  env: Record<string, string | undefined>;
  readProject(id: string): Project | null;
  /** 사진 src 에 해당하는 파일을 읽는다 (허용 폴더 밖이거나 다른 사용자의 파일이면 null) */
  readPhotoFile(src: string): Promise<Uint8Array | null>;
  sanitize?: typeof sanitizeForUpload;
  makeTestImage?: typeof makeConnectionTestImage;
  now?: () => Date;
  timeoutMs?: number;
  /** 동시에 공급자에 보내는 요청 수 (기본 2). limiter 를 주입하면 여러 요청·사용자가 한도를 공유한다. */
  maxConcurrent?: number;
  limiter?: Semaphore;
  log?: (msg: string, fields: Record<string, unknown>) => void;
}

export type GenerateResult =
  | { ok: true; draft: AiDraft; request: { photoId: string; imageVersion: string } }
  | { ok: false; discarded: true; reason: 'PHOTO_REPLACED' | 'PHOTO_NOT_FOUND' };

export class Semaphore {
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
    this.limiter = d.limiter ?? new Semaphore(d.maxConcurrent ?? 2);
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
      providers: this.d.registry.selectable().map((x) => ({
        id: x.id,
        label: x.label,
        defaultModel: x.defaultModel,
        destination: x.destination(),
        dataNotice: x.dataNotice,
        keyConfigured: x.isKeyConfigured(this.d.env),
        adminOnly: this.d.registry.isAdminOnly(x.id),
      })),
      keyConfigured: !!p?.isKeyConfigured(this.d.env),
      consentAcknowledged: s.consent?.provider === s.provider,
      textConsentAcknowledged: s.textConsent?.provider === s.provider,
      network: this.d.registry.networkMode,
      connection: s.connection,
    };
  }

  updateSettings(patch: { enabled?: boolean; provider?: string; model?: string }): PublicAiSettings {
    this.d.store.save(patchSettings(this.d.store.load(), patch, this.d.registry));
    return this.publicSettings();
  }

  acknowledgeConsent(provider: string, kind: 'photo' | 'text' = 'photo'): PublicAiSettings {
    const s = this.d.store.load();
    if (provider !== s.provider) throw new Error('현재 선택된 공급자에 대해서만 확인할 수 있습니다');
    const rec = { provider, acknowledgedAt: this.now().toISOString() };
    this.d.store.save(kind === 'text' ? { ...s, textConsent: rec } : { ...s, consent: rec });
    return this.publicSettings();
  }

  /**
   * 매물 메모 → 기초 데이터 초안. 메모(주소·금액 포함)는 사용자가 텍스트 전송에 동의한 공급자에만 보내고, 연락처는 지운 뒤 보낸다.
   * 사진·다른 매물 정보는 보내지 않으며 결과는 저장하지 않는다(초안). 모델 응답은 Zod 로 검증하고 금액·면적은 코드로 다시 대조한다.
   */
  async extractListing(text: string): Promise<{ preview: IntakePreview; provider: string; model: string; analyzedAt: string }> {
    const s = this.d.store.load();
    const provider = this.requireReady(s);
    if (s.textConsent?.provider !== s.provider) throw new CaptionError('TEXT_CONSENT_REQUIRED');
    const source = text.replace(/\r\n/g, '\n').trim();
    if (!source) throw new Error('매물 메모를 입력하세요');
    if (source.length > INTAKE_TEXT_MAX) throw new Error(`매물 메모는 ${INTAKE_TEXT_MAX}자 이하여야 합니다`);
    const red = redactForAi(source);
    let rawText: string;
    try {
      ({ rawText } = await this.limiter.run(() => provider.generate({ model: s.model, task: intakeTask(red.text), timeoutMs: this.d.timeoutMs ?? 60_000 }, this.d.env)));
    } catch (e) {
      const ce = e instanceof CaptionError ? e : new CaptionError('NETWORK');
      this.log('intake failed', { provider: s.provider, model: s.model, code: ce.code, detail: ce.detail }); // 메모 내용은 기록하지 않는다
      throw ce;
    }
    const INVALID = '모델 응답을 해석하지 못했습니다. 모델이 JSON 형식으로 답하지 않았을 수 있습니다. 관리자 호환 API 라면 설정의 JSON 모드를 ‘prompt’ 로 바꾸거나 다른 모델을 사용해 보세요.';
    let json: unknown;
    try {
      json = parseJsonText(rawText);
    } catch {
      this.log('intake invalid', { provider: s.provider, model: s.model, reason: 'json-parse', length: rawText.length }); // 응답 본문은 기록하지 않는다
      throw new CaptionError('INVALID_RESPONSE', 'intake-json', INVALID);
    }
    const parsed = IntakeResultSchema.safeParse(json);
    if (!parsed.success) {
      const paths = [...new Set(parsed.error.issues.map((i) => i.path.join('.') || '(최상위)'))].slice(0, 5);
      this.log('intake invalid', { provider: s.provider, model: s.model, issues: paths });
      throw new CaptionError('INVALID_RESPONSE', 'intake-zod', `${INVALID} (문제 항목: ${paths.join(', ')})`);
    }
    this.log('intake ok', { provider: s.provider, model: s.model });
    return { preview: buildIntakePreview(parsed.data, source, { contactsRedacted: red.redacted }), provider: s.provider, model: s.model, analyzedAt: this.now().toISOString() };
  }

  private requireReady(s: AiSettings) {
    if (!s.enabled) throw new CaptionError('AI_DISABLED');
    const provider = this.d.registry.get(s.provider);
    if (!provider) throw new CaptionError('PROVIDER_UNAVAILABLE');
    if (!provider.isKeyConfigured(this.d.env)) throw new CaptionError('NO_KEY');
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

    // 모델에는 처리한 사진(메타데이터 제거), 사용자가 고른 공간 라벨, 그리고 메모에서 가져온 사진 관련 사실(짧은 문장)만 보낸다
    const image = await (this.d.sanitize ?? sanitizeForUpload)(original);
    const spaceLabel = photo.spaceLabel !== '기타 실내' ? photo.spaceLabel : undefined;
    const noteFacts = [...new Set((project.intake?.photoFacts ?? []).filter((f) => !spaceLabel || f.space === spaceLabel).map((f) => f.text))].slice(0, 8);

    let rawText: string;
    try {
      ({ rawText } = await this.limiter.run(() => provider.generate({ model: s.model, image: { mimeType: image.mimeType, bytes: image.bytes }, spaceLabel, noteFacts, timeoutMs: this.d.timeoutMs ?? 30_000 }, this.d.env)));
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
    return { ok: true, draft: makeDraft(result, { provider: s.provider, model: s.model, imageVersion: version, now: this.now(), allowedFacts: noteFacts }), request: { photoId, imageVersion: version } };
  }
}

export const errorBody = (e: unknown): { status: number; body: { error: { code: CaptionErrorCode | 'BAD_REQUEST'; message: string } } } => {
  if (e instanceof CaptionError) {
    const status = ['AI_DISABLED', 'CONSENT_REQUIRED', 'TEXT_CONSENT_REQUIRED', 'NO_KEY', 'PHOTO_NOT_ALLOWED', 'PROVIDER_UNAVAILABLE'].includes(e.code) ? 409 : e.code === 'PHOTO_NOT_FOUND' ? 404 : 502;
    return { status, body: { error: { code: e.code, message: e.message } } };
  }
  return { status: 400, body: { error: { code: 'BAD_REQUEST', message: (e as Error)?.message ?? '요청이 올바르지 않습니다' } } };
};
