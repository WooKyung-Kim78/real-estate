import { DEAL_LABEL, formatArea, formatDateKo, formatManwon } from '../format';
import { profileOf } from '../property';
import type { CompareKind, Listing, Project } from '../schema';
import { compareRows, subjectPriceFields, type CompareResult, type GroupResult } from './engine';

/** 영상 카드·설명란에 쓰는 비교 데이터. 우위 표현(최저가·저렴 등)은 생성하지 않는다. */

export interface CardGroup {
  label: string;
  /** 범위 위에 붙는 한 줄 조건 (예: 월세는 같은 보증금 거래만) */
  lead?: string;
  rangeText: string;
  countText: string;
  note?: string;
}

export interface ComparisonCard {
  id: 'REPORTED' | 'ASKING';
  kind: CompareKind;
  title: string;
  subjectLabel: string;
  subjectValue: string;
  groups: CardGroup[];
  scopeText: string;
  periodText: string;
  queryDateText: string;
  sourceText: string;
  notes: string[];
  disclaimer: string;
}

export interface OmittedCard {
  id: 'REPORTED' | 'ASKING';
  reason: 'INSUFFICIENT' | 'NO_QUERY_DATE' | 'NOT_SELECTED' | 'NO_VIDEO_RIGHT' | 'NO_SUBJECT_PRICE' | 'UNSUPPORTED_TYPE';
  message: string;
}

export const COMPARISON_DISCLAIMER = '참고 자료이며 가격의 적정성이나 시세를 보증하지 않습니다.';

export function subjectPriceText(l: Listing): string {
  const p = subjectPriceFields(l);
  if (l.dealType === 'SALE') return formatManwon(p.price);
  if (l.dealType === 'JEONSE') return `전세 ${formatManwon(p.deposit)}`;
  return `보증금 ${formatManwon(p.deposit)} / 월 ${formatManwon(p.rent)}`;
}

function rangeText(l: Listing, g: GroupResult): string {
  const s = g.summary!;
  const range = `${formatManwon(s.minManwon)} ~ ${formatManwon(s.maxManwon)}`;
  return l.dealType === 'MONTHLY_RENT' ? `월 ${range}` : range;
}

export function computeResults(project: Project): { reported: CompareResult | null; asking: CompareResult | null } {
  const c = project.comparison;
  if (!c.queryDate) return { reported: null, asking: null };
  return {
    reported: compareRows('REPORTED_TRANSACTION', project.listing, c.reportedRows, c.queryDate, c.options),
    asking: compareRows('ASKING', project.listing, c.askingRows, c.queryDate, c.options),
  };
}

function buildCard(project: Project, result: CompareResult): ComparisonCard | null {
  const l = project.listing;
  const o = result.options;
  const asking = result.kind === 'ASKING';
  const groups: CardGroup[] = [];
  const used: GroupResult[] = [];
  const add = (g: GroupResult | null, label: string, selected: boolean) => {
    if (!g || !selected || g.insufficient) return;
    used.push(g);
    groups.push({
      label,
      lead: l.dealType === 'MONTHLY_RENT' ? `보증금 ${formatManwon(g.summary!.depositManwon)}이 같은 거래만` : undefined,
      rangeText: rangeText(l, g),
      countText: `유효 ${g.comparable.length}건`,
      note: g.summaryOmittedReason,
    });
  };
  add(result.same, '같은 단지', true);
  if (!groups.length) return null;
  add(result.nearby, '인근 단지 (별도 집계)', project.comparison.cardSelection.nearby);

  const rows = used.flatMap((g) => g.comparable);
  const names = [...new Set(rows.map((r) => r.source.name))];
  const verified = rows.map((r) => r.verifiedAt ?? '').sort().pop();
  const period = asking
    ? `호가 확인일 기준 최근 ${o.askingMaxAgeDays}일 이내`
    : `계약일 ${result.queryDate} 기준 최근 ${o.recentDays}일`;
  return {
    id: asking ? 'ASKING' : 'REPORTED',
    kind: result.kind,
    title: asking ? '현재 유사 매물 호가' : '최근 신고 실거래 참고',
    subjectLabel: '이 매물 호가',
    subjectValue: subjectPriceText(l),
    groups,
    scopeText: `${DEAL_LABEL[l.dealType]} · 전용 ${formatArea(l.exclusiveAreaM2)} ±${o.areaToleranceM2}㎡ · ${o.nearby.enabled && project.comparison.cardSelection.nearby ? '같은 단지 + 인근 단지(별도)' : '같은 단지'}`,
    periodText: period,
    queryDateText: `조회일 ${formatDateKo(result.queryDate)}${verified ? ` · 자료 확인일 ${formatDateKo(verified)}` : ''}`,
    sourceText: `출처: ${names.join(', ')}`,
    notes: [...result.notes, '층·수리 상태·입주 조건이 같다는 의미가 아닙니다.'],
    disclaimer: COMPARISON_DISCLAIMER,
  };
}

