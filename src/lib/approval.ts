import { hashOf } from './hash';
import { buildComparisonCards } from './compare/cards';
import type { Approval, Project } from './schema';

/** 승인 대상 데이터의 버전. 하나라도 바뀌면 기존 승인은 무효가 된다. */

export type VersionKey = keyof Approval['versions'];

export const VERSION_LABEL: Record<VersionKey, string> = {
  listing: '매물 정보',
  price: '가격·거래조건 금액',
  status: '거래 상태·중개의뢰',
  photos: '사진',
  comparison: '비교 자료·조건',
  terms: '표시 조건·중개사무소',
};

export function computeVersions(project: Project): Approval['versions'] {
  const { listing, office, photos, comparison } = project;
  const price = {
    dealType: listing.dealType,
    sale: listing.salePriceManwon,
    jeonse: listing.jeonseDepositManwon,
    monthlyDeposit: listing.monthlyDepositManwon,
    monthlyRent: listing.monthlyRentManwon,
  };
  const status = { status: listing.status, checkedAt: listing.statusCheckedAt, request: listing.brokerageRequest, engagement: listing.engagement };
  const {
    salePriceManwon: _s, jeonseDepositManwon: _j, monthlyDepositManwon: _md, monthlyRentManwon: _mr,
    status: _st, statusCheckedAt: _sc, brokerageRequest: _br, ...terms
  } = listing;
  const { naverUrl: _n, ...comparisonCore } = comparison;
  const { cards } = buildComparisonCards(project);
  return {
    listing: hashOf(listing),
    price: hashOf(price),
    status: hashOf(status),
    // AI 초안·전송 설정은 영상에 쓰이지 않으므로 승인 버전에서 제외한다. 자막(caption)이 바뀌면 해시가 달라져 승인이 무효가 된다.
    photos: hashOf([...photos].sort((a, b) => a.order - b.order).map(({ ai: _ai, description: _d, ...rest }) => rest)),
    comparison: hashOf({ comparisonCore, cards }),
    terms: hashOf({ terms, office }),
  };
}

export function changedVersions(project: Project): VersionKey[] {
  if (!project.approval) return [];
  const now = computeVersions(project);
  return (Object.keys(now) as VersionKey[]).filter((k) => now[k] !== project.approval!.versions[k]);
}

/** 현재 데이터로 새 승인 기록을 만든다. 승인자 확인(이름 일치)은 호출 측과 validate 가 함께 검사한다. */
export function createApproval(project: Project, approvedBy: string, note = '', at = new Date()): Approval {
  return { approvedBy, approvedAt: at.toISOString(), versions: computeVersions({ ...project, approval: undefined }), note };
}

/** 가격·사진·거래 상태·비교 자료·조건이 바뀌었으면 승인을 제거한다 (편집 화면에서 호출) */
export function invalidateApprovalIfChanged(project: Project): Project {
  return project.approval && changedVersions(project).length ? { ...project, approval: undefined } : project;
}
