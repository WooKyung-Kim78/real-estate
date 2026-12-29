import sharp from 'sharp';
import { CaptionError } from '../../src/lib/ai/types';

export const AI_MAX_EDGE = 1280;

/**
 * 외부 전송용 사본을 메모리에서만 만든다 (원본 파일은 읽기만 하고 변경하지 않는다).
 * - EXIF 방향을 적용한 뒤 EXIF·XMP·ICC 등 모든 메타데이터(GPS 위치정보 포함)를 제거하고 JPEG 로 다시 인코딩한다.
 * - 긴 변 1280px 이하로 줄인다.
 */
export async function sanitizeForUpload(bytes: Uint8Array): Promise<{ bytes: Uint8Array; mimeType: 'image/jpeg'; width: number; height: number }> {
  try {
    const { data, info } = await sharp(bytes, { failOn: 'error', limitInputPixels: 120_000_000 })
      .rotate()
      .resize({ width: AI_MAX_EDGE, height: AI_MAX_EDGE, fit: 'inside', withoutEnlargement: true })
      .flatten({ background: '#ffffff' })
      .jpeg({ quality: 85 })
      .toBuffer({ resolveWithObject: true });
    return { bytes: data, mimeType: 'image/jpeg', width: info.width, height: info.height };
  } catch {
    throw new CaptionError('IMAGE_ERROR');
  }
}