/** 선택된 비교 카드를 만든다. 표본 3건 미만·권한 미확인·조회일 없음이면 카드를 생략하고 사유를 돌려준다. */
export function buildComparisonCards(project: Project): { cards: ComparisonCard[]; omitted: OmittedCard[] } {
  const cards: ComparisonCard[] = [];
  const omitted: OmittedCard[] = [];
  const sel = project.comparison.cardSelection;
  if (!profileOf(project.listing.propertyType).comparison) {
    // 비교 카드는 국토교통부 아파트 실거래·같은 단지 기준이라 다른 매물 유형에는 만들지 않는다
    for (const id of ['REPORTED', 'ASKING'] as const)
      if (id === 'REPORTED' ? sel.reported : sel.asking) omitted.push({ id, reason: 'UNSUPPORTED_TYPE', message: '주변 매물 비교 카드는 아파트(같은 단지 기준)만 지원합니다 — 이 매물 유형에서는 카드를 생략합니다' });
    return { cards, omitted };
  }
  const { reported, asking } = computeResults(project);
  if (!reported || !asking) {
    for (const id of ['REPORTED', 'ASKING'] as const)
      if (id === 'REPORTED' ? sel.reported : sel.asking) omitted.push({ id, reason: 'NO_QUERY_DATE', message: '조회일이 없어 비교 카드를 만들 수 없습니다' });
    return { cards, omitted };
  }
  const subjectOk = !!subjectPriceText(project.listing) && !/확인 불가/.test(subjectPriceText(project.listing));

  const handle = (id: 'REPORTED' | 'ASKING', selected: boolean, result: CompareResult) => {
    if (!selected) {
      omitted.push({ id, reason: 'NOT_SELECTED', message: '카드로 선택되지 않았습니다' });
      return;
    }
    if (!subjectOk) {
      omitted.push({ id, reason: 'NO_SUBJECT_PRICE', message: '홍보 대상 매물 가격이 없어 카드를 만들 수 없습니다' });
      return;
    }
    if (id === 'ASKING') {
      const groups = [result.same, ...(sel.nearby && result.nearby ? [result.nearby] : [])];
      if (groups.some((g) => g.included.some((r) => !r.usage.videoReuseAllowed))) {
        omitted.push({ id, reason: 'NO_VIDEO_RIGHT', message: '영상 재사용 권한이 확인되지 않은 호가가 표본에 있어 카드를 생략했습니다' });
        return;
      }
    }
    const card = buildCard(project, result);
    if (card) cards.push(card);
    else omitted.push({ id, reason: 'INSUFFICIENT', message: '비교 자료 부족 (유효 표본 3건 미만) — 기본 영상에서 카드를 생략합니다' });
  };
  handle('REPORTED', sel.reported, reported);
  handle('ASKING', sel.asking, asking);
  return { cards, omitted };
}
