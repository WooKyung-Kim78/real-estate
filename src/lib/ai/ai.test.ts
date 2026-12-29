import { describe, expect, it } from 'vitest';
import { changedVersions, createApproval, invalidateApprovalIfChanged } from '../approval';
import { sampleProject } from '../samples';
import type { Photo, Project } from '../schema';
import { validateListingForExport } from '../validate';
import { BATCH_DEFAULTS, failedIds, runBatch } from './batch';
import { aiSendEligibility, applyDraftResult, applyDraftToCaption, editDraft, guardCaptionResult, imageVersionOf, makeDraft, parseModelJson, selectBatchTargets } from './guard';
import { CaptionError, PhotoCaptionResultSchema } from './types';

const good: { caption: string; description: string; needsReview: boolean; reviewReason: string | null } = { caption: '싱크대 옆으로 이어지는 조리대', description: '주방 싱크대 옆으로 조리대가 이어져 있습니다.', needsReview: false, reviewReason: null };

function withAi(p: Project, photoId: string, fn: (x: Photo) => Photo): Project {
  return { ...p, photos: p.photos.map((x) => (x.photoId === photoId ? fn(x) : x)) };
}
/** p1 을 외부 전송 가능 상태(이미지 해시 기록 + 전송 허용)로 만든 프로젝트 (승인 없음) */
function aiProject(_unused = false): Project {
  return withAi(sampleProject({ approved: false }), 'p1', (x) => ({ ...x, sha256: 'hash-v1', ai: { ...x.ai, sendAllowed: true } }));
}
const draftFor = (p: Project, over: Partial<typeof good> = {}) => makeDraft({ ...good, ...over }, { provider: 'openai', model: 'm', imageVersion: imageVersionOf(p.photos[0]), now: new Date('2026-12-29T00:00:00Z') });

describe('모델 응답 검증 (Zod)', () => {
  it('정상 구조를 통과시키고 코드 펜스도 허용한다', () => {
    expect(parseModelJson(JSON.stringify(good))).toEqual(good);
    expect(parseModelJson('```json\n' + JSON.stringify(good) + '\n```').caption).toBe(good.caption);
  });

  it('잘못된 JSON·형식 위반은 INVALID_RESPONSE 로 거부한다', () => {
    const bad = (raw: string) => {
      try {
        parseModelJson(raw);
        return null;
      } catch (e) {
        return (e as CaptionError).code;
      }
    };
    expect(bad('이건 JSON 이 아닙니다')).toBe('INVALID_RESPONSE');
    expect(bad(JSON.stringify({ ...good, caption: '가'.repeat(31) }))).toBe('INVALID_RESPONSE'); // 30자 초과
    expect(bad(JSON.stringify({ ...good, caption: '조리대가 있습니다. 싱크대도 있습니다.' }))).toBe('INVALID_RESPONSE'); // 두 문장
    expect(bad(JSON.stringify({ ...good, description: '하나입니다. 둘입니다. 셋입니다.' }))).toBe('INVALID_RESPONSE');
    expect(bad(JSON.stringify({ ...good, caption: 'kitchen counter' }))).toBe('INVALID_RESPONSE'); // 한국어 아님
    expect(bad(JSON.stringify({ ...good, needsReview: 'no' }))).toBe('INVALID_RESPONSE');
    expect(bad(JSON.stringify({ ...good, extra: 1 }))).toBe('INVALID_RESPONSE');
    expect(bad(JSON.stringify({ caption: good.caption }))).toBe('INVALID_RESPONSE');
  });

  it('공백 포함 정확히 30자는 허용한다', () => {
    expect(PhotoCaptionResultSchema.safeParse({ ...good, caption: '가'.repeat(30) }).success).toBe(true);
  });

  it('사진만으로 알 수 없는 정보가 섞이면 needsReview 를 강제한다', () => {
    const r = guardCaptionResult({ ...good, caption: '남향 거실에 채광이 좋습니다' });
    expect(r.needsReview).toBe(true);
    expect(r.reviewReason).toBeTruthy();
    expect(guardCaptionResult(good).needsReview).toBe(false);
  });
});

