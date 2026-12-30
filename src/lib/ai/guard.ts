import { scanAdText } from '../adPhrases';
import type { Listing, Photo, Project } from '../schema';
import { CAPTION_MAX_CHARS, CaptionError, PhotoCaptionResultSchema, type AiDraft, type PhotoCaptionResult } from './types';

/** 이미지 버전: 전송에 쓰는 파일(가린 사본이 있으면 사본)의 해시. 사진이 교체되면 달라진다. */
export function imageVersionOf(photo: Photo): string {
  const original = photo.sha256 ?? photo.src;
  return photo.ai.maskedSrc ? `${original}+${photo.ai.maskedSha256 ?? photo.ai.maskedSrc}` : original;
}

export type SendEligibility = { ok: true; source: 'original' | 'masked'; src: string } | { ok: false; reason: string };

/** 외부 전송 가능 여부: 개인정보 검토가 끝났고 사용자가 전송을 허용한 사진만. */
export function aiSendEligibility(photo: Photo): SendEligibility {
  if (!photo.ai.sendAllowed) return { ok: false, reason: '이 사진의 외부 전송을 허용하지 않았습니다' };
  const c = photo.privacy.checked;
  const allChecked = c.faces && c.mail && c.vehiclePlate && c.doorLock;
  if (photo.privacy.status === 'CLEARED' && allChecked) return { ok: true, source: photo.ai.maskedSrc ? 'masked' : 'original', src: photo.ai.maskedSrc ?? photo.src };
  if (photo.privacy.status === 'ISSUES_FOUND') {
    if (photo.ai.maskedSrc && photo.ai.maskedReviewed) return { ok: true, source: 'masked', src: photo.ai.maskedSrc };
    return { ok: false, reason: '개인정보 노출이 있는 사진은 가린 사본을 올리고 검토해야 전송할 수 있습니다' };
  }
  return { ok: false, reason: '개인정보 검토가 끝나지 않았습니다' };
}

/** 모델이 코드 펜스나 설명 문장으로 감싸 보낸 JSON 도 읽는다. 실패하면 INVALID_RESPONSE. */
export function parseJsonText(raw: string): unknown {
  let text = raw.trim();
  const fence = text.match(/^```(?:json)?\s*([\s\S]*?)\s*```$/);
  if (fence) text = fence[1];
  try {
    return JSON.parse(text);
  } catch {
    // 앞뒤에 설명이 붙은 경우: 첫 ‘{’ 부터 마지막 ‘}’ 까지를 다시 시도한다
    const a = text.indexOf('{');
    const b = text.lastIndexOf('}');
    if (a >= 0 && b > a) {
      try {
        return JSON.parse(text.slice(a, b + 1));
      } catch {
        /* 아래에서 오류 */
      }
    }
    throw new CaptionError('INVALID_RESPONSE', 'json-parse');
  }
}

export function parseModelJson(raw: string): PhotoCaptionResult {
  const json = parseJsonText(raw);
  const r = PhotoCaptionResultSchema.safeParse(json);
  if (!r.success) throw new CaptionError('INVALID_RESPONSE', `zod: ${r.error.issues.map((i) => i.path.join('.') || '(root)').join(',')}`);
  return r.data;
}

/** 사진만으로 확인할 수 없는 정보(면적·방향·수리·채광·옵션·가격 등)가 섞이면 사람이 검토하도록 표시한다. */
const RISKY = /\d+\s*(㎡|평)|[동서남북]향|리모델링|올수리|수리|채광|풀\s*옵션|옵션|시세|가격|급매|최저|즉시\s*입주|입주\s*가능|도보|역세권/;

export function guardCaptionResult(r: PhotoCaptionResult): PhotoCaptionResult {
  if (r.needsReview || !(RISKY.test(r.caption) || RISKY.test(r.description))) return r;
  return { ...r, needsReview: true, reviewReason: r.reviewReason ?? '사진만으로 확인할 수 없는 정보(면적·방향·수리·채광·옵션·가격 등)가 포함되었을 수 있습니다' };
}

