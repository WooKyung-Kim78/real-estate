import { daysBetween, isValidDate } from '../format';
import type { CompareKind, CompareOptions, ComparisonRow, Listing } from '../schema';

/**
 * 비교 엔진. 호가(ASKING)와 신고 실거래(REPORTED_TRANSACTION)는 항상 별도로 계산하며 섞지 않는다.
 * 기본값(±5㎡, 90일, 3건)은 법정 기준이 아닌 변경 가능한 앱 기본값이다.
 */

export type ExclusionReason =
  | 'KIND_MISMATCH'
  | 'DEAL_TYPE_MISMATCH'
  | 'CANCELLED'
  | 'MISSING_FIELD'
  | 'INVALID_DATE'
  | 'NO_APP_USE_RIGHT'
  | 'SUBJECT_SELF'
  | 'FUTURE_DATE'
  | 'OUT_OF_PERIOD'
  | 'STALE_ASKING'
  | 'AREA_OUT_OF_RANGE'
  | 'DIFFERENT_COMPLEX'
  | 'CONFIRMED_DUPLICATE';

export type ReviewReason = 'COMPLEX_MATCH_UNCERTAIN' | 'POSSIBLE_DUPLICATE' | 'POSSIBLE_SUBJECT';

export const REASON_LABEL: Record<ExclusionReason | ReviewReason, string> = {
  KIND_MISMATCH: '호가·실거래 종류가 달라 제외',
  DEAL_TYPE_MISMATCH: '거래 유형이 달라 제외',
  CANCELLED: '취소(해제) 거래 제외',
  MISSING_FIELD: '필수 값 누락으로 제외',
  INVALID_DATE: '날짜를 읽을 수 없어 제외',
  NO_APP_USE_RIGHT: '앱 사용 권한 미확인으로 제외',
  SUBJECT_SELF: '홍보 대상 매물 자체라 제외',
  FUTURE_DATE: '조회일 이후 날짜라 제외',
  OUT_OF_PERIOD: '비교 기간 밖이라 제외',
  STALE_ASKING: '호가 확인일이 오래되어 제외',
  AREA_OUT_OF_RANGE: '전용면적 범위 밖이라 제외',
  DIFFERENT_COMPLEX: '다른 단지라 제외',
  CONFIRMED_DUPLICATE: '확인된 중복이라 제외',
  COMPLEX_MATCH_UNCERTAIN: '동일 단지 여부가 모호해 검토 필요',
  POSSIBLE_DUPLICATE: '중복 여부가 모호해 검토 필요',
  POSSIBLE_SUBJECT: '홍보 대상 매물일 수 있어 검토 필요',
};

export interface Verdict<R extends string> {
  row: ComparisonRow;
  reason: R;
  detail: string;
}

export interface Summary {
  n: number;
  minManwon: number;
  medianManwon: number;
  maxManwon: number;
  /** 월세 요약일 때만: 요약에 쓰인 공통 보증금 */
  depositManwon?: number;
}

export type GroupName = 'SAME_COMPLEX' | 'NEARBY';

export interface GroupResult {
  group: GroupName;
  /** 앱에서 유효 표본으로 인정된 행 */
  included: ComparisonRow[];
  /** 요약 대상 행 (월세는 보증금이 같은 행만) */
  comparable: ComparisonRow[];
  /** 유효 표본 minSample 이상일 때만 생성되는 가격 범위 */
  summary: Summary | null;
  insufficient: boolean;
  summaryOmittedReason?: string;
}

export interface CompareResult {
  kind: CompareKind;
  queryDate: string;
  options: CompareOptions;
  same: GroupResult;
  nearby: GroupResult | null;
  excluded: Verdict<ExclusionReason>[];
  review: Verdict<ReviewReason>[];
  notes: string[];
}

export const normalizeComplexName = (s: string): string =>
  s
    .replace(/\([^)]*\)/g, '')
    .replace(/\s+/g, '')
    .replace(/아파트$/, '')
    .toLowerCase();

const normPlace = (s: string | undefined) => (s ?? '').replace(/\s+/g, '');

export type ComplexMatch = 'SAME' | 'NEARBY' | 'DIFFERENT' | 'UNCERTAIN';

