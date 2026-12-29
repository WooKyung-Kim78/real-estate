import { CAPTION_INSTRUCTIONS, CAPTION_JSON_SCHEMA } from '../../src/lib/ai/instructions';
import { CaptionError, type VisionCaptionInput, type VisionCaptionProvider } from '../../src/lib/ai/types';
import { toNetworkError } from './network';
import { classifyOpenAiFailure } from './openai';

/**
 * OpenAI 호환 Chat Completions 게이트웨이 공급자 (사내/사설 게이트웨이 등).
 * 전송처·키·모델은 모두 로컬 백엔드 환경 변수로 지정하며, 환경 변수가 없으면 등록되지 않아 설정 화면에 나타나지 않는다.
 *   OPENAI_COMPAT_BASE_URL       예: https://gateway.example.com/api/v2  (https 만, 개발 모의 서버용 루프백 http 허용)
 *   OPENAI_COMPAT_API_KEY        Bearer 키 (화면·로그·저장 금지)
 *   OPENAI_COMPAT_DEFAULT_MODEL  선택. 기본 gpt-5.1
 *   OPENAI_COMPAT_LABEL          선택. 설정 화면에 보일 이름
 *   OPENAI_COMPAT_JSON_MODE      json_schema(기본) | prompt  — 게이트웨이가 response_format 을 거부하면 prompt
 * 요청 본문에는 처리된 사진 1장과 사용자가 확인한 공간 라벨만 넣고 도구는 쓰지 않는다. 응답은 항상 Zod 로 다시 검증한다.
 */

type FetchLike = (url: string, init: RequestInit) => Promise<Response>;

export interface CompatConfig {
  baseUrl: string;
  label: string;
  defaultModel: string;
  jsonMode: 'json_schema' | 'prompt';
}

/** 환경 변수에서 설정을 읽는다. 없거나 안전하지 않으면(비 https, 인증정보 포함 등) undefined. */
export function readCompatConfig(env: Record<string, string | undefined>): CompatConfig | undefined {
  const raw = env.OPENAI_COMPAT_BASE_URL?.trim();
  if (!raw) return undefined;
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return undefined;
  }
  const loopback = u.hostname === '127.0.0.1' || u.hostname === 'localhost';
  if (u.username || u.password) return undefined;
  if (!(u.protocol === 'https:' || (u.protocol === 'http:' && loopback))) return undefined;
  return {
    baseUrl: u.toString().replace(/\/+$/, ''),
    label: env.OPENAI_COMPAT_LABEL?.trim() || 'OpenAI 호환 API',
    defaultModel: env.OPENAI_COMPAT_DEFAULT_MODEL?.trim() || 'gpt-5.1',
    jsonMode: env.OPENAI_COMPAT_JSON_MODE?.trim() === 'prompt' ? 'prompt' : 'json_schema',
  };
}

export function buildCompatRequest(input: VisionCaptionInput, jsonMode: CompatConfig['jsonMode']): Record<string, unknown> {
  const dataUrl = `data:${input.image.mimeType};base64,${Buffer.from(input.image.bytes).toString('base64')}`;
  const label = input.spaceLabel ? `사용자가 확인한 공간 라벨: ${input.spaceLabel}` : '공간 라벨 없음';
  const system = jsonMode === 'prompt' ? `${CAPTION_INSTRUCTIONS}\n\n다른 텍스트 없이 위 형식의 JSON 객체 하나만 출력하세요.` : CAPTION_INSTRUCTIONS;
  return {
    model: input.model,
    messages: [
      { role: 'system', content: system },
      {
        role: 'user',
        content: [
          { type: 'text', text: `${label}\n이 사진 1장의 자막 초안을 작성하세요.` },
          { type: 'image_url', image_url: { url: dataUrl } },
        ],
      },
    ],
    ...(jsonMode === 'json_schema' ? { response_format: { type: 'json_schema', json_schema: { name: 'photo_caption', strict: true, schema: CAPTION_JSON_SCHEMA } } } : {}),
  };
}

function extractContent(json: Record<string, any>): string {
  const choice = json.choices?.[0];
  if (!choice) throw new CaptionError('INVALID_RESPONSE', 'no-choices');
  if (choice.finish_reason === 'length' || choice.finish_reason === 'content_filter') throw new CaptionError('INVALID_RESPONSE', `finish ${choice.finish_reason}`);
  const msg = choice.message;
  if (msg?.refusal) throw new CaptionError('INVALID_RESPONSE', 'refusal');
  const c = msg?.content;
  if (typeof c === 'string' && c.trim()) return c;
  if (Array.isArray(c)) {
    const text = c.map((p: any) => (typeof p?.text === 'string' ? p.text : '')).join('');
    if (text.trim()) return text;
  }
  throw new CaptionError('INVALID_RESPONSE', 'no-content');
}

export class OpenAiCompatibleProvider implements VisionCaptionProvider {
  readonly id = 'openai-compatible';
  readonly keyEnvName = 'OPENAI_COMPAT_API_KEY';
  readonly label: string;
  readonly defaultModel: string;

  constructor(
    private readonly cfg: CompatConfig,
    private readonly fetchImpl: FetchLike = (url, init) => fetch(url, init),
  ) {
    this.label = cfg.label;
    this.defaultModel = cfg.defaultModel;
  }

  get dataNotice(): string {
    return `사진은 사용자가 설정한 게이트웨이(${this.destination()})로 전송됩니다. 보관·로그·학습 정책은 해당 게이트웨이 운영 주체의 정책을 따르며 이 앱이 확인하거나 통제할 수 없습니다. 개인 사업 자료를 조직(회사)의 AI 플랫폼으로 보내는 것이 허용되는지 먼저 확인하세요.`;
  }

  destination(): string {
    return new URL(this.cfg.baseUrl).host;
  }

  isKeyConfigured(env: Record<string, string | undefined>): boolean {
    return !!env.OPENAI_COMPAT_API_KEY?.trim();
  }

  async generate(input: VisionCaptionInput, env: Record<string, string | undefined>): Promise<{ rawText: string }> {
    const key = env.OPENAI_COMPAT_API_KEY?.trim();
    if (!key) throw new CaptionError('NO_KEY');
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), input.timeoutMs);
    try {
      let res: Response;
      try {
        res = await this.fetchImpl(`${this.cfg.baseUrl}/chat/completions`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', authorization: `Bearer ${key}` },
          body: JSON.stringify(buildCompatRequest(input, this.cfg.jsonMode)),
          signal: controller.signal,
        });
      } catch (e) {
        if (controller.signal.aborted || (e as Error)?.name === 'AbortError') throw new CaptionError('TIMEOUT');
        throw toNetworkError(e);
      }
      const body: unknown = await res.json().catch(() => null);
      if (!res.ok) throw classifyOpenAiFailure(res.status, body);
      if (!body || typeof body !== 'object') throw new CaptionError('INVALID_RESPONSE', 'not-json');
      return { rawText: extractContent(body as Record<string, any>) };
    } catch (e) {
      if (e instanceof CaptionError) throw e;
      if (controller.signal.aborted) throw new CaptionError('TIMEOUT');
      throw new CaptionError('NETWORK');
    } finally {
      clearTimeout(timer);
    }
  }
}