export function makeDraft(r: PhotoCaptionResult, meta: { provider: string; model: string; imageVersion: string; now: Date; allowedFacts?: string[] }): AiDraft {
  // 제공한 목록에 있는 문장만 ‘메모에서 가져온 사실’로 인정한다 (모델이 지어낸 문장은 버린다)
  const allowed = new Set(meta.allowedFacts ?? []);
  const used = r.noteFactsUsed.filter((f) => allowed.has(f));
  let g = guardCaptionResult({ ...r, noteFactsUsed: used });
  // 메모 정보는 사진으로 확인된 사실이 아니므로 사람이 확인한 뒤에만 적용하게 한다
  if (used.length && !g.needsReview) g = { ...g, needsReview: true, reviewReason: '중개사 메모 정보가 포함되어 있습니다. 메모 내용이 사실인지 확인하세요' };
  return { ...g, provider: meta.provider, model: meta.model, imageVersion: meta.imageVersion, generatedAt: meta.now.toISOString(), edited: false };
}

const mapPhoto = (p: Project, photoId: string, fn: (x: Photo) => Photo): Project => ({ ...p, photos: p.photos.map((x) => (x.photoId === photoId ? fn(x) : x)) });

export type DraftApplyResult = { project: Project; applied: true } | { project: Project; applied: false; reason: 'PHOTO_NOT_FOUND' | 'PHOTO_REPLACED' };

/**
 * 응답을 프로젝트에 초안으로 저장한다. 요청 당시의 photoId·이미지 버전과 현재 사진이 다르면(응답 전에 교체됨) 폐기한다.
 * 초안은 photo.ai.draft 에만 들어가며 직접 작성한 자막(caption)·설명(description)은 건드리지 않는다.
 */
export function applyDraftResult(project: Project, request: { photoId: string; imageVersion: string }, draft: AiDraft): DraftApplyResult {
  const photo = project.photos.find((p) => p.photoId === request.photoId);
  if (!photo) return { project, applied: false, reason: 'PHOTO_NOT_FOUND' };
  if (imageVersionOf(photo) !== request.imageVersion || draft.imageVersion !== request.imageVersion) return { project, applied: false, reason: 'PHOTO_REPLACED' };
  return { project: mapPhoto(project, photo.photoId, (x) => ({ ...x, ai: { ...x.ai, draft } })), applied: true };
}

export function editDraft(project: Project, photoId: string, patch: { caption?: string; description?: string }): { project: Project; error?: string } {
  const photo = project.photos.find((p) => p.photoId === photoId);
  if (!photo?.ai.draft) return { project, error: '편집할 초안이 없습니다' };
  const caption = patch.caption ?? photo.ai.draft.caption;
  if (Array.from(caption).length > CAPTION_MAX_CHARS) return { project, error: `자막은 공백 포함 ${CAPTION_MAX_CHARS}자 이하여야 합니다` };
  const next: AiDraft = { ...photo.ai.draft, caption, description: patch.description ?? photo.ai.draft.description, edited: true };
  return { project: mapPhoto(project, photoId, (x) => ({ ...x, ai: { ...x.ai, draft: next } })) };
}

export type ApplyCaptionError = 'NO_DRAFT' | 'DRAFT_STALE' | 'REVIEW_REQUIRED' | 'EXISTING_CAPTION' | 'INVALID_CAPTION' | 'FORBIDDEN_PHRASE';

/**
 * ‘자막에 적용’: 사용자가 눌렀을 때만 photo.caption 을 바꾼다 (사진 자막 한 곳만 수정, 매물 정보·비교 카드·필수표시는 수정하지 못한다).
 * 자막이 바뀌면 사진 버전 해시가 달라져 기존 승인이 무효가 되므로 호출 측에서 invalidateApprovalIfChanged 를 적용한다.
 */
export function applyDraftToCaption(
  project: Project,
  photoId: string,
  opts: { overwriteExisting?: boolean; reviewConfirmed?: boolean } = {},
): { project: Project; error?: ApplyCaptionError; detail?: string } {
  const photo = project.photos.find((p) => p.photoId === photoId);
  const draft = photo?.ai.draft;
  if (!photo || !draft) return { project, error: 'NO_DRAFT' };
  if (draft.imageVersion !== imageVersionOf(photo)) return { project, error: 'DRAFT_STALE' };
  if (draft.needsReview && !opts.reviewConfirmed) return { project, error: 'REVIEW_REQUIRED', detail: draft.reviewReason ?? undefined };
  const caption = draft.caption.trim();
  if (!caption || Array.from(caption).length > CAPTION_MAX_CHARS) return { project, error: 'INVALID_CAPTION' };
  const hit = scanAdText(caption, project.listing.verifiedClaims as Listing['verifiedClaims'])[0];
  if (hit) return { project, error: 'FORBIDDEN_PHRASE', detail: hit.match };
  if (photo.caption.trim() && photo.caption !== caption && !opts.overwriteExisting) return { project, error: 'EXISTING_CAPTION' };
  return { project: mapPhoto(project, photoId, (x) => ({ ...x, caption, ai: { ...x.ai, captionSource: 'ai' } })) };
}

