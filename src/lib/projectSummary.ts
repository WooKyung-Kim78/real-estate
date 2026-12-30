import type { ProjectSummary, WorkflowStatus } from './app-types';
import { changedVersions } from './approval';
import { DEAL_LABEL, formatArea, formatManwon } from './format';
import { areaShort } from './property';
import type { Project } from './schema';

/** 목록 화면용 요약. 매물 내용 전체가 아니라 목록에 필요한 값만 담는다. */
export function projectTitle(project: Project): string {
  const l = project.listing;
  const name = l.location.complexName.trim() || [l.location.sigungu, l.location.legalDong].filter(Boolean).join(' ') || l.listingId;
  return l.exclusiveAreaM2 ? `${name} · ${areaShort(l.propertyType)} ${formatArea(l.exclusiveAreaM2)}` : name;
}

export function priceText(project: Project): string {
  const l = project.listing;
  if (l.dealType === 'SALE') return `${DEAL_LABEL.SALE} ${formatManwon(l.salePriceManwon)}`;
  if (l.dealType === 'JEONSE') return `${DEAL_LABEL.JEONSE} ${formatManwon(l.jeonseDepositManwon)}`;
  return `${DEAL_LABEL.MONTHLY_RENT} 보증금 ${formatManwon(l.monthlyDepositManwon)} / 월 ${formatManwon(l.monthlyRentManwon)}`;
}

export function summarizeProject(id: string, project: Project, meta: { workflowStatus: WorkflowStatus; createdAt: string; updatedAt: string }): ProjectSummary {
  const photos = [...project.photos].sort((a, b) => a.order - b.order);
  const cover = photos.find((p) => p.useInVideo) ?? photos[0];
  return {
    id,
    title: projectTitle(project),
    workflowStatus: meta.workflowStatus,
    createdAt: meta.createdAt,
    updatedAt: meta.updatedAt,
    dealType: project.listing.dealType,
    priceText: priceText(project),
    photoCount: photos.length,
    thumbnail: cover?.src,
    approved: !!project.approval && changedVersions(project).length === 0,
    isTestData: project.listing.isTestData,
  };
}
