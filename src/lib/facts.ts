import { DEAL_LABEL, formatArea, formatDateKo, formatKrw, formatManwon } from './format';
import { areaWord, directionBasisLabel, profileOf } from './property';
import type { Listing, Project } from './schema';

/** 영상 카드와 YouTube 설명란이 함께 쓰는 표시 사실. 확인되지 않은 값은 ‘확인 불가’로 표시하고 0 으로 바꾸지 않는다. */

export type FactRow = [label: string, value: string];

export function locationText(l: Listing): string {
  const loc = l.location;
  const parts = loc.exception.applied
    ? [loc.sido, loc.sigungu, loc.legalDong, loc.complexName]
    : [loc.sido, loc.sigungu, loc.legalDong, loc.jibun, loc.complexName, loc.buildingDong];
  return parts.filter(Boolean).join(' ');
}

export function regionText(l: Listing): string {
  return [l.location.sigungu, l.location.legalDong].filter(Boolean).join(' ');
}

export function floorText(l: Listing): string {
  const f = l.floor;
  const total = typeof f.totalFloors === 'number' ? `총 ${f.totalFloors}층` : '총 층수 확인 불가';
  if (f.exception.applied) return `${f.band ?? '확인 불가'} / ${total}`;
  if (typeof f.currentFloor !== 'number') return `확인 불가 / ${total}`;
  return `${f.currentFloor < 0 ? `지하 ${-f.currentFloor}` : f.currentFloor}층 / ${total}`;
}

export function moveInText(l: Listing): string {
  const m = l.moveIn;
  if (m.type === 'DATE') return formatDateKo(m.date);
  if (m.type === 'IMMEDIATE') return m.immediateConfirmed ? '즉시입주' : '확인 불가';
  if (m.type === 'NEGOTIABLE_PERIOD' && m.periodMonth && m.period) {
    const [y, mo] = m.periodMonth.split('-');
    return `${y}년 ${Number(mo)}월 ${m.period} (협의 가능)`;
  }
  return '확인 불가';
}

export function maintenanceText(l: Listing): { total: string; items?: string } {
  const m = l.maintenanceFee;
  if (m.status === 'UNKNOWN') return { total: '확인 불가' };
  if (m.status === 'NONE') return { total: '없음' };
  const total = `월 ${formatKrw(m.monthlyKrw)}${m.isFixed ? ' (정액)' : ' (월평균)'}`;
  const items = m.items.length ? m.items.map((i) => `${i.name} ${formatKrw(i.amountKrw)}`).join(' · ') : m.includedItemsNote || undefined;
  return { total, items };
}

export function parkingText(l: Listing): string {
  const p = l.parking;
  if (p.status === 'AVAILABLE') return typeof p.spaces === 'number' ? `${p.spaces}대${p.note ? ` (${p.note})` : ''}` : '확인 불가';
  return p.status === 'NONE' ? '없음' : '확인 불가';
}

export function directionText(l: Listing): string {
  const d = l.direction;
  return d.value ? `${d.value}향 (${directionBasisLabel(l.propertyType)} 기준)` : '확인 불가';
}

export function priceRows(l: Listing): FactRow[] {
  if (l.dealType === 'SALE') return [['매매가', formatManwon(l.salePriceManwon)]];
  if (l.dealType === 'JEONSE') return [['전세보증금', formatManwon(l.jeonseDepositManwon)]];
  return [['보증금', formatManwon(l.monthlyDepositManwon)], ['월 차임', formatManwon(l.monthlyRentManwon)]];
}

export function registryNotices(l: Listing): string[] {
  const n: string[] = [];
  if (l.buildingRegistry.violationBuilding === 'YES') n.push('위반건축물');
  if (l.buildingRegistry.unregistered === 'YES') n.push('미등기건물');
  return n;
}

export function conditionRows(l: Listing): FactRow[] {
  const mt = maintenanceText(l);
  const showFee = profileOf(l.propertyType).maintenance || l.maintenanceFee.status !== 'UNKNOWN';
  return [['거래 형태', DEAL_LABEL[l.dealType]], ...priceRows(l), ...(showFee ? ([['관리비', mt.total + (mt.items ? `\n${mt.items}` : '')]] as FactRow[]) : []), ...(profileOf(l.propertyType).moveIn || l.moveIn.type !== 'UNKNOWN' ? ([['입주가능일', moveInText(l)]] as FactRow[]) : [])];
}

/** 매물 유형에 의미가 있는 항목만 보여 준다 (예: 토지에는 층·방·욕실이 없다). 값이 입력되어 있으면 유형과 관계없이 보여 준다. */
export function detailRows(l: Listing): FactRow[] {
  const prof = profileOf(l.propertyType);
  const rows: FactRow[] = [['소재지', locationText(l)], [areaWord(l.propertyType), formatArea(l.exclusiveAreaM2)]];
  if (l.landCategory?.trim()) rows.push(['지목', l.landCategory.trim()]);
  else if (prof.landCategory) rows.push(['지목', '확인 불가']);
  if (l.buildingUse?.trim()) rows.push(['건축물 용도', l.buildingUse.trim()]);
  else if (prof.buildingUse) rows.push(['건축물 용도', '확인 불가']);
  if (prof.floors || typeof l.floor.currentFloor === 'number' || typeof l.floor.totalFloors === 'number') rows.push(['층', floorText(l)]);
  if (prof.rooms || prof.bathrooms || l.rooms !== undefined || l.bathrooms !== undefined) rows.push(['방 / 욕실', `${l.rooms ?? '확인 불가'}개 / ${l.bathrooms ?? '확인 불가'}개`]);
  if (prof.direction || l.direction.value) rows.push(['방향', directionText(l)]);
  if (prof.parking || l.parking.status !== 'UNKNOWN') rows.push(['주차', parkingText(l)]);
  if (prof.useApprovalDate || l.useApprovalDate) rows.push(['사용승인일', formatDateKo(l.useApprovalDate)]);
  const notices = registryNotices(l);
  if (notices.length) rows.push(['표시 사항', notices.join(', ')]);
  return rows;
}

export function officeRows(p: Project): FactRow[] {
  const o = p.office;
  return [['중개사무소', o.name], ['소재지', o.address], ['연락처', o.phone], ['등록번호', o.registrationNumber], ['개업공인중개사', o.brokerName]];
}
