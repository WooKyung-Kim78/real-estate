import type { VisionCaptionProvider } from '../../src/lib/ai/types';
import { OpenAiProvider } from './openai';

/**
 * 공급자 등록 구조. 등록된(= 실제 구현된) 공급자만 설정 화면에 선택지로 나타난다.
 * Google Gemini 를 추가하려면 VisionCaptionProvider 를 구현해 createDefaultRegistry() 에 register() 한 줄만 추가한다.
 */
export class ProviderRegistry {
  private readonly providers = new Map<string, VisionCaptionProvider>();

  register(p: VisionCaptionProvider): this {
    this.providers.set(p.id, p);
    return this;
  }
  get(id: string): VisionCaptionProvider | undefined {
    return this.providers.get(id);
  }
  /** 선택 가능한 공급자 목록 (미구현 공급자는 포함되지 않는다) */
  selectable(): VisionCaptionProvider[] {
    return [...this.providers.values()];
  }
  get defaultId(): string {
    const first = this.selectable()[0];
    if (!first) throw new Error('등록된 AI 공급자가 없습니다');
    return first.id;
  }
}

/**
 * 개발·시험 전용: OPENAI_RESPONSES_URL_LOCAL_TEST 에 루프백(127.0.0.1/localhost) 주소를 주면 실제 OpenAI 대신 로컬 모의 서버로 보낸다.
 * 루프백이 아닌 주소는 무시한다 (API 키가 임의의 외부 주소로 나가지 않게 한다).
 */
export function localTestEndpoint(env: Record<string, string | undefined>): string | undefined {
  const raw = env.OPENAI_RESPONSES_URL_LOCAL_TEST;
  if (!raw) return undefined;
  try {
    const u = new URL(raw);
    return u.protocol === 'http:' && (u.hostname === '127.0.0.1' || u.hostname === 'localhost') ? u.toString() : undefined;
  } catch {
    return undefined;
  }
}

export function createDefaultRegistry(env: Record<string, string | undefined> = process.env): ProviderRegistry {
  return new ProviderRegistry().register(new OpenAiProvider(undefined, localTestEndpoint(env)));
}
