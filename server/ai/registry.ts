import type { VisionCaptionProvider } from '../../src/lib/ai/types';
import { OpenAiProvider } from './openai';
import { OpenAiCompatibleProvider, readCompatConfig } from './openaiCompat';
import { createAiNetwork, type NetworkMode } from './network';

/**
 * 공급자 등록 구조. 등록된(= 실제 구현된) 공급자만 설정 화면에 선택지로 나타난다.
 * Google Gemini 를 추가하려면 VisionCaptionProvider 를 구현해 createDefaultRegistry() 에 register() 한 줄만 추가한다.
 */
export class ProviderRegistry {
  private readonly providers = new Map<string, VisionCaptionProvider>();
  /** 공급자 호출이 지나가는 네트워크 경로 (설정 화면 표시용) */
  networkMode: NetworkMode = 'direct';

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
  // 사내 PAC/프록시 환경을 위해 모든 공급자가 같은 네트워크 계층(AI_PAC_URL / AI_PROXY_URL)을 통해 호출한다
  const net = createAiNetwork(env);
  const registry = new ProviderRegistry().register(new OpenAiProvider(net.fetch, localTestEndpoint(env)));
  registry.networkMode = net.mode;
  // 게이트웨이 주소가 환경 변수로 설정되고 안전한 경우에만 선택지에 나타난다
  const compat = readCompatConfig(env);
  if (compat) registry.register(new OpenAiCompatibleProvider(compat, net.fetch));
  else if (env.OPENAI_COMPAT_BASE_URL?.trim()) console.warn('[ai] OPENAI_COMPAT_BASE_URL 이 올바르지 않아 무시합니다 (https 주소만 허용, 루프백은 http 허용)');
  return registry;
}