describe('수동 설명 보존', () => {
  it('초안을 저장해도 직접 쓴 자막·설명은 바뀌지 않는다', () => {
    const p0 = withAi(aiProject(false), 'p1', (x) => ({ ...x, caption: '직접 쓴 자막', description: '직접 쓴 설명' }));
    const r = applyDraftResult(p0, { photoId: 'p1', imageVersion: imageVersionOf(p0.photos[0]) }, draftFor(p0));
    expect(r.applied).toBe(true);
    const p1 = r.project.photos[0];
    expect(p1.caption).toBe('직접 쓴 자막');
    expect(p1.description).toBe('직접 쓴 설명');
    expect(p1.ai.draft?.caption).toBe(good.caption);
  });

  it('‘자막에 적용’은 확인 없이 기존 자막을 덮어쓰지 않고, 확인 시에도 자막 한 곳만 바꾼다', () => {
    let p = withAi(aiProject(false), 'p1', (x) => ({ ...x, caption: '직접 쓴 자막', description: '직접 쓴 설명' }));
    p = applyDraftResult(p, { photoId: 'p1', imageVersion: imageVersionOf(p.photos[0]) }, draftFor(p)).project;
    const blocked = applyDraftToCaption(p, 'p1');
    expect(blocked.error).toBe('EXISTING_CAPTION');
    expect(blocked.project.photos[0].caption).toBe('직접 쓴 자막');
    const ok = applyDraftToCaption(p, 'p1', { overwriteExisting: true }).project;
    expect(ok.photos[0].caption).toBe(good.caption);
    expect(ok.photos[0].description).toBe('직접 쓴 설명');
    expect(ok.photos[0].ai.captionSource).toBe('ai');
    // 매물 정보·비교 카드·사무소(필수표시)는 수정되지 않는다
    expect(ok.listing).toEqual(p.listing);
    expect(ok.comparison).toEqual(p.comparison);
    expect(ok.office).toEqual(p.office);
  });

  it('needsReview 초안은 검토 확인 후에만, 금지 문구가 든 초안은 적용할 수 없다', () => {
    let p = aiProject(false);
    p = applyDraftResult(p, { photoId: 'p1', imageVersion: imageVersionOf(p.photos[0]) }, draftFor(p, { needsReview: true, reviewReason: '불확실' })).project;
    expect(applyDraftToCaption(p, 'p1').error).toBe('REVIEW_REQUIRED');
    expect(applyDraftToCaption(p, 'p1', { reviewConfirmed: true }).error).toBeUndefined();
    const bad = applyDraftResult(aiProject(false), { photoId: 'p1', imageVersion: imageVersionOf(p.photos[0]) }, draftFor(p, { caption: '주변 최저가 거실' }));
    expect(applyDraftToCaption(bad.project, 'p1', { reviewConfirmed: true }).error).toBe('FORBIDDEN_PHRASE');
  });

  it('초안 편집은 30자를 넘길 수 없다', () => {
    let p = aiProject(false);
    p = applyDraftResult(p, { photoId: 'p1', imageVersion: imageVersionOf(p.photos[0]) }, draftFor(p)).project;
    expect(editDraft(p, 'p1', { caption: '가'.repeat(31) }).error).toBeTruthy();
    const e = editDraft(p, 'p1', { caption: '넓은 거실 전경' });
    expect(e.project.photos[0].ai.draft).toMatchObject({ caption: '넓은 거실 전경', edited: true });
  });
});

describe('교체된 사진의 응답 폐기', () => {
  it('요청 당시와 이미지 버전이 다르면 초안을 저장하지 않는다', () => {
    const p0 = aiProject(false);
    const requested = { photoId: 'p1', imageVersion: imageVersionOf(p0.photos[0]) };
    const draft = draftFor(p0);
    const replaced = withAi(p0, 'p1', (x) => ({ ...x, sha256: 'hash-v2' }));
    const r = applyDraftResult(replaced, requested, draft);
    expect(r.applied).toBe(false);
    expect(r).toMatchObject({ reason: 'PHOTO_REPLACED' });
    expect(r.project.photos[0].ai.draft).toBeUndefined();
    // 사진이 삭제된 경우
    expect(applyDraftResult({ ...p0, photos: p0.photos.slice(1) }, requested, draft)).toMatchObject({ applied: false, reason: 'PHOTO_NOT_FOUND' });
  });

  it('초안을 만든 뒤 사진이 교체되면 자막 적용을 거부한다', () => {
    let p = aiProject(false);
    p = applyDraftResult(p, { photoId: 'p1', imageVersion: imageVersionOf(p.photos[0]) }, draftFor(p)).project;
    const replaced = withAi(p, 'p1', (x) => ({ ...x, sha256: 'hash-v2' }));
    expect(applyDraftToCaption(replaced, 'p1').error).toBe('DRAFT_STALE');
  });
});