/** 일괄 분석 대상: 외부 전송 조건을 충족하고, 초안이 없으며, (자막·설명이 없거나 공간 라벨이 정해지지 않은) 사진 (최대 max 장) */
export function selectBatchTargets(photos: Photo[], max = 10): { ids: string[]; skipped: { photoId: string; reason: string }[] } {
  const ids: string[] = [];
  const skipped: { photoId: string; reason: string }[] = [];
  for (const p of [...photos].sort((a, b) => a.order - b.order)) {
    const hasText = !!(p.caption.trim() || p.description.trim());
    if (p.ai.draft || (hasText && p.spaceLabel !== '기타 실내')) continue;
    const e = aiSendEligibility(p);
    if (!e.ok) skipped.push({ photoId: p.photoId, reason: e.reason });
    else if (ids.length < max) ids.push(p.photoId);
  }
  return { ids, skipped };
}

export type ApplyLabelError = 'NO_DRAFT' | 'DRAFT_STALE' | 'NO_LABEL' | 'EXISTING_LABEL';

/**
 * ‘AI 라벨 적용’: 사용자가 눌렀을 때만 photo.spaceLabel 을 바꾼다. 이미 사용자가 정한 라벨(기타 실내가 아닌 값)은 덮어쓰지 않는다.
 * 라벨이 바뀌면 사진 버전 해시가 달라져 기존 승인이 무효가 되므로 호출 측에서 invalidateApprovalIfChanged 를 적용한다.
 */
export function applyDraftLabel(project: Project, photoId: string, opts: { overwriteExisting?: boolean } = {}): { project: Project; error?: ApplyLabelError } {
  const photo = project.photos.find((p) => p.photoId === photoId);
  const draft = photo?.ai.draft;
  if (!photo || !draft) return { project, error: 'NO_DRAFT' };
  if (draft.imageVersion !== imageVersionOf(photo)) return { project, error: 'DRAFT_STALE' };
  if (!draft.spaceLabel) return { project, error: 'NO_LABEL' };
  if (photo.spaceLabel !== '기타 실내' && photo.spaceLabel !== draft.spaceLabel && !opts.overwriteExisting) return { project, error: 'EXISTING_LABEL' };
  return { project: mapPhoto(project, photoId, (x) => ({ ...x, spaceLabel: draft.spaceLabel! })) };
}

export interface BulkApplySummary {
  labels: number;
  captions: number;
  needsReview: number;
  existing: number;
  failed: number;
}

/**
 * ‘AI 초안 일괄 적용’(사용자가 버튼을 눌렀을 때만): 최신 초안이 있는 사진에 대해
 * 라벨이 정해지지 않았으면 AI 라벨을, 자막이 비어 있고 ‘확인 필요’가 아닌 초안이면 AI 자막을 적용한다.
 * 직접 쓴 자막·정한 라벨은 덮어쓰지 않고, ‘확인 필요’ 초안은 건드리지 않아 사진별로 검토하게 한다.
 */
export function applyAllDrafts(project: Project, opts: { includeNeedsReview?: boolean } = {}): { project: Project; summary: BulkApplySummary } {
  const summary: BulkApplySummary = { labels: 0, captions: 0, needsReview: 0, existing: 0, failed: 0 };
  let cur = project;
  for (const p of [...project.photos].sort((a, b) => a.order - b.order)) {
    if (!p.ai.draft || p.ai.draft.imageVersion !== imageVersionOf(p)) continue;
    const lab = applyDraftLabel(cur, p.photoId);
    if (!lab.error) {
      cur = lab.project;
      summary.labels++;
    }
    if (p.ai.draft.needsReview && !opts.includeNeedsReview) {
      summary.needsReview++;
      continue;
    }
    const cap = applyDraftToCaption(cur, p.photoId, { reviewConfirmed: !!opts.includeNeedsReview });
    if (!cap.error) {
      cur = cap.project;
      summary.captions++;
    } else if (cap.error === 'EXISTING_CAPTION') summary.existing++;
    else summary.failed++;
  }
  return { project: cur, summary };
}
