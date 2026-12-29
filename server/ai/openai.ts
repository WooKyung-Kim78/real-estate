import { CAPTION_INSTRUCTIONS, CAPTION_JSON_SCHEMA } from '../../src/lib/ai/instructions';
import { CaptionError, type VisionCaptionInput, type VisionCaptionProvider } from '../../src/lib/ai/types';
import { toNetworkError } from './network';

/**
 * OpenAI Responses API 공급자.
 * - 키는 로컬 백엔드 환경 변수 OPENAI_API_KEY 에서만 읽는다 (반환·로그·저장 금지).
 * - store:false, 도구(웹 검색 등) 미사용. 모델에는 처리된 사진 1장과 사용자가 확인한 공간 라벨만 보낸다.
 */

export const OPENAI_RESPONSES_URL = 'https://api.openai.com/v1/responses';
export const OPENAI_DEFAULT_MODEL = 'gpt-5.4-mini';

type FetchLike = (url: string, init: RequestInit) => Promise<Response>;

export function buildOpenAiRequest(input: VisionCaptionInput): Record<string, unknown> {
  const dataUrl = `data:${input.image.mimeType};base64,${Buffer.from(input.image.bytes).toString('base64')}`;
  const label = input.spaceLabel ? `사용자가 확인한 공간 라벨: ${input.spaceLabel}` : '공간 라벨 없음';
  return {
    model: input.model,
    store: false,
    instructions: CAPTION_INSTRUCTIONS,
    input: [
      {
        role: 'user',
        content: [
          { type: 'input_text', text: `${label}\n이 사진 1장의 자막 초안을 작성하세요.` },
          { type: 'input_image', image_url: dataUrl },
        ],
      },
    ],
    text: { format: { type: 'json_schema', name: 'photo_caption', strict: true, schema: CAPTION_JSON_SCHEMA } },
    max_output_tokens: 1500,
  };
}

const safeCode = (v: unknown): string | undefined => (typeof v === 'string' && /^[\w.-]{1,60}$/.test(v) ? v : undefined);

/** HTTP 실패를 사용자 안내용 오류로 분류한다. 공급자 원문 메시지는 키 조각이 섞일 수 있어 사용하지 않는다. */
export function classifyOpenAiFailure(status: number, body: unknown): CaptionError {
  const err = (body as { error?: { code?: unknown; type?: unknown } } | null)?.error;
  const code = safeCode(err?.code) ?? safeCode(err?.type);
  const detail = `http ${status}${code ? ` ${code}` : ''}`;
  if (status === 401 || status === 403) return new CaptionError('AUTH', detail);
  if (status === 404 || (status === 400 && /model/i.test(code ?? ''))) return new CaptionError('MODEL', detail);
  if (status === 429) return new CaptionError('RATE_LIMIT', detail);
  if (status === 408 || status >= 500) return new CaptionError('PROVIDER_ERROR', detail);
  return new CaptionError('PROVIDER_ERROR', detail, `공급자가 요청을 거부했습니다(${detail}). 사진 형식과 모델 설정을 확인하세요.`);
}

function extractText(json: Record<string, any>): string {
  if (json.status === 'incomplete') throw new CaptionError('INVALID_RESPONSE', 'incomplete');
  if (typeof json.output_text === 'string' && json.output_text) return json.output_text;
  for (const item of json.output ?? []) {
    if (item?.type !== 'message') continue;
    for (const c of item.content ?? []) {
      if (c?.type === 'refusal') throw new CaptionError('INVALID_RESPONSE', 'refusal');
      if (c?.type === 'output_text' && typeof c.text === 'string') return c.text;
    }
  }
  throw new CaptionError('INVALID_RESPONSE', 'no-output-text');
}

export class OpenAiProvider implements VisionCaptionProvider {
  readonly id = 'openai';
  readonly label = 'OpenAI';
  readonly defaultModel = OPENAI_DEFAULT_MODEL;
  readonly keyEnvName = 'OPENAI_API_KEY';
  readonly dataNotice = '응답을 저장하지 않도록(store:false) 요청하지만, 공급자의 오남용 감시용 로그가 기본 최대 30일 보관될 수 있습니다. API 로 보낸 내용은 기본적으로 모델 학습에 쓰이지 않습니다.';

  destination(): string {
    try {
      return new URL(this.url).host;
    } catch {
      return this.url;
    }
  }

  constructor(
    private readonly fetchImpl: FetchLike = (url, init) => fetch(url, init),
    private readonly url: string = OPENAI_RESPONSES_URL,
  ) {}

  isKeyConfigured(env: Record<string, string | undefined>): boolean {
    return !!env.OPENAI_API_KEY?.trim();
  }

  async generate(input: VisionCaptionInput, env: Record<string, string | undefined>): Promise<{ rawText: string }> {
    const key = env.OPENAI_API_KEY?.trim();
    if (!key) throw new CaptionError('NO_KEY');
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), input.timeoutMs);
    try {
      let res: Response;
      try {
        res = await this.fetchImpl(this.url, {
          method: 'POST',
          headers: { 'content-type': 'application/json', authorization: `Bearer ${key}` },
          body: JSON.stringify(buildOpenAiRequest(input)),
          signal: controller.signal,
        });
      } catch (e) {
        if (controller.signal.aborted || (e as Error)?.name === 'AbortError') throw new CaptionError('TIMEOUT');
        throw toNetworkError(e);
      }
      const body: unknown = await res.json().catch(() => null);
      if (!res.ok) throw classifyOpenAiFailure(res.status, body);
      if (!body || typeof body !== 'object') throw new CaptionError('INVALID_RESPONSE', 'not-json');
      return { rawText: extractText(body as Record<string, any>) };
    } catch (e) {
      if (e instanceof CaptionError) throw e;
      if (controller.signal.aborted) throw new CaptionError('TIMEOUT');
      throw new CaptionError('NETWORK');
    } finally {
      clearTimeout(timer);
    }
  }
}
