import type http from 'node:http';

export interface HttpConfig {
  production: boolean;
  /** 운영에서 사이트의 공개 주소 (예: https://example.com). Host/Origin 검증과 쿠키 Secure 판단에 쓴다. */
  appOrigin?: string;
  /** 리버스 프록시(Nginx) 뒤에 있을 때만 X-Forwarded-For 를 신뢰한다 */
  trustProxy: boolean;
  cookieSecure: boolean;
}

export const SESSION_COOKIE = 'sid';

export function send(res: http.ServerResponse, status: number, body: unknown, headers: Record<string, string> = {}) {
  const data = JSON.stringify(body);
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...headers });
  res.end(data);
}

export const apiError = (res: http.ServerResponse, status: number, code: string, message: string, headers: Record<string, string> = {}) => send(res, status, { error: { code, message } }, headers);

export class HttpError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export function readBody(req: http.IncomingMessage, limit: number): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const declared = Number(req.headers['content-length']);
    if (Number.isFinite(declared) && declared > limit) {
      req.resume();
      return reject(new HttpError(413, 'PAYLOAD_TOO_LARGE', '요청 본문이 너무 큽니다'));
    }
    const chunks: Buffer[] = [];
    let size = 0;
    req.on('data', (c: Buffer) => {
      size += c.length;
      if (size > limit) {
        reject(new HttpError(413, 'PAYLOAD_TOO_LARGE', '요청 본문이 너무 큽니다'));
        req.destroy();
      } else chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

export async function readJson(req: http.IncomingMessage, limit = 1_000_000): Promise<Record<string, unknown>> {
  const raw = (await readBody(req, limit)).toString('utf8');
  if (!raw.trim()) return {};
  try {
    const v = JSON.parse(raw);
    if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error('not-object');
    return v as Record<string, unknown>;
  } catch {
    throw new HttpError(400, 'BAD_JSON', '요청 형식(JSON)이 올바르지 않습니다');
  }
}

export function parseCookies(header: string | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of (header ?? '').split(';')) {
    const i = part.indexOf('=');
    if (i > 0) out[part.slice(0, i).trim()] = decodeURIComponent(part.slice(i + 1).trim());
  }
  return out;
}

export function sessionCookie(token: string, expires: Date, cfg: HttpConfig): string {
  return [`${SESSION_COOKIE}=${encodeURIComponent(token)}`, 'Path=/', 'HttpOnly', 'SameSite=Lax', `Expires=${expires.toUTCString()}`, ...(cfg.cookieSecure ? ['Secure'] : [])].join('; ');
}
export const clearCookie = (cfg: HttpConfig) => [`${SESSION_COOKIE}=`, 'Path=/', 'HttpOnly', 'SameSite=Lax', 'Expires=Thu, 01 Jan 1970 00:00:00 GMT', ...(cfg.cookieSecure ? ['Secure'] : [])].join('; ');

export function clientIp(req: http.IncomingMessage, cfg: HttpConfig): string {
  if (cfg.trustProxy) {
    const xff = String(req.headers['x-forwarded-for'] ?? '').split(',')[0].trim();
    if (xff) return xff;
  }
  return req.socket.remoteAddress ?? 'unknown';
}

const isLoopbackHost = (h: string) => h === '127.0.0.1' || h === 'localhost' || h === '[::1]';
const hostOf = (v: string) => v.toLowerCase();

/** Host 헤더 검증(DNS 리바인딩 방어). 운영은 APP_ORIGIN 의 호스트만, 개발은 루프백만 허용한다. */
export function hostAllowed(req: http.IncomingMessage, cfg: HttpConfig): boolean {
  const host = hostOf(String(req.headers.host ?? ''));
  if (!host) return false;
  if (cfg.appOrigin && host === hostOf(new URL(cfg.appOrigin).host)) return true;
  return !cfg.production && isLoopbackHost(host.replace(/:\d+$/, ''));
}

/**
 * 상태를 바꾸는 요청의 CSRF 방어: (1) 사용자 정의 헤더 X-Requested-With 필수 — 다른 사이트의 폼·단순 요청으로는 붙일 수 없다,
 * (2) Origin 헤더가 있으면 Host 와 같은 출처여야 한다. 쿠키는 SameSite=Lax 이므로 교차 사이트 POST 에는 실리지도 않는다.
 */
export function csrfOk(req: http.IncomingMessage, cfg: HttpConfig): boolean {
  if (!req.headers['x-requested-with']) return false;
  const origin = req.headers.origin;
  if (!origin) return true;
  try {
    const o = new URL(origin);
    const host = hostOf(String(req.headers.host ?? ''));
    if (hostOf(o.host) === host) return true;
    // 개발: Vite 프록시가 Host 를 API 포트로 바꾸므로 루프백 출처끼리는 허용한다(운영에서는 적용 안 함)
    if (!cfg.production && isLoopbackHost(o.hostname) && isLoopbackHost(host.replace(/:\d+$/, ''))) return true;
    return !!cfg.appOrigin && hostOf(o.host) === hostOf(new URL(cfg.appOrigin).host);
  } catch {
    return false;
  }
}

export function securityHeaders(cfg: HttpConfig): Record<string, string> {
  return {
    'x-content-type-options': 'nosniff',
    'x-frame-options': 'DENY',
    'referrer-policy': 'same-origin',
    'permissions-policy': 'camera=(), microphone=(), geolocation=()',
    ...(cfg.production
      ? {
          'content-security-policy': "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
          'strict-transport-security': 'max-age=31536000',
        }
      : {}),
  };
}
