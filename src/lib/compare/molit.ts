import { parseCsv, parseDecimal, parseIntegerAmount, decodeCsvBytes, type ImportError } from '../csv';
import { sha256 } from '../hash';
import { isValidDate } from '../format';
import type { ComparisonRow, DealType } from '../schema';

/**
 * 신고 실거래 데이터 공급부.
 * 이번 단계는 국토교통부 실거래가 공개시스템 CSV 만 구현한다. 공공데이터포털 API 는
 * 같은 ImportResult 를 돌려주는 어댑터로 교체할 수 있으며, API 키 없이도 CSV 로 동작한다.
 *
 * 주의: CSV 열 이름은 공식 문서에서 확인하지 못했다. 알려진 열 이름(접두어)으로 방어적으로 읽고,
 * 필수 열이 없으면 파일 전체를 오류로 보고한다.
 */

export interface ImportResult {
  rows: ComparisonRow[];
  errors: ImportError[];
  /** 파일 단위 문제 (열 누락·단위 불일치 등). 있으면 rows 는 비어 있다. */
  fileErrors: string[];
  batchId: string;
  encoding?: string;
  detected?: 'SALE' | 'RENTAL';
}

export interface CsvProviderInput {
  fileName: string;
  bytes: Uint8Array;
  verifiedAt: string;
}

export const molitCsvProvider = {
  id: 'MOLIT_CSV',
  label: '국토교통부 실거래가 공개시스템 CSV',
  parse: (input: CsvProviderInput): ImportResult => parseMolitCsv(input),
};

/** 추후 공공데이터포털 API 어댑터 자리. 키가 없어도 앱의 나머지 기능은 CSV 로 동작한다. */
export const molitApiProvider = {
  id: 'MOLIT_API',
  label: '공공데이터포털 API (미구현)',
  async fetchRows(_apiKey: string | undefined): Promise<ImportResult> {
    throw new Error('공공데이터포털 API 연동은 이번 버전에서 구현되지 않았습니다. 국토교통부 CSV 를 사용하세요.');
  },
};

const norm = (s: string) => s.replace(/\s+/g, '').replace(/[㎡m²]/gi, '㎡');

function findCol(header: string[], prefix: string): number {
  const p = norm(prefix);
  return header.findIndex((h) => norm(h).startsWith(p));
}

export function splitRegion(full: string): { sido: string; sigungu: string; legalDong: string } {
  const t = full.trim().split(/\s+/).filter(Boolean);
  if (t.length < 3) return { sido: t[0] ?? '', sigungu: t.slice(1, -1).join(' '), legalDong: t.length > 1 ? t[t.length - 1] : '' };
  return { sido: t[0], sigungu: t.slice(1, -1).join(' '), legalDong: t[t.length - 1] };
}

const RANGE = {
  sale: [1_000, 5_000_000],
  deposit: [100, 5_000_000],
  rent: [1, 10_000],
} as const;