export function matchComplex(subject: Listing['location'], row: ComparisonRow['complex'], options: CompareOptions): ComplexMatch {
  const sName = normalizeComplexName(subject.complexName);
  const rName = normalizeComplexName(row.name);
  const sameDong =
    !!subject.sigungu && !!subject.legalDong && !!row.sigungu && !!row.legalDong &&
    normPlace(subject.sigungu) === normPlace(row.sigungu) && normPlace(subject.legalDong) === normPlace(row.legalDong);
  const locationKnown = !!subject.sigungu && !!subject.legalDong && !!row.sigungu && !!row.legalDong;

  const nearby = (): ComplexMatch => {
    if (!options.nearby.enabled || !sameDong) return 'DIFFERENT';
    if (options.nearby.scope === 'SAME_LEGAL_DONG') return 'NEARBY';
    return options.nearby.complexNames.map(normalizeComplexName).includes(rName) ? 'NEARBY' : 'DIFFERENT';
  };

  if (subject.complexId && row.complexId) return subject.complexId === row.complexId ? 'SAME' : nearby();
  if (!sName || !rName) return 'UNCERTAIN';
  if (sName === rName) {
    if (!locationKnown) return 'UNCERTAIN';
    if (!sameDong) return 'DIFFERENT';
    if (subject.jibun && row.jibun && normPlace(subject.jibun) !== normPlace(row.jibun)) return 'DIFFERENT';
    return 'SAME';
  }
  // 이름이 서로 포함 관계이면(예: 1단지 표기 차이) 자동 매칭하지 않고 검토로 돌린다
  if (Math.min(sName.length, rName.length) >= 3 && (sName.includes(rName) || rName.includes(sName))) return 'UNCERTAIN';
  return nearby();
}

export function subjectPriceFields(l: Listing) {
  return { price: l.salePriceManwon, deposit: l.dealType === 'JEONSE' ? l.jeonseDepositManwon : l.monthlyDepositManwon, rent: l.monthlyRentManwon };
}

const positive = (v: number | undefined): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0;

function rowHasPrice(r: ComparisonRow): boolean {
  if (r.dealType === 'SALE') return positive(r.priceManwon);
  if (r.dealType === 'JEONSE') return positive(r.depositManwon);
  return positive(r.depositManwon) && positive(r.monthlyRentManwon);
}

const median = (xs: number[]): number => {
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : Math.round((s[m - 1] + s[m]) / 2);
};

function dupKey(r: ComparisonRow, group: string): string {
  return [group, r.dealType, r.exclusiveAreaM2, r.floor ?? '', r.priceManwon ?? '', r.depositManwon ?? '', r.monthlyRentManwon ?? '', r.contractDate ?? r.verifiedAt ?? '', r.complex.name, r.complex.jibun].join('|');
}

function summarize(group: GroupName, included: ComparisonRow[], subject: Listing, options: CompareOptions): GroupResult {
  let comparable = included;
  let omitted: string | undefined;
  let depositManwon: number | undefined;
  if (subject.dealType === 'MONTHLY_RENT') {
    // 보증금이 다른 월세는 월 차임만으로 비교·순위화하지 않는다
    depositManwon = subject.monthlyDepositManwon;
    comparable = positive(depositManwon) ? included.filter((r) => r.depositManwon === depositManwon) : [];
    if (!positive(depositManwon)) omitted = '홍보 대상 매물의 보증금이 없어 월세를 비교할 수 없습니다';
    else if (included.length > 0 && comparable.length < included.length)
      omitted = `보증금이 같은 ${comparable.length}건만 월 차임 요약에 사용합니다 (보증금이 다른 ${included.length - comparable.length}건 제외)`;
  }
  const insufficient = comparable.length < options.minSample;
  let summary: Summary | null = null;
  if (!insufficient) {
    const values = comparable.map((r) => (subject.dealType === 'SALE' ? r.priceManwon! : subject.dealType === 'JEONSE' ? r.depositManwon! : r.monthlyRentManwon!));
    summary = {
      n: values.length,
      minManwon: Math.min(...values),
      medianManwon: median(values),
      maxManwon: Math.max(...values),
      ...(subject.dealType === 'MONTHLY_RENT' ? { depositManwon } : {}),
    };
  }
  return { group, included, comparable, summary, insufficient, summaryOmittedReason: omitted };
}

