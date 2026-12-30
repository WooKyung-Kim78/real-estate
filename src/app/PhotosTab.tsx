import React, { useEffect, useRef, useState } from 'react';
import { ChevronLeftIcon, ChevronRightIcon } from 'lucide-react';
import { failedIds, runBatch, type BatchItem } from '../lib/ai/batch';
import { aiSendEligibility, applyAllDrafts, applyDraftLabel, applyDraftResult, applyDraftToCaption, editDraft, imageVersionOf, selectBatchTargets, type ApplyCaptionError, type ApplyLabelError } from '../lib/ai/guard';
import { CAPTION_MAX_CHARS, ERROR_MESSAGE } from '../lib/ai/types';
import { photoUrl } from '../lib/media';
import { isPhotoConfirmed } from '../lib/photoAttestation';
import type { Photo, Project } from '../lib/schema';
import { SPACE_LABELS } from '../lib/schema';
import { api, ApiError, type PublicAiSettings } from './api';
import { PhotoAttestation } from './components/PhotoAttestation';
import { Alert, AlertDescription } from './components/ui/alert';
import { Badge } from './components/ui/badge';
import { Button } from './components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './components/ui/dialog';
import { Input } from './components/ui/input';
import { Textarea } from './components/ui/textarea';
import { href, paths } from './router';
import { Check, Field, Section, Select } from './ui';
import type { TabProps } from './ListingTab';

type Run = { state: 'running' | 'error' | 'discarded'; message?: string };

const APPLY_MESSAGE: Record<ApplyCaptionError, string> = {
  NO_DRAFT: '적용할 초안이 없습니다.',
  DRAFT_STALE: '초안을 만든 뒤 사진이 바뀌어 적용할 수 없습니다. 다시 생성하세요.',
  REVIEW_REQUIRED: '확인이 필요한 초안입니다. 사진과 내용을 확인한 뒤 적용하세요.',
  EXISTING_CAPTION: '이미 입력된 자막이 있습니다.',
  INVALID_CAPTION: `자막이 비었거나 ${CAPTION_MAX_CHARS}자를 넘습니다.`,
  FORBIDDEN_PHRASE: '우위·확정 표현 또는 확인되지 않은 문구가 포함되어 적용할 수 없습니다.',
};

const LABEL_MESSAGE: Record<ApplyLabelError, string> = {
  NO_DRAFT: '적용할 초안이 없습니다.',
  DRAFT_STALE: '초안을 만든 뒤 사진이 바뀌어 적용할 수 없습니다. 다시 생성하세요.',
  NO_LABEL: 'AI 가 제안한 공간 라벨이 없습니다.',
  EXISTING_LABEL: '이미 정한 공간 라벨이 있습니다.',
};

