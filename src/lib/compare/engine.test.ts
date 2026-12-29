import { describe, expect, it } from 'vitest';
import { buildComparisonCards } from './cards';
import { compareRows, rankSubjectAmongAsking } from './engine';
import { CompareOptionsSchema, type ComparisonRow } from '../schema';
import { askingRow, reportedRow, sampleProject, SAMPLE_QUERY_DATE } from '../samples';

const subject = sampleProject().listing;
const options = CompareOptionsSchema.parse({});
const reported = (rows: ComparisonRow[], opts = options, s = subject) => compareRows('REPORTED_TRANSACTION', s, rows, SAMPLE_QUERY_DATE, opts);
const asking = (rows: ComparisonRow[], opts = options, s = subject) => compareRows('ASKING', s, rows, SAMPLE_QUERY_DATE, opts);
const reasons = (r: ReturnType<typeof reported>) => Object.fromEntries(r.excluded.map((e) => [e.row.rowId, e.reason]));

describe('2) 호가·실거래·거래 유형 혼합 차단', () => {
  it('실거래 계산에 호가 행이 들어오면 제외하고, 다른 거래 유형도 제외한다', () => {
    const r = reported([reportedRow(0), askingRow(1), reportedRow(2, { dealType: 'JEONSE', priceManwon: undefined, depositManwon: 60000 })]);
    expect(reasons(r)).toMatchObject({ 'ask-1': 'KIND_MISMATCH', 'rt-2': 'DEAL_TYPE_MISMATCH' });
    expect(r.same.included.map((x) => x.rowId)).toEqual(['rt-0']);
  });

  it('호가 계산에 실거래 행이 들어오면 제외한다', () => {
    const r = asking([askingRow(1), reportedRow(0)]);
    expect(reasons(r)['rt-0']).toBe('KIND_MISMATCH');
  });

  it('호가와 실거래는 별도 결과로 계산되며 서로의 표본을 섞지 않는다', () => {
    const p = sampleProject();
    const q = { ...p, comparison: { ...p.comparison, askingRows: [askingRow(1), askingRow(2), askingRow(3)], cardSelection: { reported: true, asking: true, nearby: false } } };
    const { cards } = buildComparisonCards(q);
    expect(cards.map((c) => c.id)).toEqual(['REPORTED', 'ASKING']);
    expect(cards[0].title).not.toBe(cards[1].title);
    expect(cards[0].groups[0].countText).toBe('유효 5건');
    expect(cards[1].groups[0].countText).toBe('유효 3건');
  });

  it('호가 순위는 호가 표본 안에서만 계산하고 실거래 결과에는 계산하지 않는다', () => {
    const a = asking([askingRow(1), askingRow(2), askingRow(3)]);
    expect(rankSubjectAmongAsking(subject, a)).toEqual({ rank: 1, of: 4 });
    expect(rankSubjectAmongAsking(subject, reported([reportedRow(0), reportedRow(1), reportedRow(2)]))).toBeNull();
  });
});

