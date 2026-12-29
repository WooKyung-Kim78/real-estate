import fs from 'node:fs';
import { createRequire } from 'node:module';
import { Agent, ProxyAgent, fetch as undiciFetch, type Dispatcher } from 'undici';

/**
 * AI 공급자 호출용 네트워크 계층. Node 의 fetch 는 Windows 시스템 프록시나 PAC 를 따르지 않으므로
 * 사내망(PAC 프록시) 환경에서는 아래 환경 변수로 경로를 지정한다. 모두 백엔드 환경 변수이며 화면·저장소에 남기지 않는다.
 *   AI_PAC_URL    PAC 파일 주소(http/https) 또는 로컬 파일 경로. 요청 주소마다 FindProxyForURL 로 프록시를 고른다.
 *   AI_PROXY_URL  고정 프록시 (예: http://proxy.example.com:8080). 없으면 HTTPS_PROXY 를 따른다.
 * 우선순위: AI_PAC_URL > AI_PROXY_URL > HTTPS_PROXY > 직접 연결. 루프백 주소(127.0.0.1, localhost)는 항상 직접 연결한다.
 * 한계: SOCKS 프록시와 NTLM/Kerberos(통합 Windows 인증) 프록시는 지원하지 않는다. 기본 인증은 프록시 주소의 user:pass 로 가능하다.
 */

export type FetchLike = (url: string, init: RequestInit) => Promise<Response>;
export type NetworkMode = 'direct' | 'proxy' | 'pac';

import { CaptionError } from '../../src/lib/ai/types';

const CERT_CODES = new Set(['SELF_SIGNED_CERT_IN_CHAIN', 'UNABLE_TO_VERIFY_LEAF_SIGNATURE', 'DEPTH_ZERO_SELF_SIGNED_CERT', 'UNABLE_TO_GET_ISSUER_CERT_LOCALLY', 'CERT_HAS_EXPIRED', 'ERR_TLS_CERT_ALTNAME_INVALID']);
const CONNECT_HINT: Record<string, string> = {
  ENOTFOUND: '주소(DNS)를 찾지 못했습니다. 사내망이면 프록시(PAC) 설정이 필요할 수 있습니다',
  ECONNREFUSED: '연결이 거부되었습니다. 주소·포트 또는 프록시 주소를 확인하세요',
  ETIMEDOUT: '연결 시간이 초과되었습니다. 방화벽이나 프록시(PAC) 설정을 확인하세요',
  UND_ERR_CONNECT_TIMEOUT: '연결 시간이 초과되었습니다. 방화벽이나 프록시(PAC) 설정을 확인하세요',
  ECONNRESET: '연결이 끊어졌습니다. 프록시가 요청을 차단했을 수 있습니다',
};

/** fetch 단계 실패를 사용자 안내용 오류로 바꾼다. 원인 코드를 함께 알려 주되 키·주소의 인증정보는 포함하지 않는다. */
export function toNetworkError(e: unknown): CaptionError {
  if (e instanceof ProxyConfigError) return new CaptionError('NETWORK', e.code, `프록시(PAC) 설정 오류: ${e.message}. AI_PAC_URL / AI_PROXY_URL 을 확인하세요.`);
  const code = (e as { code?: string })?.code;
  const via = (e as { via?: string })?.via;
  const detail = [code, via].filter(Boolean).join(' via ');
  if (code && CERT_CODES.has(code))
    return new CaptionError('NETWORK', detail, `TLS 인증서를 신뢰하지 못했습니다(${code}). 사내 TLS 검사(보안 프록시) 인증서일 가능성이 큽니다. NODE_OPTIONS 에 --use-system-ca 를 설정하거나 NODE_EXTRA_CA_CERTS 로 사내 루트 인증서를 지정한 뒤 서버를 다시 시작하세요.`);
  if (code && CONNECT_HINT[code]) return new CaptionError('NETWORK', detail, `네트워크 오류(${code}): ${CONNECT_HINT[code]}.${via && via !== 'DIRECT' ? ` 경유: ${via}` : ''}`);
  return new CaptionError('NETWORK', detail, code ? `네트워크 오류(${code}): 인터넷·프록시·방화벽을 확인하세요.` : undefined);
}

export class ProxyConfigError extends Error {
  constructor(
    public readonly code: 'PAC_LOAD_FAILED' | 'PAC_EVAL_FAILED' | 'PAC_UNSUPPORTED' | 'PROXY_URL_INVALID',
    message: string,
  ) {
    super(message);
    this.name = 'ProxyConfigError';
  }
}

export type ProxyChoice = { kind: 'DIRECT' } | { kind: 'PROXY'; url: string } | { kind: 'UNSUPPORTED'; raw: string };

/** PAC 결과 문자열("PROXY a:8080; PROXY b:8080; DIRECT")을 순서대로 해석한다. */
export function parsePacResult(result: string): ProxyChoice[] {
  const out: ProxyChoice[] = [];
  for (const part of result.split(';').map((s) => s.trim()).filter(Boolean)) {
    const [type, ...rest] = part.split(/\s+/);
    const target = rest.join(' ');
    switch (type.toUpperCase()) {
      case 'DIRECT':
        out.push({ kind: 'DIRECT' });
        break;
      case 'PROXY':
      case 'HTTP':
        out.push({ kind: 'PROXY', url: `http://${target}` });
        break;
      case 'HTTPS':
        out.push({ kind: 'PROXY', url: `https://${target}` });
        break;
      default:
        out.push({ kind: 'UNSUPPORTED', raw: type.toUpperCase() });
    }
  }
  return out;
}