export const PhotosTab: React.FC<TabProps & { projectId: string; setMsg: (m: string) => void; save: () => Promise<Project | null> }> = ({ project, update, mutate, projectId, setMsg, save }) => {
  const input = useRef<HTMLInputElement>(null);
  const latest = useRef(project);
  latest.current = project;
  const [ai, setAi] = useState<PublicAiSettings | null>(null);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [editing, setEditing] = useState<Record<string, boolean>>({});
  const [consent, setConsent] = useState<{ label: string; destination: string; notice: string; resolve: (ok: boolean) => void } | null>(null);
  const [batch, setBatch] = useState<BatchItem[]>([]);
  // 사진을 크게 보는 창에 띄운 사진 (photoId)
  const [viewId, setViewId] = useState<string | null>(null);
  const photos = [...project.photos].sort((a, b) => a.order - b.order);

  useEffect(() => {
    api.getAiSettings().then(setAi).catch(() => setAi(null));
  }, []);

  const set = (next: Photo[]) => update('photos', next.map((p, i) => ({ ...p, order: i + 1 })));
  const patch = (id: string, fn: (p: Photo) => Photo) => mutate((p) => ({ ...p, photos: p.photos.map((x) => (x.photoId === id ? fn(x) : x)) }));

  const upload = async (files: FileList | null) => {
    if (!files) return;
    let next = photos;
    for (const f of Array.from(files)) {
      if (next.length >= 10) {
        setMsg('사진은 최대 10장입니다.');
        break;
      }
      if (!/\.(jpe?g|png)$/i.test(f.name)) {
        setMsg(`JPG/PNG 만 가능합니다: ${f.name}`);
        continue;
      }
      try {
        const r = await api.uploadPhoto(projectId, f);
        if (next.some((p) => p.photoId === r.photoId)) {
          setMsg(`이미 추가된 사진입니다: ${f.name}`);
          continue;
        }
        next = [
          ...next,
          {
            photoId: r.photoId, src: r.src, spaceLabel: '기타 실내', order: next.length + 1, useInVideo: true,
            isActualPhotoOfListing: false, generativeEdited: false, rights: { status: 'UNCONFIRMED', basis: '' },
            privacy: { status: 'PENDING', checked: { faces: false, mail: false, vehiclePlate: false, doorLock: false }, reviewedBy: '' },
            width: r.width, height: r.height, sha256: r.sha256, caption: '', description: '',
            ai: { sendAllowed: false, maskedReviewed: false, captionSource: 'manual' },
          },
        ];
      } catch (e) {
        setMsg(`업로드 실패(${f.name}): ${(e as Error).message}. 프로젝트를 먼저 저장했는지 확인하세요.`);
      }
    }
    set(next);
    if (input.current) input.current.value = '';
  };

  // 같은 photoId 를 유지한 채 이미지를 교체한다. 확인 상태와 AI 설정·초안은 초기화된다 (이미지 버전이 달라지므로).
  const replaceImage = async (photo: Photo, file: File | undefined) => {
    if (!file) return;
    if (!/\.(jpe?g|png)$/i.test(file.name)) return setMsg('JPG/PNG 만 가능합니다.');
    try {
      const r = await api.uploadPhoto(projectId, file);
      patch(photo.photoId, (x) => ({
        ...x, src: r.src, sha256: r.sha256, width: r.width, height: r.height, isActualPhotoOfListing: false,
        rights: { status: 'UNCONFIRMED', basis: '' },
        privacy: { status: 'PENDING', checked: { faces: false, mail: false, vehiclePlate: false, doorLock: false }, reviewedBy: '' },
        ai: { sendAllowed: false, maskedReviewed: false, captionSource: x.ai.captionSource },
      }));
      setMsg('사진을 교체했습니다. 위의 ‘사진 확인’을 다시 체크하세요.');
    } catch (e) {
      setMsg(`교체 실패: ${(e as Error).message}`);
    }
  };

  const uploadMasked = async (photo: Photo, file: File | undefined) => {
    if (!file) return;
    try {
      const r = await api.uploadPhoto(projectId, file);
      patch(photo.photoId, (x) => ({ ...x, ai: { ...x.ai, maskedSrc: r.src, maskedSha256: r.sha256, maskedReviewed: false, draft: undefined } }));
    } catch (e) {
      setMsg(`가린 사본 업로드 실패: ${(e as Error).message}`);
    }
  };

  const move = (i: number, d: number) => {
    const next = [...photos];
    const j = i + d;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    set(next);
  };

  // ---- AI 설명 ----
  const ensureReady = async (): Promise<boolean> => {
    let s: PublicAiSettings;
    try {
      s = await api.getAiSettings();
      setAi(s);
    } catch {
      setMsg('API 서버에 연결할 수 없습니다. 수동 편집은 계속할 수 있습니다.');
      return false;
    }
    if (!s.enabled) return setMsg(ERROR_MESSAGE.AI_DISABLED), false;
    if (!s.keyConfigured) {
      return setMsg('API 키가 설정되지 않았습니다. 설정 > AI 사진 설명에서 API 키를 저장하세요. 수동 편집은 계속할 수 있습니다.'), false;
    }
    if (!s.consentAcknowledged) {
      const cur = s.providers.find((p) => p.id === s.provider);
      const ok = await new Promise<boolean>((resolve) => setConsent({ label: cur?.label ?? s.provider, destination: cur?.destination ?? '', notice: cur?.dataNotice ?? '', resolve }));
      setConsent(null);
      if (!ok) return false;
      setAi(await api.acknowledgeAiConsent(s.provider));
    }
    return true;
  };

  /** 1장 = 요청 1건. 요청 당시의 photoId·이미지 버전에 연결하고, 응답 전에 사진이 바뀌었으면 결과를 적용하지 않는다. */
  const generateOne = async (photoId: string): Promise<void> => {
    const photo = latest.current.photos.find((p) => p.photoId === photoId);
    if (!photo) throw new Error('사진을 찾을 수 없습니다');
    const e = aiSendEligibility(photo);
    if (!e.ok) {
      setRuns((r) => ({ ...r, [photoId]: { state: 'error', message: e.reason } }));
      throw new Error(e.reason);
    }
    setRuns((r) => ({ ...r, [photoId]: { state: 'running' } }));
    try {
      const res = await api.generateCaption(projectId, photoId, imageVersionOf(photo));
      let applied = false as boolean;
      if (res.ok) {
        mutate((p) => {
          const r = applyDraftResult(p, res.request, res.draft);
          applied = r.applied;
          return r.project;
        });
      }
      if (!applied) {
        const message = '응답을 기다리는 동안 사진이 바뀌어 결과를 적용하지 않았습니다. 다시 생성하세요.';
        setRuns((r) => ({ ...r, [photoId]: { state: 'discarded', message } }));
        throw new Error(message);
      }
      setRuns((r) => {
        const { [photoId]: _x, ...rest } = r;
        return rest;
      });
      setEditing((x) => ({ ...x, [photoId]: false }));
    } catch (err) {
      const message = err instanceof ApiError ? err.message : (err as Error).message;
      setRuns((r) => (r[photoId]?.state === 'discarded' ? r : { ...r, [photoId]: { state: 'error', message } }));
      throw err;
    }
  };

  const generate = async (photo: Photo) => {
    if (photo.ai.draft?.edited && !window.confirm('직접 편집한 초안이 있습니다. 새로 생성하면 이 초안이 대체됩니다. 계속할까요?')) return;
    if (!(await ensureReady()) || !(await save())) return;
    try {
      await generateOne(photo.photoId);
    } catch {
      /* 오류는 사진별로 표시된다 */
    }
  };

  const batchGenerate = async (retryOnly = false) => {
    const { ids, skipped } = selectBatchTargets(latest.current.photos, 10);
    const target = retryOnly ? failedIds(batch) : ids;
    if (!target.length) {
      if (!skipped.length) return setMsg('분석할 사진이 없습니다. 모든 사진에 이미 초안이 있거나 자막·설명과 공간 라벨이 정해져 있습니다.');
      const why = new Map<string, number>();
      for (const s of skipped) why.set(s.reason, (why.get(s.reason) ?? 0) + 1);
      return setMsg(
        `분석할 수 있는 사진이 없습니다. 외부 전송 조건을 충족한 사진만 AI 에 보낼 수 있습니다 — ${[...why].map(([r, n]) => `${n}장: ${r}`).join(' / ')}. ‘사진 확인’을 체크한 뒤 ‘검토 끝난 사진 전송 허용’을 누르세요.`,
      );
    }
    if (!(await ensureReady()) || !(await save())) return;
    const items = await runBatch(target, generateOne, { concurrency: 2, max: 10, onUpdate: setBatch });
    setBatch(items);
    const failed = failedIds(items).length;
    const skippedNote = !retryOnly && skipped.length ? ` (전송 조건 미충족 ${skipped.length}장은 제외)` : '';
    setMsg(failed ? `일괄 생성 완료: ${items.length - failed}장 성공, ${failed}장 실패 (실패한 사진만 다시 시도할 수 있습니다)${skippedNote}` : `일괄 생성 완료: ${items.length}장${skippedNote}`);
  };

  /** 개인정보 검토(4개 항목)를 이미 마친 사진만 외부 전송 허용으로 바꾼다. 검토 자체를 대신하지는 않는다. */
  const allowReviewedPhotos = () => {
    const ready = latest.current.photos.filter((p) => !p.ai.sendAllowed && p.privacy.status === 'CLEARED' && p.privacy.checked.faces && p.privacy.checked.mail && p.privacy.checked.vehiclePlate && p.privacy.checked.doorLock);
    if (!ready.length) return setMsg('전송 허용으로 바꿀 사진이 없습니다. 먼저 위의 ‘사진 확인’을 체크하세요.');
    if (!window.confirm(`개인정보 검토(얼굴·우편물·차량번호·도어락)를 마친 사진 ${ready.length}장을 AI 공급자 전송 허용으로 바꿉니다. 전송되는 것은 메타데이터를 제거한 사본이며, 허용은 사진별로 다시 끌 수 있습니다. 계속할까요?`)) return;
    const ids = new Set(ready.map((p) => p.photoId));
    mutate((p) => ({ ...p, photos: p.photos.map((x) => (ids.has(x.photoId) ? { ...x, ai: { ...x.ai, sendAllowed: true } } : x)) }));
    setMsg(`${ready.length}장을 전송 허용으로 바꿨습니다.`);
  };

  const applyCaption = (photo: Photo) => {
    // ‘자막에 적용’을 직접 누르는 것이 확인이다. ‘확인 필요’ 초안은 화면에 주의만 표시한다
    const opts = { reviewConfirmed: true };
    let r = applyDraftToCaption(latest.current, photo.photoId, opts);
    let overwrite = false;
    if (r.error === 'EXISTING_CAPTION') {
      if (!window.confirm('이미 입력한 자막이 있습니다. AI 초안으로 바꿀까요?')) return;
      overwrite = true;
      r = applyDraftToCaption(latest.current, photo.photoId, { ...opts, overwriteExisting: true });
    }
    if (r.error) return setMsg(`${APPLY_MESSAGE[r.error]}${r.detail ? ` (${r.detail})` : ''}`);
    mutate((p) => applyDraftToCaption(p, photo.photoId, { ...opts, overwriteExisting: overwrite }).project);
    setMsg('자막에 적용했습니다. 자막이 바뀌었으므로 기존 승인은 무효가 되며 다시 검토·승인해야 합니다.');
  };

  const applyLabel = (photo: Photo) => {
    let r = applyDraftLabel(latest.current, photo.photoId);
    let overwrite = false;
    if (r.error === 'EXISTING_LABEL') {
      if (!window.confirm('이미 정한 공간 라벨이 있습니다. AI 제안 라벨로 바꿀까요?')) return;
      overwrite = true;
      r = applyDraftLabel(latest.current, photo.photoId, { overwriteExisting: true });
    }
    if (r.error) return setMsg(LABEL_MESSAGE[r.error]);
    mutate((p) => applyDraftLabel(p, photo.photoId, { overwriteExisting: overwrite }).project);
    setMsg('공간 라벨을 적용했습니다.');
  };

  const applyAll = () => {
    const { summary } = applyAllDrafts(latest.current);
    if (!summary.labels && !summary.captions) {
      return setMsg(`적용할 초안이 없습니다.${summary.needsReview ? ` 확인 필요 ${summary.needsReview}장은 사진별로 검토하세요.` : ''}${summary.existing ? ` 직접 쓴 자막이 있는 ${summary.existing}장은 덮어쓰지 않았습니다.` : ''}`);
    }
    mutate((p) => applyAllDrafts(p).project);
    setMsg(`공간 ${summary.labels}장 · 자막 ${summary.captions}장 적용${summary.needsReview ? `, 확인 필요 ${summary.needsReview}장은 사진별로 검토하세요` : ''}${summary.existing ? ` (직접 쓴 자막 ${summary.existing}장은 유지)` : ''}`);
  };

  /** ‘확인 필요’ 초안까지 사용자가 사유를 읽고 적용하겠다고 확인한 경우에만 한꺼번에 적용한다 */
  const applyAllIncludingReview = () => {
    const pending = latest.current.photos.filter((p) => p.ai.draft?.needsReview && p.ai.draft.imageVersion === imageVersionOf(p));
    if (!pending.length) return setMsg('확인 필요 초안이 없습니다.');
    const reasons = [...new Set(pending.map((p) => p.ai.draft!.reviewReason).filter((r): r is string => !!r))].slice(0, 4);
    if (
      !window.confirm(
        `‘확인 필요’ 초안 ${pending.length}장을 검토했다고 보고 자막·공간에 적용합니다.\n\n${reasons.length ? `AI 가 밝힌 확인 사유:\n- ${reasons.join('\n- ')}\n\n` : ''}사진과 대조해 틀린 내용이 없는지 확인했나요? 금지 표현이나 미확인 정보(옵션·면적·방향 등)가 있으면 게시 검증에서 차단됩니다. 직접 쓴 자막은 덮어쓰지 않습니다.`,
      )
    )
      return;
    const { summary } = applyAllDrafts(latest.current, { includeNeedsReview: true });
    mutate((p) => applyAllDrafts(p, { includeNeedsReview: true }).project);
    setMsg(`확인 필요 초안을 포함해 공간 ${summary.labels}장 · 자막 ${summary.captions}장 적용${summary.failed ? `, 금지 표현 등으로 적용하지 못한 ${summary.failed}장은 사진별로 확인하세요` : ''}${summary.existing ? ` (직접 쓴 자막 ${summary.existing}장은 유지)` : ''}`);
  };

  const aiReady = !!ai?.enabled;
  const viewIndex = viewId ? photos.findIndex((p) => p.photoId === viewId) : -1;
  const viewPhoto = viewIndex >= 0 ? photos[viewIndex] : undefined;
  const stepView = (d: number) => {
    if (viewIndex < 0 || !photos.length) return;
    setViewId(photos[(viewIndex + d + photos.length) % photos.length].photoId);
  };
  const batchBusy = batch.some((b) => b.status === 'running' || b.status === 'pending');
  const hasDrafts = photos.some((p) => p.ai.draft);

  return (
    <>
      <Dialog open={viewPhoto !== undefined} onOpenChange={(o) => !o && setViewId(null)}>
        <DialogContent
          className="flex max-h-[95dvh] flex-col gap-3 sm:max-w-5xl"
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft') stepView(-1);
            if (e.key === 'ArrowRight') stepView(1);
          }}
        >
          {viewPhoto ? (
            <>
              <DialogHeader>
                <DialogTitle>
                  {viewIndex + 1} / {photos.length} · {viewPhoto.spaceLabel}
                  {viewIndex === 0 ? ' (대표 사진)' : ''}
                </DialogTitle>
                <DialogDescription>
                  {viewPhoto.photoId} · {viewPhoto.width && viewPhoto.height ? `${viewPhoto.width}×${viewPhoto.height}px` : '크기 정보 없음'}
                  {viewPhoto.caption ? ` · 자막: ${viewPhoto.caption}` : ''} · 좌우 방향키로 넘기고 Esc 로 닫습니다
                </DialogDescription>
              </DialogHeader>
              <div className="relative flex min-h-0 flex-1 items-center justify-center rounded-md bg-neutral-950">
                <img src={photoUrl(viewPhoto.src)} alt={`${viewPhoto.spaceLabel} 원본 크기 미리보기`} className="max-h-[75dvh] max-w-full object-contain" data-testid="photo-lightbox-image" />
                {photos.length > 1 ? (
                  <>
                    <Button type="button" size="icon" variant="secondary" className="absolute left-2 top-1/2 -translate-y-1/2 opacity-90" onClick={() => stepView(-1)} aria-label="이전 사진">
                      <ChevronLeftIcon />
                    </Button>
                    <Button type="button" size="icon" variant="secondary" className="absolute right-2 top-1/2 -translate-y-1/2 opacity-90" onClick={() => stepView(1)} aria-label="다음 사진">
                      <ChevronRightIcon />
                    </Button>
                  </>
                ) : null}
              </div>
            </>
          ) : null}
        </DialogContent>
      </Dialog>

      <Dialog open={consent !== null} onOpenChange={(o) => !o && consent?.resolve(false)}>
        <DialogContent className="sm:max-w-xl">
          {consent ? (
            <>
              <DialogHeader>
                <DialogTitle>사진을 외부 AI 공급자({consent.label})로 전송합니다</DialogTitle>
                <DialogDescription>처음 한 번 확인이 필요합니다. 공급자를 바꾸면 다시 확인합니다.</DialogDescription>
              </DialogHeader>
              <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed">
                <li>전송처: <code>{consent.destination}</code></li>
                <li>전송 대상: 개인정보 검토가 끝나고 <strong>외부 전송을 허용한 사진</strong>만, 한 번에 1장씩.</li>
                <li>전송 내용: 메타데이터(EXIF 위치정보 등)를 제거하고 크기를 줄인 <strong>사본</strong>과, 사용자가 고른 공간 라벨(예: 거실), 그리고 매물 메모에서 가져와 체크해 둔 해당 공간 관련 사실(예: ‘욕실 3개’). 원본 파일은 변경하지 않습니다.</li>
                <li>전송하지 않는 것: 상세 주소, 연락처, 매물 전체 데이터, 비교 매물 데이터. 웹 검색·도구는 사용하지 않습니다.</li>
                <li><strong>데이터 취급:</strong> {consent.notice}</li>
                <li>미리보기와 MP4 렌더 과정에서는 AI 를 호출하지 않습니다.</li>
              </ul>
              <p className="note">얼굴·우편물·차량번호·도어락 정보가 보이는 사진은 가린 사본을 사용하세요. 공급자를 바꾸면 다시 확인합니다.</p>
              <DialogFooter>
                <Button variant="outline" onClick={() => consent.resolve(false)}>취소</Button>
                <Button onClick={() => consent.resolve(true)}>확인하고 계속</Button>
              </DialogFooter>
            </>
          ) : null}
        </DialogContent>
      </Dialog>

      <Section title={`사진 (${photos.length}/10)`} note="해당 매물(호실)의 실제 사진만 사용하세요. 다른 호실 사진, 구조·전망을 바꾸는 생성형 보정 사진은 사용할 수 없습니다. 사진 확인은 아래 안내문에서 한 번만 체크합니다. 사진은 서버에 로그인한 내 계정의 매물로만 저장되며, 다른 사용자는 볼 수 없습니다.">
        <Input ref={input} type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" multiple aria-label="사진 파일 선택" onChange={(e) => upload(e.target.files)} disabled={photos.length >= 10} />
        <PhotoAttestation project={project} mutate={mutate} />
        {ai && ai.enabled && !ai.keyConfigured ? (
          <Alert variant="warning" className="my-3">
            <AlertDescription>
              <p>선택한 AI 공급자의 API 키가 저장되어 있지 않습니다. 설정 &gt; AI 사진 설명에서 API 키를 저장하세요. 수동 편집은 계속할 수 있습니다.</p>
              <Button size="sm" variant="outline" asChild><a href={href(paths.settings)}>설정에서 API 키 저장</a></Button>
            </AlertDescription>
          </Alert>
        ) : null}
        <div className="row">
          <Button variant="outline" disabled={!aiReady || batchBusy} onClick={() => batchGenerate(false)} title={aiReady ? '' : '설정에서 AI 사진 설명을 켜세요'}>
            사진 AI 분석 (공간·자막 초안 일괄 생성)
          </Button>
          {failedIds(batch).length > 0 && !batchBusy ? <Button variant="outline" onClick={() => batchGenerate(true)}>실패한 사진만 다시 시도 ({failedIds(batch).length})</Button> : null}
          <Button variant="outline" disabled={!hasDrafts || batchBusy} onClick={applyAll}>AI 초안 일괄 적용</Button>
          {photos.some((p) => p.ai.draft?.needsReview && !p.caption.trim()) ? (
            <Button variant="outline" disabled={batchBusy} onClick={applyAllIncludingReview} title="AI 가 ‘확인 필요’로 표시한 초안의 사유를 확인한 뒤 한꺼번에 적용합니다">확인 필요 초안까지 모두 적용</Button>
          ) : null}
          <Button variant="outline" disabled={batchBusy || !photos.some((p) => !p.ai.sendAllowed)} onClick={allowReviewedPhotos} title="‘사진 확인’을 마친 사진만 대상입니다">검토 끝난 사진 전송 허용</Button>
          {!aiReady ? <span className="note">AI 사진 설명이 꺼져 있습니다 (<a className="text-primary underline underline-offset-4" href={href(paths.settings)}>설정</a>). 수동 편집은 그대로 사용할 수 있습니다.</span> : null}
          {batch.length ? (
            <span className="note">
              진행: {batch.filter((b) => b.status === 'done').length}/{batch.length} 완료 · 실패 {failedIds(batch).length}
            </span>
          ) : null}
        </div>
        <p className="note">
          자막·설명이 없는 사진(또는 공간이 ‘기타 실내’인 사진)을 최대 10장, 동시 2건씩 분석합니다. 사진을 보고 공간(거실/욕실 등)도 제안하며, 공간 라벨은 사용자가 정하지 않은(기타 실내) 사진에만 적용됩니다.
          ‘AI 초안 일괄 적용’은 직접 쓴 자막·정한 공간은 덮어쓰지 않고 ‘확인 필요’ 초안은 적용하지 않습니다.
          외부 전송 준비: ① 위의 ‘사진 확인’ 체크 → ② ‘검토 끝난 사진 전송 허용’ → ③ ‘사진 AI 분석’. 개인정보가 보이는 사진은 ‘영상에 사용’을 해제하거나 가린 사본을 올리세요.
        </p>
        <div className="mt-3 flex flex-col gap-4">
          {photos.map((p, i) => {
            const elig = aiSendEligibility(p);
            const run = runs[p.photoId];
            const d = p.ai.draft;
            const stale = d && d.imageVersion !== imageVersionOf(p);
            return (
              <div key={p.photoId} className="flex flex-col gap-4 rounded-lg border p-4 sm:flex-row">
                <button
                  type="button"
                  onClick={() => setViewId(p.photoId)}
                  className="h-40 w-full shrink-0 cursor-zoom-in overflow-hidden rounded-md bg-neutral-900 focus-visible:ring-2 focus-visible:ring-ring sm:w-44"
                  aria-label={`${i + 1}번 사진(${p.spaceLabel}) 크게 보기`}
                  title="클릭하면 크게 봅니다"
                >
                  <img src={photoUrl(p.src)} alt={p.spaceLabel} className="h-full w-full object-contain" />
                </button>
                <div className="min-w-0 flex-1">
                  <div className="row">
                    <strong>
                      {i + 1}. {p.photoId}
                    </strong>
                    {i === 0 ? <Badge variant="info">대표 사진</Badge> : null}
                    <Button size="sm" variant="outline" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`${i + 1}번 사진 위로`}>▲</Button>
                    <Button size="sm" variant="outline" onClick={() => move(i, 1)} disabled={i === photos.length - 1} aria-label={`${i + 1}번 사진 아래로`}>▼</Button>
                    <Button size="sm" variant="destructive" onClick={() => set(photos.filter((x) => x.photoId !== p.photoId))}>삭제</Button>
                    <label className="flex items-center gap-2 text-sm">
                      사진 교체 <Input className="h-8 w-56 text-xs" type="file" accept=".jpg,.jpeg,.png" onChange={(e) => replaceImage(p, e.target.files?.[0])} />
                    </label>
                  </div>
                  <div className="grid">
                    <Select label="공간 라벨" value={p.spaceLabel} options={SPACE_LABELS.map((s) => [s, s] as [Photo['spaceLabel'], string])} onChange={(v) => v && patch(p.photoId, (x) => ({ ...x, spaceLabel: v }))} />
                    <Field wide label={`자막 (영상에 표시${p.ai.captionSource === 'ai' && p.caption ? ' · AI 작성' : ''})`}>
                      <Input value={p.caption} onChange={(e) => patch(p.photoId, (x) => ({ ...x, caption: e.target.value, ai: { ...x.ai, captionSource: 'manual' } }))} />
                    </Field>
                    <Field wide label="설명 (편집 화면 전용, 직접 작성)">
                      <Input value={p.description} onChange={(e) => patch(p.photoId, (x) => ({ ...x, description: e.target.value }))} />
                    </Field>
                  </div>
                  <div className="row">
                    <Check label="영상에 사용" checked={p.useInVideo} onChange={(v) => patch(p.photoId, (x) => ({ ...x, useInVideo: v }))} />
                    {!p.useInVideo ? <Badge variant="muted">영상에서 제외</Badge> : isPhotoConfirmed(p) ? <Badge variant="success">확인됨</Badge> : <Badge variant="warning">확인 전 (위의 ‘사진 확인’)</Badge>}
                  </div>

                  <div className="my-3 rounded-lg border border-dashed border-primary/40 bg-primary/5 p-3">
                    <strong className="text-sm">AI 사진 설명 (초안)</strong>
                    <div className="row">
                      <Check label="이 사진을 AI 공급자에 전송 허용 (메타데이터 제거한 사본)" checked={p.ai.sendAllowed} onChange={(v) => patch(p.photoId, (x) => ({ ...x, ai: { ...x.ai, sendAllowed: v } }))} />
                      <label className="flex items-center gap-2 text-sm">
                        가린 사본(선택) <Input className="h-8 w-56 text-xs" type="file" accept=".jpg,.jpeg,.png" onChange={(e) => uploadMasked(p, e.target.files?.[0])} />
                      </label>
                      {p.ai.maskedSrc ? (
                        <>
                          <Check label="가린 사본을 검토함" checked={p.ai.maskedReviewed} onChange={(v) => patch(p.photoId, (x) => ({ ...x, ai: { ...x.ai, maskedReviewed: v } }))} />
                          <Button size="sm" variant="outline" onClick={() => patch(p.photoId, (x) => ({ ...x, ai: { ...x.ai, maskedSrc: undefined, maskedSha256: undefined, maskedReviewed: false, draft: undefined } }))}>사본 제거</Button>
                        </>
                      ) : null}
                    </div>
                    {!elig.ok ? <p className="note">전송 불가: {elig.reason}</p> : <p className="note">전송 가능 ({elig.source === 'masked' ? '가린 사본' : '원본에서 만든 처리 사본'})</p>}
                    <div className="row">
                      <Button size="sm" disabled={!aiReady || !elig.ok || run?.state === 'running'} onClick={() => generate(p)} title={aiReady ? '' : '설정에서 AI 사진 설명을 켜세요'}>
                        {run?.state === 'running' ? '생성 중…' : d ? '다시 생성' : 'AI 설명 생성'}
                      </Button>
                      {d ? <Button size="sm" variant="outline" onClick={() => setEditing((x) => ({ ...x, [p.photoId]: !x[p.photoId] }))}>{editing[p.photoId] ? '편집 닫기' : '편집'}</Button> : null}
                      {d ? (
                        <Button size="sm" variant="outline" disabled={!!stale} onClick={() => applyCaption(p)}>자막에 적용</Button>
                      ) : null}
                      {d ? <Button size="sm" variant="destructive" onClick={() => patch(p.photoId, (x) => ({ ...x, ai: { ...x.ai, draft: undefined } }))}>초안 삭제</Button> : null}
                    </div>
                    {run?.message ? <p className="warn-text">{run.message}</p> : null}
                    {d ? (
                      <div className="mt-2 flex flex-col gap-3 rounded-md border bg-background p-3">
                        <Badge variant="secondary" className="self-start">초안 · {d.provider} {d.model}{d.edited ? ' · 편집됨' : ''}</Badge>
                        <div className="flex flex-wrap items-center gap-2 text-sm">
                          {d.spaceLabel ? (
                            <>
                              <Badge variant="info">AI 제안 공간: {d.spaceLabel}</Badge>
                              <Button size="sm" variant="outline" disabled={!!stale || p.spaceLabel === d.spaceLabel} onClick={() => applyLabel(p)}>
                                {p.spaceLabel === d.spaceLabel ? '적용됨' : 'AI 라벨 적용'}
                              </Button>
                            </>
                          ) : (
                            <span className="text-xs text-muted-foreground">AI 가 공간을 제안하지 않았습니다.</span>
                          )}
                        </div>
                        {d.noteFactsUsed?.length ? <p className="note">메모 기재 사용: {d.noteFactsUsed.join(', ')}</p> : null}
                        {stale ? <p className="warn-text">초안을 만든 뒤 사진이 바뀌어 적용할 수 없습니다. 다시 생성하세요.</p> : null}
                        <Field wide label={`자막 초안 (${Array.from(d.caption).length}/${CAPTION_MAX_CHARS}자)`}>
                          <Input readOnly={!editing[p.photoId]} maxLength={CAPTION_MAX_CHARS} value={d.caption} onChange={(e) => mutate((pr) => editDraft(pr, p.photoId, { caption: e.target.value }).project)} />
                        </Field>
                        <Field wide label="설명 초안">
                          <Textarea rows={2} readOnly={!editing[p.photoId]} value={d.description} onChange={(e) => mutate((pr) => editDraft(pr, p.photoId, { description: e.target.value }).project)} />
                        </Field>
                        {d.needsReview ? (
                          <Alert variant="warning">
                            <AlertDescription>
                              <p>주의: {d.reviewReason ?? '모델이 확신하지 못했습니다'}</p>
                              <p className="text-xs">사진과 내용이 맞는지 확인한 뒤 ‘자막에 적용’을 누르세요.</p>
                            </AlertDescription>
                          </Alert>
                        ) : null}
                        <p className="note">AI 초안은 ‘자막에 적용’을 누르기 전까지 영상에 반영되지 않으며, 직접 쓴 자막·설명을 자동으로 덮어쓰지 않습니다.</p>
                      </div>
                    ) : null}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </Section>
    </>
  );
};
