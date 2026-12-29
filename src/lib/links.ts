/**
 * ‘네이버 부동산 원문 열기’ 링크 검증.
 * 앱은 사용자가 입력한 허용 도메인의 HTTPS URL 을 새 탭에서 여는 것만 한다.
 * 서버는 이 URL 을 조회·파싱하지 않으며, 화면 캡처·사진·설명문 복제도 하지 않는다.
 */
export const ALLOWED_LINK_HOSTS = ['land.naver.com', 'new.land.naver.com', 'm.land.naver.com', 'fin.land.naver.com', 'naver.me'] as const;

export function parseAllowedExternalUrl(input: string): { ok: true; url: string } | { ok: false; reason: string } {
  const raw = input.trim();
  if (!raw) return { ok: false, reason: '링크가 비어 있습니다' };
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return { ok: false, reason: 'URL 형식이 올바르지 않습니다' };
  }
  if (u.protocol !== 'https:') return { ok: false, reason: 'HTTPS 링크만 열 수 있습니다' };
  if (u.username || u.password) return { ok: false, reason: '인증 정보가 포함된 링크는 열 수 없습니다' };
  if (u.port) return { ok: false, reason: '포트가 지정된 링크는 열 수 없습니다' };
  const host = u.hostname.toLowerCase();
  if (!(ALLOWED_LINK_HOSTS as readonly string[]).includes(host)) return { ok: false, reason: `허용되지 않은 도메인입니다: ${host}` };
  return { ok: true, url: u.toString() };
}
