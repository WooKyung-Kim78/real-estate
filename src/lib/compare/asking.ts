import { parseCsv, parseDecimal, parseIntegerAmount, decodeCsvBytes } from '../csv';
import { sha256 } from '../hash';
import { isValidDate } from '../format';
import type { ComparisonRow, DealType } from '../schema';
import type { ImportResult } from './molit';

/**
 * 현재 매물 호가(ASKING) CSV 가져오기. 앱에서 사용할 권한이 확인된 자체·제휴 데이터만 대상이다.
 * 네이버 부동산 등 외부 사이트를 조회·파싱하지 않는다.
 */

export const ASKING_CSV_HEADERS = [
  '행ID', '거래유형', '단지명', '시도', '시군구', '법정동', '지번', '전용면적', '층', '매매가(만원)',
  '보증금(만원)', '월차임(만원)', '출처', '출처구분', '확인일', '앱조회허용', '영상재사용허용', '권한근거', '매물참조ID',
] as const;

const DEAL: Record<string, DealType> = { 매매: 'SALE', 전세: 'JEONSE', 월세: 'MONTHLY_RENT' };

function yn(v: string): boolean | null {
  const s = v.trim().toLowerCase();
  if (['y', 'yes', 'true', '예', '허용', '1'].includes(s)) return true;
  if (['n', 'no', 'false', '아니오', '불가', '0', ''].includes(s)) return false;
  return null;
}

export function parseAskingCsv(input: { fileName: string; bytes: Uint8Array }): ImportResult {
  const { text, encoding } = decodeCsvBytes(input.bytes);
  const batchId = sha256(text).slice(0, 8);
  const res: ImportResult = { rows: [], errors: [], fileErrors: [], batchId, encoding };
  const lines = parseCsv(text);
  if (!lines.length) {
    res.fileErrors.push('빈 파일입니다');
    return res;
  }
  const header = lines[0].cells.map((c) => c.trim());
  const idx = (n: string) => header.indexOf(n);
  const must = ['거래유형', '단지명', '시군구', '법정동', '전용면적', '출처', '확인일', '앱조회허용', '영상재사용허용'];
  const missing = must.filter((m) => idx(m) < 0);
  if (missing.length) {
    res.fileErrors.push(`필수 열이 없습니다: ${missing.join(', ')}`);
    return res;
  }
  const g = (c: string[], n: string) => (idx(n) >= 0 ? (c[idx(n)] ?? '').trim() : '');
  for (const line of lines.slice(1)) {
    const c = line.cells;
    const fail = (reason: string) => res.errors.push({ lineNumber: line.lineNumber, reason, raw: line.raw.slice(0, 160) });
    const dealType = DEAL[g(c, '거래유형')];
    if (!dealType) {
      fail(`거래유형을 알 수 없습니다: "${g(c, '거래유형')}" (매매/전세/월세)`);
      continue;
    }
    const area = parseDecimal(g(c, '전용면적'));
    if (area === null || area <= 0) {
      fail(`전용면적을 읽을 수 없습니다: "${g(c, '전용면적')}"`);
      continue;
    }
    const verifiedAt = g(c, '확인일');
    if (!isValidDate(verifiedAt)) {
      fail(`확인일 형식 오류(YYYY-MM-DD): "${verifiedAt}"`);
      continue;
    }
    const app = yn(g(c, '앱조회허용'));
    const vid = yn(g(c, '영상재사용허용'));
    if (app === null || vid === null) {
      fail('앱조회허용/영상재사용허용 값은 Y 또는 N 이어야 합니다');
      continue;
    }
    const floorRaw = g(c, '층');
    const floor = floorRaw === '' ? undefined : parseIntegerAmount(floorRaw);
    if (floor === null) {
      fail(`층을 읽을 수 없습니다: "${floorRaw}"`);
      continue;
    }
    const num = (n: string) => (g(c, n) === '' ? undefined : parseIntegerAmount(g(c, n)));
    const price = num('매매가(만원)');
    const dep = num('보증금(만원)');
    const rent = num('월차임(만원)');
    if (price === null || dep === null || rent === null) {
      fail('금액 열은 쉼표 외 문자 없이 만원 단위 정수여야 합니다');
      continue;
    }
    if (dealType === 'SALE' && (price === undefined || price <= 0)) {
      fail('매매 거래의 매매가가 비었거나 0 이하입니다');
      continue;
    }
    if (dealType === 'JEONSE' && (dep === undefined || dep <= 0)) {
      fail('전세 거래의 보증금이 비었거나 0 이하입니다');
      continue;
    }
    if (dealType === 'MONTHLY_RENT' && (dep === undefined || dep <= 0 || rent === undefined || rent <= 0)) {
      fail('월세 거래는 보증금과 월차임이 모두 0보다 커야 합니다');
      continue;
    }
    const id = g(c, '행ID') || `asking-${batchId}-${line.lineNumber}`;
    res.rows.push({
      rowId: id,
      kind: 'ASKING',
      dealType,
      complex: {
        name: g(c, '단지명'),
        sido: g(c, '시도'),
        sigungu: g(c, '시군구'),
        legalDong: g(c, '법정동'),
        jibun: g(c, '지번'),
      },
      exclusiveAreaM2: area,
      floor,
      priceManwon: dealType === 'SALE' ? price : undefined,
      depositManwon: dealType === 'SALE' ? undefined : dep,
      monthlyRentManwon: dealType === 'MONTHLY_RENT' ? rent : undefined,
      source: {
        name: g(c, '출처') || '미상',
        kind: g(c, '출처구분') === '제휴' ? 'PARTNER_CSV' : g(c, '출처구분') === '수동' ? 'MANUAL' : 'OWN_DATA',
        fileName: input.fileName,
      },
      verifiedAt,
      cancelled: 'UNKNOWN',
      usage: { appViewAllowed: app, videoReuseAllowed: vid, basis: g(c, '권한근거') },
      listingRef: g(c, '매물참조ID') || undefined,
      rawHash: sha256(line.raw.trim()).slice(0, 16),
      importBatchId: batchId,
      sourceRowNumber: line.lineNumber,
    } satisfies ComparisonRow);
  }
  return res;
}
