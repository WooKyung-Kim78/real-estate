import { CAPTION_INSTRUCTIONS } from '../../src/lib/ai/instructions';
import { CaptionError, type VisionCaptionInput, type VisionCaptionProvider } from '../../src/lib/ai/types';
import { postJson, safeCode } from './http';
import type { FetchLike } from './network';

/**
 * Anthropic Claude (Messages API) 공급자.
 * 도구·웹 검색 없이 사진 1장과 공간 라벨만 보내고, JSON 만 답하도록 지시한 뒤 서버에서 Zod 로 다시 검증한다.
 */
export const ANTHROPIC_BASE_URL = 'https://api.anthropic.com';
export const ANTHROPIC_VERSION = '2023-06-01';
/** 시작값이며 설정에서 바꿀 수 있다. 계정에서 쓸 수 있는 모델인지는 연결 테스트가 확인한다. */
export const CLAUDE_DEFAULT_MODEL = 'claude-haiku-5-5';

export function buildClaudeRequest(input: VisionCaptionInput): Record<string, unknown> {
  const label = input.spaceLabel ? `사용자가 확인한 공간 라벨: ${input.spaceLabel}` : '공간 라벨 없음';
  return {
    model: input.model,
    max_tokens: 1000,
    temperature: 0.3,
    system: `${CAPTION_INSTRUCTIONS}\n\n다른 텍스트 없이 위 형식의 JSON 객체 하나만 출력하세요.`,
    messages: [
      {
        role: 'user',
        content: [
          { type: 'image', source: { type: 'base64', media_type: input.image.mimeType, data: Buffer.from(input.image.bytes).toString('base64') } },
          { type: 'text', text: `${label}\n이 사진 1장의 자막 초안을 작성하세요.` },
        ],
      },
    ],
  };
}

export function classifyClaudeFailure(status: number, body: unknown): CaptionError {
  const err = (body as { error?: { type?: unknown; message?: unknown } } | null)?.error;
  const type = safeCode(err?.type);
  const detail = `http ${status}${type ? ` ${type}` : ''}`;
  if (status === 401 || status === 403 || type === 'authentication_error' || type === 'permission_error') return new CaptionError('AUTH', detail);
  if (status === 404 || type === 'not_found_error') return new CaptionError('MODEL', detail);
  // 잔액 부족은 400(invalid_request_error)로 오며 메시지에만 나타난다. 메시지는 판별에만 쓰고 노출하지 않는다.
  if (status === 429 || (status === 400 && typeof err?.message === 'string' && /credit balance|billing|usage limit/i.test(err.message))) return new CaptionError('RATE_LIMIT', detail);
  if (status === 408 || status === 529 || status >= 500 || type === 'overloaded_error') return new CaptionError('PROVIDER_ERROR', detail);
  return new CaptionError('PROVIDER_ERROR', detail, `공급자가 요청을 거부했습니다(${detail}). 사진 형식과 모델 설정을 확인하세요.`);
}

function extractText(json: Record<string, any>): string {
  if (json.stop_reason === 'refusal' || json.stop_reason === 'max_tokens') throw new CaptionError('INVALID_RESPONSE', `stop ${json.stop_reason}`);
  const text = (Array.isArray(json.content) ? json.content : []).map((p: any) => (p?.type === 'text' && typeof p.text === 'string' ? p.text : '')).join('');
  if (!text.trim()) throw new CaptionError('INVALID_RESPONSE', 'no-text');
  return text;
}

export class ClaudeProvider implements VisionCaptionProvider {
  readonly id = 'anthropic';
  readonly label = 'Anthropic Claude';
  readonly defaultModel = CLAUDE_DEFAULT_MODEL;
  readonly keyEnvName = 'ANTHROPIC_API_KEY';
  readonly dataNotice = 'API 로 보낸 내용은 기본적으로 모델 학습에 쓰이지 않으며 입출력은 보통 30일 이내에 삭제됩니다. 일부 모델은 30일 보관이 필수이거나, 정책 위반이 의심되면 더 오래 보관될 수 있습니다.';

  constructor(
    private readonly fetchImpl: FetchLike = (url, init) => fetch(url, init),
    private readonly baseUrl: string = ANTHROPIC_BASE_URL,
  ) {}

  destination(): string {
    return new URL(this.baseUrl).host;
  }
  isKeyConfigured(env: Record<string, string | undefined>): boolean {
    return !!env.ANTHROPIC_API_KEY?.trim();
  }

  async generate(input: VisionCaptionInput, env: Record<string, string | undefined>): Promise<{ rawText: string }> {
    const key = env.ANTHROPIC_API_KEY?.trim();
    if (!key) throw new CaptionError('NO_KEY');
    const json = await postJson(this.fetchImpl, `${this.baseUrl}/v1/messages`, { 'x-api-key': key, 'anthropic-version': ANTHROPIC_VERSION }, buildClaudeRequest(input), input.timeoutMs, classifyClaudeFailure);
    return { rawText: extractText(json) };
  }
}
