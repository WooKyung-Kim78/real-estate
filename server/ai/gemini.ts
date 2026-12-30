import { captionTask } from '../../src/lib/ai/instructions';
import { CaptionError, type VisionCaptionInput, type VisionCaptionProvider } from '../../src/lib/ai/types';
import { postJson, safeCode } from './http';
import type { FetchLike } from './network';

/**
 * Google Gemini (Generative Language API) 공급자.
 * 주의: Google AI Studio 의 **무료 구간** 키는 보낸 프롬프트·이미지가 Google 제품 개선에 쓰일 수 있다. 실제 매물 사진은 유료(결제 연결) 키로만 보내야 한다.
 * 키는 x-goog-api-key 헤더로 보내고(주소에 넣지 않아 로그에 남지 않음), 모델에는 처리된 사진 1장과 공간 라벨만 보낸다.
 */
export const GEMINI_BASE_URL = 'https://generativelanguage.googleapis.com';
/** 시작값이며 설정에서 바꿀 수 있다. 계정에서 쓸 수 있는 모델인지는 연결 테스트가 확인한다. */
export const GEMINI_DEFAULT_MODEL = 'gemini-3.5-flash-lite';

/**
 * 공통 JSON Schema → Gemini responseSchema(OpenAPI 부분집합). 길이·문장 수 제한은 서버의 Zod 검증이 최종 판단한다.
 * type 은 대문자, ['string','null'] 은 nullable, additionalProperties 는 지원하지 않으므로 제거한다.
 */
export function toGeminiSchema(s: any): any {
  const out: any = {};
  let type = s.type;
  if (Array.isArray(type)) {
    if (type.includes('null')) out.nullable = true;
    type = type.find((t: string) => t !== 'null');
  }
  if (type) out.type = String(type).toUpperCase();
  if (Array.isArray(s.enum)) out.enum = s.enum.filter((v: unknown) => v !== null);
  if (s.properties) out.properties = Object.fromEntries(Object.entries(s.properties).map(([k, v]) => [k, toGeminiSchema(v)]));
  if (s.required) out.required = s.required;
  if (s.items) out.items = toGeminiSchema(s.items);
  return out;
}

export function buildGeminiRequest(input: VisionCaptionInput): Record<string, unknown> {
  const t = input.task ?? captionTask(input);
  const parts: Record<string, unknown>[] = [{ text: t.userText }];
  if (input.image) parts.push({ inline_data: { mime_type: input.image.mimeType, data: Buffer.from(input.image.bytes).toString('base64') } });
  return {
    systemInstruction: { parts: [{ text: t.instructions }] },
    contents: [{ role: 'user', parts }],
    generationConfig: { responseMimeType: 'application/json', responseSchema: toGeminiSchema(t.schema), maxOutputTokens: t.maxOutputTokens ?? 1500, temperature: 0.3 },
  };
}

/** Google API 오류는 HTTP 400 으로 ‘키 무효’를 보내기도 하므로 error.status 와 details[].reason 으로 구분한다. */
export function classifyGeminiFailure(status: number, body: unknown): CaptionError {
  const err = (body as { error?: { status?: unknown; details?: { reason?: unknown }[] } } | null)?.error;
  const gstatus = safeCode(err?.status);
  const reason = (err?.details ?? []).map((d) => safeCode(d?.reason)).find(Boolean);
  const detail = `http ${status}${gstatus ? ` ${gstatus}` : ''}${reason ? ` ${reason}` : ''}`;
  if (status === 401 || status === 403 || reason === 'API_KEY_INVALID' || gstatus === 'UNAUTHENTICATED' || gstatus === 'PERMISSION_DENIED') return new CaptionError('AUTH', detail);
  if (status === 404 || gstatus === 'NOT_FOUND') return new CaptionError('MODEL', detail);
  if (status === 429 || gstatus === 'RESOURCE_EXHAUSTED') return new CaptionError('RATE_LIMIT', detail);
  if (status === 408 || status >= 500) return new CaptionError('PROVIDER_ERROR', detail);
  return new CaptionError('PROVIDER_ERROR', detail, `공급자가 요청을 거부했습니다(${detail}). 사진 형식과 모델 설정을 확인하세요.`);
}

function extractText(json: Record<string, any>): string {
  if (json.promptFeedback?.blockReason) throw new CaptionError('INVALID_RESPONSE', `blocked ${safeCode(json.promptFeedback.blockReason) ?? ''}`.trim());
  const cand = json.candidates?.[0];
  if (!cand) throw new CaptionError('INVALID_RESPONSE', 'no-candidates');
  const finish = safeCode(cand.finishReason);
  if (finish && !['STOP', 'FINISH_REASON_UNSPECIFIED'].includes(finish)) throw new CaptionError('INVALID_RESPONSE', `finish ${finish}`);
  const text = (cand.content?.parts ?? []).map((p: any) => (typeof p?.text === 'string' ? p.text : '')).join('');
  if (!text.trim()) throw new CaptionError('INVALID_RESPONSE', 'no-text');
  return text;
}

export class GeminiProvider implements VisionCaptionProvider {
  readonly id = 'gemini';
  readonly label = 'Google Gemini';
  readonly defaultModel = GEMINI_DEFAULT_MODEL;
  readonly keyEnvName = 'GEMINI_API_KEY';
  readonly dataNotice =
    '무료(체험) 키는 보낸 사진·내용이 Google 의 제품 개선에 사용될 수 있고 검토자가 볼 수 있습니다. 실제 의뢰 매물 사진은 결제가 연결된 유료 키로만 보내세요. 유료 구간도 안전 점검용 로그가 일정 기간 보관될 수 있습니다.';

  constructor(
    private readonly fetchImpl: FetchLike = (url, init) => fetch(url, init),
    private readonly baseUrl: string = GEMINI_BASE_URL,
  ) {}

  destination(): string {
    return new URL(this.baseUrl).host;
  }
  isKeyConfigured(env: Record<string, string | undefined>): boolean {
    return !!env.GEMINI_API_KEY?.trim();
  }

  async generate(input: VisionCaptionInput, env: Record<string, string | undefined>): Promise<{ rawText: string }> {
    const key = env.GEMINI_API_KEY?.trim();
    if (!key) throw new CaptionError('NO_KEY');
    const model = input.model.replace(/^models\//, '');
    if (!/^[A-Za-z0-9._-]{1,80}$/.test(model)) throw new CaptionError('MODEL', 'invalid-model-id');
    const json = await postJson(this.fetchImpl, `${this.baseUrl}/v1beta/models/${model}:generateContent`, { 'x-goog-api-key': key }, buildGeminiRequest(input), input.timeoutMs, classifyGeminiFailure);
    return { rawText: extractText(json) };
  }
}
