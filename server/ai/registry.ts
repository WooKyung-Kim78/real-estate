import type { VisionCaptionProvider } from '../../src/lib/ai/types';
import { ClaudeProvider } from './claude';
import { GeminiProvider } from './gemini';
import { createAiNetwork, type AiNetwork, type NetworkMode } from './network';
import { OpenAiProvider } from './openai';
import { OpenAiCompatibleProvider, type CompatConfig } from './openaiCompat';

/**
 * 공급자 등록 구조. 등록된(= 실제 구현된) 공급자만 설정 화면에 선택지로 나타난다.
 * 새 공급자는 VisionCaptionProvider 를 구현해 buildRegistry() 에 register() 한 줄만 추가하면 된다.
 */
export class ProviderRegistry {
  private readonly providers = new Map<string, VisionCaptionProvider>();
  private readonly adminOnly = new Set<string>();
  /** 공급자 호출이 지나가는 네트워크 경로 (설정 화면 표시용) */
  networkMode: NetworkMode = 'direct';

  register(p: VisionCaptionProvider, opts: { adminOnly?: boolean } = {}): this {
    this.providers.set(p.id, p);
    if (opts.adminOnly) this.adminOnly.add(p.id);
    return this;
  }
  get(id: string): VisionCaptionProvider | undefined {
    return this.providers.get(id);
  }
  isAdminOnly(id: string): boolean {
    return this.adminOnly.has(id);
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
 * 루프백이 아닌 주소와 운영 환경에서는 무시한다 (API 키가 임의의 외부 주소로 나가지 않게 한다).
 */
export function localTestEndpoint(env: Record<string, string | undefined>): string | undefined {
  const raw = env.OPENAI_RESPONSES_URL_LOCAL_TEST;
  if (!raw || env.NODE_ENV === 'production') return undefined;
  try {
    const u = new URL(raw);
    return u.protocol === 'http:' && (u.hostname === '127.0.0.1' || u.hostname === 'localhost') ? u.toString() : undefined;
  } catch {
    return undefined;
  }
}

export const PROVIDER_IDS = { openai: 'openai', gemini: 'gemini', anthropic: 'anthropic', compat: 'openai-compatible' } as const;

export interface RegistryOptions {
  env?: Record<string, string | undefined>;
  network?: AiNetwork;
  /** 관리자가 설정한 OpenAI 호환 API. 관리자 요청일 때만 전달한다. */
  compat?: CompatConfig | null;
}

/** 요청한 사용자에 맞는 공급자 목록을 만든다. 일반 사용자는 OpenAI·Gemini·Claude 만, 관리자는 설정된 OpenAI 호환 API 도 쓸 수 있다. */
export function buildRegistry(opts: RegistryOptions = {}): ProviderRegistry {
  const env = opts.env ?? process.env;
  // 사내 PAC/프록시 환경을 위해 모든 공급자가 같은 네트워크 계층(AI_PAC_URL / AI_PROXY_URL)을 통해 호출한다
  const net = opts.network ?? createAiNetwork(env);
  const registry = new ProviderRegistry()
    .register(new OpenAiProvider(net.fetch, localTestEndpoint(env)))
    .register(new GeminiProvider(net.fetch))
    .register(new ClaudeProvider(net.fetch));
  if (opts.compat) registry.register(new OpenAiCompatibleProvider(opts.compat, net.fetch), { adminOnly: true });
  registry.networkMode = net.mode;
  return registry;
}
