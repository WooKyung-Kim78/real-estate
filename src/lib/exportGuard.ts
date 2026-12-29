import { buildComparisonCards, type ComparisonCard } from './compare/cards';
import type { Project } from './schema';
import { buildStoryboard, type Storyboard } from './storyboard';
import { validateListingForExport, type ValidationResult } from './validate';

/**
 * 렌더 진입점 공통 가드. 앱(서버)·CLI·Remotion 컴포지션이 모두 이 로직을 거친다.
 * 승인 전/테스트 데이터는 워터마크가 있는 검토용 미리보기만 만들 수 있다.
 */

export type ExportMode = 'review' | 'publish';

export const WATERMARK_REVIEW = '검토용 · 게시 금지';
export const WATERMARK_TEST = '테스트용 · 게시 금지';

export interface RenderPlan {
  requestedMode: ExportMode;
  /** 실제로 적용되는 모드. publish 요청이라도 검증을 통과하지 못하면 allowed=false 로 렌더하지 않는다 */
  effectiveMode: ExportMode;
  allowed: boolean;
  watermark: string | null;
  validation: ValidationResult;
  cards: ComparisonCard[];
  storyboard: Storyboard;
  blockedReason?: string;
}

export function planRender(project: Project, requestedMode: ExportMode, opts: { now?: Date } = {}): RenderPlan {
  const validation = validateListingForExport(project, opts);
  const { cards } = buildComparisonCards(project);
  const storyboard = buildStoryboard(project, cards);
  const publishable = validation.blockingErrors.length === 0;
  const base = { requestedMode, validation, cards, storyboard };
  if (project.listing.isTestData) {
    // 테스트 데이터는 승인 버튼과 무관하게 항상 ‘테스트용 · 게시 금지’
    return {
      ...base,
      effectiveMode: 'review',
      allowed: requestedMode === 'review',
      watermark: WATERMARK_TEST,
      blockedReason: requestedMode === 'publish' ? '테스트 데이터는 게시용으로 내보낼 수 없습니다' : undefined,
    };
  }
  if (requestedMode === 'publish') {
    if (!publishable)
      return { ...base, effectiveMode: 'review', allowed: false, watermark: WATERMARK_REVIEW, blockedReason: `검증 실패 ${validation.blockingErrors.length}건: ${validation.blockingErrors.map((e) => e.code).join(', ')}` };
    return { ...base, effectiveMode: 'publish', allowed: true, watermark: null };
  }
  return { ...base, effectiveMode: 'review', allowed: true, watermark: WATERMARK_REVIEW };
}

export class ExportBlockedError extends Error {
  constructor(public plan: RenderPlan) {
    super(plan.blockedReason ?? '게시용 내보내기가 차단되었습니다');
  }
}

/** 게시용 렌더 직전에 호출한다. 차단 사유가 있으면 예외를 던진다. */
export function assertPublishable(project: Project, opts: { now?: Date } = {}): RenderPlan {
  const plan = planRender(project, 'publish', opts);
  if (!plan.allowed) throw new ExportBlockedError(plan);
  return plan;
}
