import { CaptionError } from '../../src/lib/ai/types';
import { toNetworkError, type FetchLike } from './network';

/**
 * 공급자 HTTP 호출 공통부: 타임아웃, 네트워크 오류 분류, JSON 파싱, HTTP 오류 분류.
 * 공급자 원문 오류 메시지에는 키 조각이 섞일 수 있으므로 어떤 경우에도 사용자 안내·로그에 쓰지 않는다.
 */
export async function postJson(
  fetchImpl: FetchLike,
  url: string,
  headers: Record<string, string>,
  body: unknown,
  timeoutMs: number,
  classify: (status: number, body: unknown) => CaptionError,
): Promise<Record<string, any>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let res: Response;
    try {
      res = await fetchImpl(url, { method: 'POST', headers: { 'content-type': 'application/json', ...headers }, body: JSON.stringify(body), signal: controller.signal });
    } catch (e) {
      if (controller.signal.aborted || (e as Error)?.name === 'AbortError') throw new CaptionError('TIMEOUT');
      throw toNetworkError(e);
    }
    const parsed: unknown = await res.json().catch(() => null);
    if (!res.ok) throw classify(res.status, parsed);
    if (!parsed || typeof parsed !== 'object') throw new CaptionError('INVALID_RESPONSE', 'not-json');
    return parsed as Record<string, any>;
  } catch (e) {
    if (e instanceof CaptionError) throw e;
    if (controller.signal.aborted) throw new CaptionError('TIMEOUT');
    throw toNetworkError(e);
  } finally {
    clearTimeout(timer);
  }
}

const safeCode = (v: unknown): string | undefined => (typeof v === 'string' && /^[\w.-]{1,60}$/.test(v) ? v : undefined);
export { safeCode };