export function parseMolitCsv(input: CsvProviderInput): ImportResult {
  const { text, encoding } = decodeCsvBytes(input.bytes);
  const batchId = sha256(text).slice(0, 8);
  const base: ImportResult = { rows: [], errors: [], fileErrors: [], batchId, encoding };
  const lines = parseCsv(text);
  const headerIdx = lines.findIndex((l) => {
    const n = l.cells.map(norm);
    return n.some((c) => c.startsWith('단지명')) && n.some((c) => c.startsWith('거래금액') || c.startsWith('보증금'));
  });
  if (headerIdx < 0) {
    base.fileErrors.push('헤더 행을 찾지 못했습니다. ‘단지명’과 ‘거래금액’(매매) 또는 ‘보증금’(전월세) 열이 필요합니다.');
    return base;
  }
  const header = lines[headerIdx].cells.map((c) => c.trim());
  const isSale = findCol(header, '거래금액') >= 0;
  base.detected = isSale ? 'SALE' : 'RENTAL';

  const col = {
    region: findCol(header, '시군구'),
    bunji: findCol(header, '번지'),
    bon: findCol(header, '본번'),
    bu: findCol(header, '부번'),
    name: findCol(header, '단지명'),
    kindCol: findCol(header, '전월세구분'),
    area: findCol(header, '전용면적'),
    ym: findCol(header, '계약년월'),
    day: findCol(header, '계약일'),
    price: findCol(header, '거래금액'),
    deposit: findCol(header, '보증금'),
    rent: findCol(header, '월세금'),
    floor: findCol(header, '층'),
    cancel: findCol(header, '해제사유발생일'),
  };
  const required: [string, number][] = [
    ['시군구', col.region],
    ['단지명', col.name],
    ['전용면적', col.area],
    ['계약년월', col.ym],
    ['계약일', col.day],
    ['층', col.floor],
    ...(isSale
      ? ([['거래금액', col.price]] as [string, number][])
      : ([['보증금', col.deposit], ['월세금', col.rent], ['전월세구분', col.kindCol]] as [string, number][])),
  ];
  const missing = required.filter(([, i]) => i < 0).map(([n]) => n);
  if (missing.length) {
    base.fileErrors.push(`필수 열이 없습니다: ${missing.join(', ')}`);
    return base;
  }
  // 금액 열 단위 표기가 있다면 만원이어야 한다
  for (const i of [col.price, col.deposit, col.rent]) {
    if (i >= 0 && /\((?!만원)[^)]*원[^)]*\)/.test(header[i])) {
      base.fileErrors.push(`금액 열 단위가 만원이 아닙니다: ${header[i]}`);
      return base;
    }
  }

  const get = (cells: string[], i: number) => (i >= 0 ? (cells[i] ?? '').trim() : '');

  for (const line of lines.slice(headerIdx + 1)) {
    const c = line.cells;
    const fail = (reason: string) => base.errors.push({ lineNumber: line.lineNumber, reason, raw: line.raw.slice(0, 160) });
    if (c.length < header.length - 2) {
      fail(`열 개수가 맞지 않습니다 (헤더 ${header.length}개, 행 ${c.length}개)`);
      continue;
    }
    const region = splitRegion(get(c, col.region));
    const name = get(c, col.name);
    if (!name) {
      fail('단지명이 비어 있습니다');
      continue;
    }
    if (!region.legalDong) {
      fail('시군구(법정동) 정보를 읽을 수 없습니다');
      continue;
    }
    const area = parseDecimal(get(c, col.area));
    if (area === null || area <= 0) {
      fail(`전용면적을 읽을 수 없습니다: "${get(c, col.area)}"`);
      continue;
    }
    const ym = get(c, col.ym);
    const dayN = parseIntegerAmount(get(c, col.day));
    if (!/^\d{6}$/.test(ym) || dayN === null) {
      fail(`계약년월/계약일을 읽을 수 없습니다: "${ym}" "${get(c, col.day)}"`);
      continue;
    }
    const contractDate = `${ym.slice(0, 4)}-${ym.slice(4)}-${String(dayN).padStart(2, '0')}`;
    if (!isValidDate(contractDate)) {
      fail(`존재하지 않는 계약일입니다: ${contractDate}`);
      continue;
    }
    const floor = parseIntegerAmount(get(c, col.floor));
    if (floor === null) {
      fail(`층을 읽을 수 없습니다: "${get(c, col.floor)}"`);
      continue;
    }

    let dealType: DealType;
    let priceManwon: number | undefined;
    let depositManwon: number | undefined;
    let monthlyRentManwon: number | undefined;
    if (isSale) {
      dealType = 'SALE';
      const p = parseIntegerAmount(get(c, col.price));
      if (p === null) {
        fail(`거래금액을 읽을 수 없습니다: "${get(c, col.price)}"`);
        continue;
      }
      if (p < RANGE.sale[0] || p > RANGE.sale[1]) {
        fail(`거래금액이 만원 단위 범위를 벗어났습니다: ${p}`);
        continue;
      }
      priceManwon = p;
    } else {
      const kind = get(c, col.kindCol);
      const dep = parseIntegerAmount(get(c, col.deposit));
      if (dep === null || dep < RANGE.deposit[0] || dep > RANGE.deposit[1]) {
        fail(`보증금을 읽을 수 없거나 만원 단위 범위를 벗어났습니다: "${get(c, col.deposit)}"`);
        continue;
      }
      depositManwon = dep;
      if (kind === '전세') {
        dealType = 'JEONSE';
        const r = parseIntegerAmount(get(c, col.rent));
        if (r !== null && r !== 0) {
          fail(`전세인데 월세금이 있습니다: ${r} — 거래 구분을 확인하세요`);
          continue;
        }
        // 전세의 월세금 0 은 '월세 없음'이라는 값이므로 필드를 비워 둔다
      } else if (kind === '월세') {
        dealType = 'MONTHLY_RENT';
        const r = parseIntegerAmount(get(c, col.rent));
        if (r === null || r < RANGE.rent[0] || r > RANGE.rent[1]) {
          fail(`월세 거래의 월세금이 비었거나 범위를 벗어났습니다: "${get(c, col.rent)}"`);
          continue;
        }
        monthlyRentManwon = r;
      } else {
        fail(`전월세구분을 알 수 없습니다: "${kind}"`);
        continue;
      }
    }

    const jibun = get(c, col.bunji) || [get(c, col.bon), get(c, col.bu)].filter((s) => s && s !== '0').join('-');
    const cancelRaw = col.cancel >= 0 ? get(c, col.cancel) : null;
    const cancelled: ComparisonRow['cancelled'] = cancelRaw === null ? 'UNKNOWN' : cancelRaw ? 'YES' : 'NO';

    base.rows.push({
      rowId: `molit-${batchId}-${line.lineNumber}`,
      kind: 'REPORTED_TRANSACTION',
      dealType,
      complex: { name, ...region, jibun },
      exclusiveAreaM2: area,
      floor,
      priceManwon,
      depositManwon,
      monthlyRentManwon,
      source: { name: molitCsvProvider.label, kind: 'MOLIT_CSV', fileName: input.fileName },
      verifiedAt: input.verifiedAt,
      contractDate,
      cancelled,
      usage: { appViewAllowed: true, videoReuseAllowed: true, basis: '공공 공개자료(국토교통부 실거래가 공개시스템)' },
      rawHash: sha256(line.raw.trim()).slice(0, 16),
      importBatchId: batchId,
      sourceRowNumber: line.lineNumber,
    });
  }
  return base;
}

/** 이미 가져온 파일(같은 배치)이면 건너뛴다 */
export function mergeImportedRows(existing: ComparisonRow[], incoming: ImportResult): { rows: ComparisonRow[]; skipped: boolean } {
  if (incoming.rows.length && existing.some((r) => r.importBatchId === incoming.batchId)) return { rows: existing, skipped: true };
  return { rows: [...existing, ...incoming.rows], skipped: false };
}
