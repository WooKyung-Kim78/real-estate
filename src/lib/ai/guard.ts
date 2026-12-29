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

export function parseModelJson(raw: string): PhotoCaptionResult {
  let text = raw.trim();
  const fence = text.match(/^```(?:json)?\s*([\s\S]*?)\s*```$/);
  if (fence) text = fence[1];
  let json: unknown;
  try {
    json = JSON.parse(text);
  } catch {
    throw new CaptionError('INVALID_RESPONSE', 'json-parse');
  }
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

export function makeDraft(r: PhotoCaptionResult, meta: { provider: string; model: string; imageVersion: string; now: Date }): AiDraft {
  return { ...guardCaptionResult(r), provider: meta.provider, model: meta.model, imageVersion: meta.imageVersion, generatedAt: meta.now.toISOString(), edited: false };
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

/** 일괄 생성 대상: 자막·설명·초안이 모두 없고 외부 전송 조건을 충족하는 사진 (최대 max 장) */
export function selectBatchTargets(photos: Photo[], max = 10): { ids: string[]; skipped: { photoId: string; reason: string }[] } {
  const ids: string[] = [];
  const skipped: { photoId: string; reason: string }[] = [];
  for (const p of [...photos].sort((a, b) => a.order - b.order)) {
    if (p.caption.trim() || p.description.trim() || p.ai.draft) continue;
    const e = aiSendEligibility(p);
    if (!e.ok) skipped.push({ photoId: p.photoId, reason: e.reason });
    else if (ids.length < max) ids.push(p.photoId);
  }
  return { ids, skipped };
}