describe('자막 변경 후 승인 무효화', () => {
  it('초안 저장은 승인에 영향이 없고, 자막 적용은 사진 버전을 바꿔 승인을 무효화한다', () => {
    const start = aiProject(false);
    const s: Project = { ...start, approval: createApproval(start, start.office.brokerName) };
    expect(changedVersions(s)).toEqual([]);
    expect(validateListingForExport(s).blockingErrors).toEqual([]);

    const withDraft = applyDraftResult(s, { photoId: 'p1', imageVersion: imageVersionOf(s.photos[0]) }, draftFor(s)).project;
    expect(changedVersions(withDraft)).toEqual([]); // 초안만으로는 무효가 되지 않음
    expect(invalidateApprovalIfChanged(withDraft).approval).toBeDefined();

    const applied = applyDraftToCaption(withDraft, 'p1').project;
    expect(changedVersions(applied)).toEqual(['photos']);
    const q = invalidateApprovalIfChanged(applied);
    expect(q.approval).toBeUndefined();
    expect(validateListingForExport(q).blockingErrors.map((e) => e.code)).toContain('NOT_APPROVED');
    // 재검토·재승인 후에는 다시 게시 가능
    expect(validateListingForExport({ ...q, approval: createApproval(q, q.office.brokerName) }).blockingErrors).toEqual([]);
  });
});

describe('외부 전송 조건', () => {
  const photo = (over: (x: Photo) => Photo) => over(sampleProject().photos[0]);
  it('전송 허용 + 개인정보 검토 완료 사진만 전송 가능하다', () => {
    expect(aiSendEligibility(photo((x) => x)).ok).toBe(false); // 기본 불허
    expect(aiSendEligibility(photo((x) => ({ ...x, ai: { ...x.ai, sendAllowed: true } }))).ok).toBe(true);
    expect(aiSendEligibility(photo((x) => ({ ...x, ai: { ...x.ai, sendAllowed: true }, privacy: { ...x.privacy, status: 'PENDING' } }))).ok).toBe(false);
    expect(aiSendEligibility(photo((x) => ({ ...x, ai: { ...x.ai, sendAllowed: true }, privacy: { ...x.privacy, checked: { ...x.privacy.checked, doorLock: false } } }))).ok).toBe(false);
  });

  it('개인정보 노출 사진은 가린 사본을 검토해야만 전송하고, 사본이 있으면 사본을 보낸다', () => {
    const exposed = (masked: boolean, reviewed: boolean) =>
      photo((x) => ({ ...x, privacy: { ...x.privacy, status: 'ISSUES_FOUND' }, ai: { ...x.ai, sendAllowed: true, maskedSrc: masked ? 'local-media/m.png' : undefined, maskedReviewed: reviewed } }));
    expect(aiSendEligibility(exposed(false, false)).ok).toBe(false);
    expect(aiSendEligibility(exposed(true, false)).ok).toBe(false);
    expect(aiSendEligibility(exposed(true, true))).toMatchObject({ ok: true, source: 'masked', src: 'local-media/m.png' });
  });
});

describe('일괄 실행', () => {
  it('동시 요청은 2건, 최대 10장이며 실패한 항목만 다시 시도할 수 있다', async () => {
    let active = 0;
    let peak = 0;
    const calls: string[] = [];
    const fail = new Set(['i3', 'i7']);
    const worker = async (id: string) => {
      calls.push(id);
      active++;
      peak = Math.max(peak, active);
      await new Promise((r) => setTimeout(r, 5));
      active--;
      if (fail.has(id)) throw new Error('boom');
    };
    const ids = Array.from({ length: 12 }, (_, i) => `i${i}`);
    const items = await runBatch(ids, worker);
    expect(items).toHaveLength(BATCH_DEFAULTS.max);
    expect(peak).toBe(2);
    expect(failedIds(items)).toEqual(['i3', 'i7']);
    fail.clear();
    calls.length = 0;
    const retry = await runBatch(failedIds(items), worker);
    expect(calls.sort()).toEqual(['i3', 'i7']);
    expect(failedIds(retry)).toEqual([]);
  });

  it('대상은 설명·초안이 없고 전송 가능한 사진뿐이다', () => {
    let p = sampleProject();
    const allow = (id: string) => (x: Photo) => (x.photoId === id ? { ...x, ai: { ...x.ai, sendAllowed: true } } : x);
    p = { ...p, photos: p.photos.map((x) => allow(['p1', 'p2', 'p3', 'p4'].includes(x.photoId) ? x.photoId : '')(x)) };
    p = { ...p, photos: p.photos.map((x) => (x.photoId === 'p2' ? { ...x, caption: '직접 쓴 자막' } : x.photoId === 'p3' ? { ...x, description: '직접 쓴 설명' } : x)) };
    const t = selectBatchTargets(p.photos);
    expect(t.ids).toEqual(['p1', 'p4']);
    expect(t.skipped.length).toBeGreaterThan(0);
    expect(selectBatchTargets(p.photos, 1).ids).toEqual(['p1']);
  });
});