export function compareRows(kind: CompareKind, subject: Listing, rows: ComparisonRow[], queryDate: string, options: CompareOptions): CompareResult {
  const excluded: Verdict<ExclusionReason>[] = [];
  const review: Verdict<ReviewReason>[] = [];
  const notes: string[] = [];
  const ex = (row: ComparisonRow, reason: ExclusionReason, detail = '') => excluded.push({ row, reason, detail: detail || REASON_LABEL[reason] });
  const rv = (row: ComparisonRow, reason: ReviewReason, detail = '') => review.push({ row, reason, detail: detail || REASON_LABEL[reason] });

  const candidates: { row: ComparisonRow; group: GroupName }[] = [];
  for (const row of rows) {
    if (row.kind !== kind) {
      ex(row, 'KIND_MISMATCH', '호가와 신고 실거래는 서로 섞어 집계하지 않습니다');
      continue;
    }
    if (row.dealType !== subject.dealType) {
      ex(row, 'DEAL_TYPE_MISMATCH');
      continue;
    }
    if (row.cancelled === 'YES') {
      ex(row, 'CANCELLED');
      continue;
    }
    if (!positive(row.exclusiveAreaM2) || !rowHasPrice(row)) {
      ex(row, 'MISSING_FIELD', '전용면적 또는 금액이 없어 제외 (0원으로 대체하지 않음)');
      continue;
    }
    if (kind === 'ASKING') {
      if (!row.usage.appViewAllowed) {
        ex(row, 'NO_APP_USE_RIGHT');
        continue;
      }
      if (row.listingRef && row.listingRef === subject.listingId) {
        ex(row, 'SUBJECT_SELF');
        continue;
      }
      if (!isValidDate(row.verifiedAt)) {
        ex(row, 'INVALID_DATE', '호가 확인일이 없거나 형식이 잘못되었습니다');
        continue;
      }
      const age = daysBetween(row.verifiedAt!, queryDate);
      if (age < 0) {
        ex(row, 'FUTURE_DATE');
        continue;
      }
      if (age > options.askingMaxAgeDays) {
        ex(row, 'STALE_ASKING', `확인일 ${row.verifiedAt} (${age}일 경과, 기본 ${options.askingMaxAgeDays}일)`);
        continue;
      }
    } else {
      if (!isValidDate(row.contractDate)) {
        ex(row, 'INVALID_DATE', '계약일이 없거나 형식이 잘못되었습니다');
        continue;
      }
      const age = daysBetween(row.contractDate!, queryDate);
      if (age < 0) {
        ex(row, 'FUTURE_DATE');
        continue;
      }
      if (age > options.recentDays) {
        ex(row, 'OUT_OF_PERIOD', `계약일 ${row.contractDate} (${age}일 전, 기본 ${options.recentDays}일)`);
        continue;
      }
    }
    if (subject.exclusiveAreaM2 === undefined || Math.abs(row.exclusiveAreaM2 - subject.exclusiveAreaM2) > options.areaToleranceM2 + 1e-9) {
      ex(row, 'AREA_OUT_OF_RANGE', `전용 ${row.exclusiveAreaM2}㎡ (기준 ${subject.exclusiveAreaM2 ?? '미입력'}㎡ ±${options.areaToleranceM2}㎡ 밖)`);
      continue;
    }
    const m = matchComplex(subject.location, row.complex, options);
    if (m === 'DIFFERENT') {
      ex(row, 'DIFFERENT_COMPLEX', `${row.complex.name} (${row.complex.sigungu} ${row.complex.legalDong} ${row.complex.jibun})`.trim());
      continue;
    }
    if (m === 'UNCERTAIN') {
      rv(row, 'COMPLEX_MATCH_UNCERTAIN', `단지명 "${row.complex.name}" 의 소재지·단지 식별 정보가 부족하거나 표기가 달라 자동 매칭하지 않았습니다`);
      continue;
    }
    if (
      kind === 'ASKING' && m === 'SAME' && !row.listingRef &&
      row.floor !== undefined && row.floor === subject.floor.currentFloor &&
      row.dealType === subject.dealType &&
      Math.abs(row.exclusiveAreaM2 - (subject.exclusiveAreaM2 ?? -1)) < 0.005 &&
      sameAmounts(row, subject)
    ) {
      rv(row, 'POSSIBLE_SUBJECT', '동일 단지·면적·층·금액이라 홍보 대상 매물과 같은 물건일 수 있습니다');
      continue;
    }
    candidates.push({ row, group: m === 'SAME' ? 'SAME_COMPLEX' : 'NEARBY' });
  }

  // 중복 처리: 같은 레코드(동일 rowId, 다른 배치의 동일 원본 행)는 확정 중복 → 제외, 그 외 동일 조건은 모호 → 검토
  const seenIds = new Set<string>();
  const seenRaw = new Map<string, string | undefined>();
  const afterConfirmed: typeof candidates = [];
  for (const c of candidates) {
    const raw = c.row.rawHash ? `${c.row.rawHash}` : undefined;
    if (seenIds.has(c.row.rowId)) {
      ex(c.row, 'CONFIRMED_DUPLICATE', '같은 행 ID 가 중복 입력되었습니다');
      continue;
    }
    seenIds.add(c.row.rowId);
    if (raw && seenRaw.has(raw) && seenRaw.get(raw) !== c.row.importBatchId) {
      ex(c.row, 'CONFIRMED_DUPLICATE', '다른 가져오기 파일에 동일한 원본 행이 있습니다');
      continue;
    }
    if (raw && !seenRaw.has(raw)) seenRaw.set(raw, c.row.importBatchId);
    afterConfirmed.push(c);
  }
  const byKey = new Map<string, typeof candidates>();
  for (const c of afterConfirmed) {
    const k = dupKey(c.row, c.group);
    byKey.set(k, [...(byKey.get(k) ?? []), c]);
  }
  const counted: typeof candidates = [];
  for (const list of byKey.values()) {
    if (list.length === 1) counted.push(list[0]);
    else for (const c of list) rv(c.row, 'POSSIBLE_DUPLICATE', `동일 조건의 행이 ${list.length}건 있어 중복인지 별개 거래인지 확인이 필요합니다`);
  }

  if (kind === 'REPORTED_TRANSACTION' && counted.some((c) => c.row.cancelled === 'UNKNOWN'))
    notes.push('일부 자료에는 취소(해제) 여부 정보가 없어 취소 여부를 확인하지 못했습니다.');

  const sameRows = counted.filter((c) => c.group === 'SAME_COMPLEX').map((c) => c.row);
  const nearRows = counted.filter((c) => c.group === 'NEARBY').map((c) => c.row);
  return {
    kind,
    queryDate,
    options,
    same: summarize('SAME_COMPLEX', sameRows, subject, options),
    nearby: options.nearby.enabled ? summarize('NEARBY', nearRows, subject, options) : null,
    excluded,
    review,
    notes,
  };
}

