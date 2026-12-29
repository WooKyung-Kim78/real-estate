import React, { useEffect, useRef, useState } from 'react';
import { failedIds, runBatch, type BatchItem } from '../lib/ai/batch';
import { aiSendEligibility, applyDraftResult, applyDraftToCaption, editDraft, imageVersionOf, selectBatchTargets, type ApplyCaptionError } from '../lib/ai/guard';
import { CAPTION_MAX_CHARS, ERROR_MESSAGE } from '../lib/ai/types';
import { photoUrl } from '../lib/media';
import type { Photo, Project } from '../lib/schema';
import { SPACE_LABELS } from '../lib/schema';
import { api, ApiError, type PublicAiSettings } from './api';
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
  REVIEW_REQUIRED: '확인이 필요한 초안입니다. “검토했음”을 체크한 뒤 적용하세요.',
  EXISTING_CAPTION: '이미 입력된 자막이 있습니다.',
  INVALID_CAPTION: `자막이 비었거나 ${CAPTION_MAX_CHARS}자를 넘습니다.`,
  FORBIDDEN_PHRASE: '우위·확정 표현 또는 확인되지 않은 문구가 포함되어 적용할 수 없습니다.',
};

export const PhotosTab: React.FC<TabProps & { projectId: string; setMsg: (m: string) => void; save: () => Promise<Project | null> }> = ({ project, update, mutate, projectId, setMsg, save }) => {
  const input = useRef<HTMLInputElement>(null);
  const latest = useRef(project);
  latest.current = project;
  const [ai, setAi] = useState<PublicAiSettings | null>(null);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [editing, setEditing] = useState<Record<string, boolean>>({});
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const [consent, setConsent] = useState<{ label: string; destination: string; notice: string; resolve: (ok: boolean) => void } | null>(null);
  const [batch, setBatch] = useState<BatchItem[]>([]);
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
      setMsg('사진을 교체했습니다. 실제 사진 여부·권한·개인정보 검토를 다시 확인하세요.');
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
      setReviewed((x) => ({ ...x, [photoId]: false }));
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
    const ids = retryOnly ? failedIds(batch) : selectBatchTargets(latest.current.photos, 10).ids;
    if (!ids.length) return setMsg('일괄 생성 대상이 없습니다. (자막·설명·초안이 없고 외부 전송이 허용된 사진만 대상입니다)');
    if (!(await ensureReady()) || !(await save())) return;
    const items = await runBatch(ids, generateOne, { concurrency: 2, max: 10, onUpdate: setBatch });
    setBatch(items);
    const failed = failedIds(items).length;
    setMsg(failed ? `일괄 생성 완료: ${items.length - failed}장 성공, ${failed}장 실패 (실패한 사진만 다시 시도할 수 있습니다)` : `일괄 생성 완료: ${items.length}장`);
  };

  const applyCaption = (photo: Photo) => {
    const opts = { reviewConfirmed: !!reviewed[photo.photoId] };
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

  const aiReady = !!ai?.enabled;
  const batchBusy = batch.some((b) => b.status === 'running' || b.status === 'pending');

  return (
    <>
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
                <li>전송 내용: 메타데이터(EXIF 위치정보 등)를 제거하고 크기를 줄인 <strong>사본</strong>과, 사용자가 고른 공간 라벨(예: 거실). 원본 파일은 변경하지 않습니다.</li>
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

      <Section title={`사진 (${photos.length}/10)`} note="해당 매물(호실)의 실제 사진만 사용하세요. 다른 호실 사진, 구조·전망을 바꾸는 생성형 보정 사진은 사용할 수 없습니다. 얼굴·우편물·차량번호·도어락 노출을 직접 확인하세요. 사진은 서버에 로그인한 내 계정의 매물로만 저장되며, 다른 사용자는 볼 수 없습니다.">
        <Input ref={input} type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" multiple aria-label="사진 파일 선택" onChange={(e) => upload(e.target.files)} disabled={photos.length >= 10} />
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
            설명 없는 사진 일괄 생성 (최대 10장 · 동시 2건)
          </Button>
          {failedIds(batch).length > 0 && !batchBusy ? <Button variant="outline" onClick={() => batchGenerate(true)}>실패한 사진만 다시 시도 ({failedIds(batch).length})</Button> : null}
          {!aiReady ? <span className="note">AI 사진 설명이 꺼져 있습니다 (<a className="text-primary underline underline-offset-4" href={href(paths.settings)}>설정</a>). 수동 편집은 그대로 사용할 수 있습니다.</span> : null}
          {batch.length ? (
            <span className="note">
              진행: {batch.filter((b) => b.status === 'done').length}/{batch.length} 완료 · 실패 {failedIds(batch).length}
            </span>
          ) : null}
        </div>
        <div className="mt-3 flex flex-col gap-4">
          {photos.map((p, i) => {
            const elig = aiSendEligibility(p);
            const run = runs[p.photoId];
            const d = p.ai.draft;
            const stale = d && d.imageVersion !== imageVersionOf(p);
            return (
              <div key={p.photoId} className="flex flex-col gap-4 rounded-lg border p-4 sm:flex-row">
                <img src={photoUrl(p.src)} alt={p.spaceLabel} className="h-40 w-full shrink-0 rounded-md bg-neutral-900 object-contain sm:w-44" />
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
                    <Check label="이 매물(호실)의 실제 사진" checked={p.isActualPhotoOfListing} onChange={(v) => patch(p.photoId, (x) => ({ ...x, isActualPhotoOfListing: v }))} />
                    <Check label="생성형 보정(구조·전망 변경) 있음" checked={p.generativeEdited} onChange={(v) => patch(p.photoId, (x) => ({ ...x, generativeEdited: v }))} />
                  </div>
                  <div className="grid">
                    <Select
                      label="사용 권한"
                      value={p.rights.status}
                      options={[['UNCONFIRMED', '미확인'], ['CONFIRMED', '확인됨']]}
                      onChange={(v) => v && patch(p.photoId, (x) => ({ ...x, rights: { ...x.rights, status: v } }))}
                    />
                    <Field wide label="권한 근거">
                      <Input value={p.rights.basis} onChange={(e) => patch(p.photoId, (x) => ({ ...x, rights: { ...x.rights, basis: e.target.value } }))} />
                    </Field>
                    <Select
                      label="개인정보 검토"
                      value={p.privacy.status}
                      options={[['PENDING', '검토 전'], ['CLEARED', '노출 없음'], ['ISSUES_FOUND', '노출 있음']]}
                      onChange={(v) => v && patch(p.photoId, (x) => ({ ...x, privacy: { ...x.privacy, status: v } }))}
                    />
                  </div>
                  <div className="row">
                    {(
                      [['faces', '얼굴'], ['mail', '우편물'], ['vehiclePlate', '차량번호'], ['doorLock', '도어락']] as const
                    ).map(([k, label]) => (
                      <Check key={k} label={`${label} 검토함`} checked={p.privacy.checked[k]} onChange={(v) => patch(p.photoId, (x) => ({ ...x, privacy: { ...x.privacy, checked: { ...x.privacy.checked, [k]: v } } }))} />
                    ))}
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
                              <p>확인 필요: {d.reviewReason ?? '모델이 확신하지 못했습니다'}</p>
                              <Check label="사진과 대조해 검토했음 (적용하려면 체크)" checked={!!reviewed[p.photoId]} onChange={(v) => setReviewed((x) => ({ ...x, [p.photoId]: v }))} />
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