describe('3) 중복·취소 제외, 단지 매칭 불확실, 표본 3건 미만', () => {
  it('취소 거래와 확인된 중복은 제외한다', () => {
    const r = reported([
      reportedRow(0),
      reportedRow(1, { cancelled: 'YES' }),
      reportedRow(2),
      reportedRow(2), // 같은 행 ID 재입력
      reportedRow(3, { rowId: 'rt-reimport', rawHash: 'raw0', importBatchId: 'other-batch', contractDate: '2026-11-05', floor: 5, priceManwon: 118000 }),
    ]);
    expect(reasons(r)).toMatchObject({ 'rt-1': 'CANCELLED', 'rt-reimport': 'CONFIRMED_DUPLICATE' });
    expect(r.excluded.filter((e) => e.reason === 'CONFIRMED_DUPLICATE')).toHaveLength(2);
    expect(r.same.included.map((x) => x.rowId)).toEqual(['rt-0', 'rt-2']);
  });

  it('동일 조건이지만 중복 여부가 모호한 행은 집계하지 않고 검토로 보낸다', () => {
    const a = reportedRow(0);
    const r = reported([a, { ...a, rowId: 'rt-0b', rawHash: 'different' }, reportedRow(1), reportedRow(2), reportedRow(3)]);
    expect(r.review.map((x) => [x.row.rowId, x.reason])).toEqual([['rt-0', 'POSSIBLE_DUPLICATE'], ['rt-0b', 'POSSIBLE_DUPLICATE']]);
    expect(r.same.included).toHaveLength(3);
  });

  it('단지명만 같고 소재지가 다르면 다른 단지로 제외한다', () => {
    const r = reported([reportedRow(0, { complex: { name: '가상한빛아파트', sido: '서울특별시', sigungu: '마포구', legalDong: '성산동', jibun: '55-1' } })]);
    expect(reasons(r)['rt-0']).toBe('DIFFERENT_COMPLEX');
  });

  it('단지명이 같아도 소재지 정보가 없으면 자동 매칭하지 않고 검토로 보낸다', () => {
    const r = reported([reportedRow(0, { complex: { name: '가상한빛아파트', sido: '', sigungu: '', legalDong: '', jibun: '' } })]);
    expect(r.review[0]).toMatchObject({ reason: 'COMPLEX_MATCH_UNCERTAIN' });
    expect(r.same.included).toHaveLength(0);
  });

  it('표기가 비슷한 단지명(포함 관계)은 검토로 보낸다', () => {
    const r = reported([reportedRow(0, { complex: { name: '가상한빛아파트 1단지', sido: '서울특별시', sigungu: '마포구', legalDong: '상암동', jibun: '123-4' } })]);
    expect(r.review[0].reason).toBe('COMPLEX_MATCH_UNCERTAIN');
  });

  it('90일 밖·조회일 이후·면적 ±5㎡ 밖 거래는 제외한다 (경계값 포함)', () => {
    const r = reported([
      reportedRow(0, { contractDate: '2026-09-30' }), // 90일 정확히 → 포함
      reportedRow(1, { contractDate: '2026-09-29' }), // 91일 → 제외
      reportedRow(2, { contractDate: '2027-01-02' }),
      reportedRow(3, { exclusiveAreaM2: 89.97 }), // +5.00 → 포함
      reportedRow(4, { exclusiveAreaM2: 90.0 }), // +5.03 → 제외
    ]);
    expect(r.same.included.map((x) => x.rowId).sort()).toEqual(['rt-0', 'rt-3']);
    expect(reasons(r)).toMatchObject({ 'rt-1': 'OUT_OF_PERIOD', 'rt-2': 'FUTURE_DATE', 'rt-4': 'AREA_OUT_OF_RANGE' });
  });

  it('누락 값은 0원으로 바꾸지 않고 제외한다', () => {
    const r = reported([reportedRow(0, { priceManwon: undefined }), reportedRow(1, { exclusiveAreaM2: undefined })]);
    expect(Object.values(reasons(r))).toEqual(['MISSING_FIELD', 'MISSING_FIELD']);
  });

  it('유효 표본 3건 미만이면 가격 범위를 만들지 않고 카드를 생략한다', () => {
    const r = reported([reportedRow(0), reportedRow(1)]);
    expect(r.same.insufficient).toBe(true);
    expect(r.same.summary).toBeNull();
    const p = sampleProject({ reportedCount: 2 });
    const { cards, omitted } = buildComparisonCards(p);
    expect(cards).toHaveLength(0);
    expect(omitted[0]).toMatchObject({ id: 'REPORTED', reason: 'INSUFFICIENT' });
  });

  it('3건이면 최소·중앙·최대 범위를 만든다', () => {
    const r = reported([reportedRow(0), reportedRow(1), reportedRow(2)]);
    expect(r.same.summary).toEqual({ n: 3, minManwon: 118000, medianManwon: 119500, maxManwon: 121000 });
  });

  it('홍보 대상 매물 자체는 호가 표본에서 제외하고, 동일해 보이는 행은 검토로 보낸다', () => {
    const self = askingRow(0, { listingRef: subject.listingId });
    const maybe = askingRow(1, { floor: 12, priceManwon: 125000 });
    const r = asking([self, maybe, askingRow(2), askingRow(3), askingRow(4)]);
    expect(reasons(r)['ask-0']).toBe('SUBJECT_SELF');
    expect(r.review[0]).toMatchObject({ reason: 'POSSIBLE_SUBJECT' });
    expect(r.same.included.map((x) => x.rowId)).toEqual(['ask-2', 'ask-3', 'ask-4']);
  });

  it('앱 사용 권한이 없는 호가와 오래된 호가는 제외한다', () => {
    const r = asking([askingRow(1, { usage: { appViewAllowed: false, videoReuseAllowed: false, basis: '' } }), askingRow(2, { verifiedAt: '2026-12-10' })]);
    expect(reasons(r)).toMatchObject({ 'ask-1': 'NO_APP_USE_RIGHT', 'ask-2': 'STALE_ASKING' });
  });

  it('인근 단지는 범위를 명시적으로 넓혔을 때만 별도 그룹으로 집계한다', () => {
    const other = { name: '가상다온아파트', sido: '서울특별시', sigungu: '마포구', legalDong: '상암동', jibun: '200-1' };
    const rows = [reportedRow(0), reportedRow(1), reportedRow(2), reportedRow(3, { complex: other }), reportedRow(4, { complex: other }), reportedRow(5, { complex: other })];
    const off = reported(rows);
    expect(off.nearby).toBeNull();
    expect(off.same.included).toHaveLength(3);
    expect(off.excluded.filter((e) => e.reason === 'DIFFERENT_COMPLEX')).toHaveLength(3);
    const on = reported(rows, CompareOptionsSchema.parse({ nearby: { enabled: true, scope: 'SAME_LEGAL_DONG' } }));
    expect(on.same.included).toHaveLength(3);
    expect(on.nearby!.included).toHaveLength(3);
    expect(on.same.summary!.maxManwon).toBe(121000);
    expect(on.nearby!.summary!.n).toBe(3);
  });
});