const isLoopback = (u: URL) => u.hostname === '127.0.0.1' || u.hostname === 'localhost' || u.hostname === '[::1]';

/** 로그·진단용: 사용자 이름·비밀번호 제거 */
const safeProxy = (url: string) => {
  try {
    const u = new URL(url);
    return `${u.protocol}//${u.host}`;
  } catch {
    return '(invalid)';
  }
};

type PacFn = (url: string) => Promise<string>;

async function loadPacText(source: string, fetchPac: FetchLike): Promise<string> {
  try {
    if (/^https?:\/\//i.test(source)) {
      const res = await fetchPac(source, { signal: AbortSignal.timeout(10_000) });
      if (!res.ok) throw new Error(`http ${res.status}`);
      return await res.text();
    }
    return fs.readFileSync(source.replace(/^file:\/\/\/?/i, ''), 'utf8');
  } catch (e) {
    throw new ProxyConfigError('PAC_LOAD_FAILED', `PAC 파일을 불러오지 못했습니다 (${(e as Error).message})`);
  }
}

async function compilePac(text: string): Promise<PacFn> {
  try {
    const { QuickJS } = await import('quickjs-wasi');
    const { createPacResolver } = await import('pac-resolver');
    const wasm = fs.readFileSync(createRequire(import.meta.url).resolve('quickjs-wasi/quickjs.wasm'));
    const qjs = await QuickJS.create(wasm);
    const resolver = createPacResolver(qjs as never, text);
    return (url) => resolver(url);
  } catch (e) {
    throw new ProxyConfigError('PAC_EVAL_FAILED', `PAC 파일을 해석하지 못했습니다 (${(e as Error).message})`);
  }
}

export interface AiNetwork {
  mode: NetworkMode;
  fetch: FetchLike;
  /** 테스트·진단용: 주소에 대해 시도할 경로 목록 */
  choices(url: string): Promise<ProxyChoice[]>;
}

export function createAiNetwork(env: Record<string, string | undefined>, opts: { pacTtlMs?: number } = {}): AiNetwork {
  const pacSource = env.AI_PAC_URL?.trim();
  const fixed = (env.AI_PROXY_URL ?? env.HTTPS_PROXY ?? env.https_proxy)?.trim();
  const mode: NetworkMode = pacSource ? 'pac' : fixed ? 'proxy' : 'direct';

  const direct = new Agent();
  const proxies = new Map<string, ProxyAgent>();
  const proxyAgent = (url: string) => {
    let a = proxies.get(url);
    if (!a) {
      try {
        a = new ProxyAgent(url);
      } catch {
        throw new ProxyConfigError('PROXY_URL_INVALID', '프록시 주소 형식이 올바르지 않습니다');
      }
      proxies.set(url, a);
    }
    return a;
  };

  let pac: { fn: PacFn; at: number } | undefined;
  const ttl = opts.pacTtlMs ?? 10 * 60_000;
  const getPac = async (): Promise<PacFn> => {
    if (pac && Date.now() - pac.at < ttl) return pac.fn;
    // PAC 파일 자체는 프록시 없이 직접 받는다
    const text = await loadPacText(pacSource!, (u, i) => undiciFetch(u, { ...(i as object), dispatcher: direct }) as unknown as Promise<Response>);
    pac = { fn: await compilePac(text), at: Date.now() };
    return pac.fn;
  };

  const choices = async (url: string): Promise<ProxyChoice[]> => {
    if (isLoopback(new URL(url)) || mode === 'direct') return [{ kind: 'DIRECT' }];
    if (mode === 'proxy') return [{ kind: 'PROXY', url: fixed! }];
    let result: string;
    try {
      result = await (await getPac())(url);
    } catch (e) {
      if (e instanceof ProxyConfigError) throw e;
      throw new ProxyConfigError('PAC_EVAL_FAILED', `PAC 실행 오류 (${(e as Error).message})`);
    }
    return parsePacResult(result);
  };

  const run = (url: string, init: RequestInit, dispatcher: Dispatcher) => undiciFetch(url, { ...(init as object), dispatcher }) as unknown as Promise<Response>;

  const fetchImpl: FetchLike = async (url, init) => {
    const list = await choices(url);
    const usable = list.filter((c) => c.kind !== 'UNSUPPORTED');
    if (!usable.length) throw new ProxyConfigError('PAC_UNSUPPORTED', `PAC 가 지원하지 않는 방식(${list.map((c) => (c.kind === 'UNSUPPORTED' ? c.raw : c.kind)).join(',')})만 반환했습니다. HTTP 프록시가 필요합니다`);
    let lastErr: unknown;
    // PAC 의 순서를 따르되 연결 단계 실패이면 다음 후보로 넘어간다 (HTTP 응답을 받은 뒤에는 재시도하지 않는다)
    for (const c of usable) {
      if (init.signal?.aborted) break;
      try {
        return await run(url, init, c.kind === 'PROXY' ? proxyAgent(c.url) : direct);
      } catch (e) {
        if (e instanceof ProxyConfigError || (e as Error)?.name === 'AbortError') throw e;
        lastErr = Object.assign(new Error((e as Error).message), { code: (e as { cause?: { code?: string } })?.cause?.code ?? (e as { code?: string }).code, via: c.kind === 'PROXY' ? safeProxy(c.url) : 'DIRECT' });
      }
    }
    throw lastErr ?? new Error('request failed');
  };

  return { mode, fetch: fetchImpl, choices };
}