function sameAmounts(row: ComparisonRow, s: Listing): boolean {
  if (s.dealType === 'SALE') return row.priceManwon === s.salePriceManwon;
  if (s.dealType === 'JEONSE') return row.depositManwon === s.jeonseDepositManwon;
  return row.depositManwon === s.monthlyDepositManwon && row.monthlyRentManwon === s.monthlyRentManwon;
}

/**
 * 홍보 대상 매물의 호가가 같은 호가 표본 안에서 몇 번째인지 (앱 화면 참고용, 영상·설명란에는 쓰지 않는다).
 * 실거래와는 절대 비교하지 않으며, 월세는 보증금이 같은 표본에서만 계산한다.
 */
export function rankSubjectAmongAsking(subject: Listing, result: CompareResult): { rank: number; of: number } | null {
  if (result.kind !== 'ASKING') return null;
  const group = result.same;
  if (group.insufficient) return null;
  const s = subjectPriceFields(subject);
  const mine = subject.dealType === 'SALE' ? s.price : subject.dealType === 'JEONSE' ? s.deposit : s.rent;
  if (!positive(mine)) return null;
  const values = group.comparable.map((r) => (subject.dealType === 'SALE' ? r.priceManwon! : subject.dealType === 'JEONSE' ? r.depositManwon! : r.monthlyRentManwon!));
  return { rank: values.filter((v) => v < mine).length + 1, of: values.length + 1 };
}
