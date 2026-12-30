import { buildComparisonCards, type ComparisonCard } from './compare/cards';
import { DEAL_LABEL, formatArea } from './format';
import { conditionRows, detailRows, locationText, officeRows, regionText } from './facts';
import { areaShort, propertyShortLabel } from './property';
import { scanAdText } from './adPhrases';
import type { Project } from './schema';

export const AD_NOTICE = [
  '이 영상은 개업공인중개사가 의뢰받은 중개대상물 광고입니다.',
  '표시된 내용은 게시 시점 기준이며, 계약 체결 등으로 변경되거나 광고가 내려갈 수 있습니다.',
  '비교 자료는 참고용이며 가격의 적정성이나 시세를 보증하지 않습니다.',
];

function cardBlock(c: ComparisonCard): string[] {
  return [
    `■ ${c.title}`,
    `${c.subjectLabel}: ${c.subjectValue}`,
    ...c.groups.map((g) => `${g.label}: ${g.lead ? `${g.lead} · ` : ''}${g.rangeText} (${g.countText})${g.note ? ` — ${g.note}` : ''}`),
    `비교 범위: ${c.scopeText}`,
    `비교 기간: ${c.periodText}`,
    c.queryDateText,
    c.sourceText,
    ...c.notes,
    c.disclaimer,
  ];
}

/** 승인된 같은 데이터로 YouTube 제목·설명란 초안을 만든다. 우위 문구는 생성하지 않는다. */
export function generateYoutubeCopy(project: Project): { title: string; description: string; warnings: string[] } {
  const l = project.listing;
  const o = project.office;
  const base = [regionText(l), l.location.complexName, propertyShortLabel(l.propertyType), DEAL_LABEL[l.dealType], `${areaShort(l.propertyType)} ${formatArea(l.exclusiveAreaM2)}`].filter(Boolean).join(' ');
  let title = `${base} | ${o.name}`;
  if (title.length > 100) title = base.slice(0, 100);

  const { cards } = buildComparisonCards(project);
  const section = (head: string, rows: [string, string][]) => [`[${head}]`, ...rows.map(([k, v]) => `${k}: ${v.replace(/\n/g, ' / ')}`)];
  const lines = [
    ...section('매물 정보', [['소재지', locationText(l)], ...conditionRows(l), ...detailRows(l).filter(([k]) => k !== '소재지')]),
    '',
    ...(cards.length ? ['[주변 비교 참고]', ...cards.flatMap((c) => [...cardBlock(c), '']) ] : []),
    ...section('중개사무소', officeRows(project)),
    '',
    ...AD_NOTICE,
  ];
  const description = lines.join('\n');
  const warnings = scanAdText(`${title}\n${description}`, l.verifiedClaims).map((h) => `자동 생성 문구에 금지 표현이 포함되었습니다: ${h.match}`);
  return { title, description, warnings };
}
