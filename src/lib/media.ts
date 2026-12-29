/**
 * 사진 경로 규칙.
 *  - 'sample-media/…' : 저장소에 포함된 가상 샘플 (public/ 의 정적 파일)
 *  - 'user-media/<파일명>' : 사용자가 올린 사진. 서버가 소유자 확인 후 /api/media/<파일명> 으로만 제공한다.
 */
export const USER_MEDIA_PREFIX = 'user-media/';
export const USER_MEDIA_FILE_RE = /^[a-f0-9]{16,64}\.(?:jpg|jpeg|png)$/i;

export const isUserMedia = (src: string): boolean => src.startsWith(USER_MEDIA_PREFIX);
export const userMediaFile = (src: string): string => src.slice(USER_MEDIA_PREFIX.length);

/** 브라우저 <img> 용 주소 */
export function photoUrl(src: string, mediaBase = '/api/media'): string {
  return isUserMedia(src) ? `${mediaBase}/${userMediaFile(src)}` : `/${src}`;
}