describe('4) 월세: 보증금이 다른 자료의 순위화·요약 방지', () => {
  const monthly = { ...subject, dealType: 'MONTHLY_RENT' as const, salePriceManwon: undefined, monthlyDepositManwon: 5000, monthlyRentManwon: 120 };
  const rent = (i: number, dep: number, rentV: number): ComparisonRow => reportedRow(i, { dealType: 'MONTHLY_RENT', priceManwon: undefined, depositManwon: dep, monthlyRentManwon: rentV });
  const arent = (i: number, dep: number, rentV: number): ComparisonRow => askingRow(i, { dealType: 'MONTHLY_RENT', priceManwon: undefined, depositManwon: dep, monthlyRentManwon: rentV });

  it('보증금이 다른 월세만 있으면 월 차임 요약을 생략한다', () => {
    const r = reported([rent(0, 3000, 150), rent(1, 3000, 160), rent(2, 1000, 200), rent(3, 2000, 180)], options, monthly);
    expect(r.same.included).toHaveLength(4);
    expect(r.same.comparable).toHaveLength(0);
    expect(r.same.summary).toBeNull();
    expect(r.same.insufficient).toBe(true);
    expect(r.same.summaryOmittedReason).toContain('보증금');
  });

  it('보증금이 같은 건만 월 차임 요약에 사용하고, 다른 보증금은 섞지 않는다', () => {
    const r = reported([rent(0, 5000, 110), rent(1, 5000, 120), rent(2, 5000, 130), rent(3, 3000, 300)], options, monthly);
    expect(r.same.summary).toEqual({ n: 3, minManwon: 110, medianManwon: 120, maxManwon: 130, depositManwon: 5000 });
    expect(r.same.summaryOmittedReason).toContain('보증금이 다른 1건');
  });

  it('월 차임만으로 호가 순위를 만들지 않는다 (보증금이 다르면 순위 없음)', () => {
    const diff = asking([arent(1, 3000, 100), arent(2, 3000, 110), arent(3, 3000, 120)], options, monthly);
    expect(rankSubjectAmongAsking(monthly, diff)).toBeNull();
    const same = asking([arent(1, 5000, 100), arent(2, 5000, 130), arent(3, 5000, 140)], options, monthly);
    expect(rankSubjectAmongAsking(monthly, same)).toEqual({ rank: 2, of: 4 });
  });

  it('월세 카드는 보증금·월 차임을 한 거래의 쌍으로만 표시한다', () => {
    const p = sampleProject();
    const q = {
      ...p,
      listing: { ...p.listing, dealType: 'MONTHLY_RENT' as const, salePriceManwon: undefined, monthlyDepositManwon: 5000, monthlyRentManwon: 120 },
      comparison: { ...p.comparison, reportedRows: [rent(0, 5000, 110), rent(1, 5000, 120), rent(2, 5000, 130), rent(3, 3000, 300)] },
    };
    const { cards } = buildComparisonCards(q);
    expect(cards[0].subjectValue).toBe('보증금 5,000만원 / 월 120만원');
    expect(cards[0].groups[0].lead).toBe('보증금 5,000만원이 같은 거래만');
    expect(cards[0].groups[0].rangeText).toBe('월 110만원 ~ 130만원');
  });
});
