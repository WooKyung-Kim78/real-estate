import React, { useMemo, useState } from 'react';
import { changedVersions, createApproval, VERSION_LABEL } from '../lib/approval';
import { planRender, type ExportMode } from '../lib/exportGuard';
import { attestationState } from '../lib/photoAttestation';
import type { Project } from '../lib/schema';
import { api } from './api';
import { Alert, AlertDescription } from './components/ui/alert';
import { Button } from './components/ui/button';
import { Input } from './components/ui/input';
import { Check, Field, IssueList, Section } from './ui';
import { YoutubePublishSection } from './YoutubePublishSection';
import type { TabProps } from './ListingTab';

const APPROVABLE_WITH = ['NOT_APPROVED', 'APPROVAL_INVALIDATED', 'TEST_DATA', 'APPROVER_MISMATCH'];

export const ApprovalTab: React.FC<TabProps & { projectId: string; save: () => Promise<Project | null> }> = ({ project, replace, projectId, save }) => {
  const [typed, setTyped] = useState('');
  const [note, setNote] = useState('');
  const [ack, setAck] = useState({ facts: false, compare: false, noGuarantee: false });
  const [job, setJob] = useState<{ mode: ExportMode; status: string; progress: number; file?: string; error?: string } | null>(null);
  const [blocked, setBlocked] = useState<string | null>(null);
  const plan = useMemo(() => planRender(project, 'publish', { now: new Date() }), [project]);
  const photoState = useMemo(() => attestationState(project), [project]);
  const { blockingErrors, warnings } = plan.validation;
  const l = project.listing;
  const canApprove = blockingErrors.every((e) => APPROVABLE_WITH.includes(e.code)) && typed.trim() === project.office.brokerName.trim() && !!typed.trim() && Object.values(ack).every(Boolean);
  const changed = changedVersions(project);
  const closed = l.status === 'CONTRACT_COMPLETED' || l.status === 'REQUEST_WITHDRAWN';

  const render = async (mode: ExportMode) => {
    setBlocked(null);
    const saved = await save();
    if (!saved) return;
    try {
      const { jobId } = await api.startRender(projectId, mode);
      setJob({ mode, status: 'running', progress: 0 });
      let failures = 0;
      for (;;) {
        await new Promise((r) => setTimeout(r, 1000));
        try {
          const j = await api.job(jobId);
          failures = 0;
          setJob({ mode, ...j });
          if (j.status !== 'running' && j.status !== 'queued') break;
        } catch (e) {
          // 렌더 중 일시적인 연결 실패는 재시도한다
          if (++failures >= 10) throw e;
        }
      }
    } catch (e) {
      const body = (e as { body?: { blockingErrors?: { code: string; message: string }[] } }).body;
      setBlocked(`${(e as Error).message}${body?.blockingErrors ? '\n' + body.blockingErrors.map((b) => `- [${b.code}] ${b.message}`).join('\n') : ''}`);
      setJob(null);
    }
  };

  return (
    <>
      {closed ? (
        <Alert variant="destructive" className="mt-4">
          <AlertDescription>
            이 매물은 {l.status === 'CONTRACT_COMPLETED' ? '계약이 완료' : '중개의뢰가 철회'}되었습니다. 게시용 내보내기는 차단됩니다. <strong>이미 게시한 영상·설명란이 있다면 담당자가 수정 또는 삭제 여부를 확인하세요.</strong>
          </AlertDescription>
        </Alert>
      ) : null}

      <Section title="게시 전 검증" note="이 검증은 적법성이나 적정 가격을 보증하지 않습니다. 확인하지 못한 예외는 ‘수동 검토 필요’로 표시되며 담당 개업공인중개사가 직접 확인해야 합니다.">
        {!blockingErrors.length ? <p className="ok-text">차단 사유가 없습니다.</p> : null}
        <IssueList title="차단 사유" issues={blockingErrors} kind="error" />
        <IssueList title="경고·수동 검토" issues={warnings} kind="warn" />
      </Section>

      <Section title="담당 개업공인중개사 최종 승인" note="승인은 현재 매물 정보·사진·비교 자료·조건의 버전에 대해서만 유효합니다. 가격·사진·거래 상태·비교 자료·조건이 바뀌면 자동으로 무효가 됩니다. (승인자 확인은 성명 입력으로 갈음하며 본인 확인은 사람이 해야 합니다.)">
        {project.approval ? (
          <p className={changed.length ? 'warn-text' : 'ok-text'}>
            승인 기록: {project.approval.approvedBy} · {project.approval.approvedAt} {changed.length ? `— 변경됨(${changed.map((k) => VERSION_LABEL[k]).join(', ')}): 무효` : '— 유효'}
          </p>
        ) : (
          <p className="warn-text">승인 전입니다. 승인 전에는 ‘검토용 · 게시 금지’ 워터마크가 있는 미리보기만 만들 수 있습니다.</p>
        )}
        {l.isTestData ? <p className="note">테스트 데이터는 승인해도 항상 ‘테스트용 · 게시 금지’가 유지됩니다.</p> : null}
        <div className="checks">
          <Check label="매물 정보와 중개사무소 정보가 사실과 같음을 확인했습니다" checked={ack.facts} onChange={(v) => setAck({ ...ack, facts: v })} />
          <p className={photoState.checked ? 'ok-text' : 'warn-text'}>
            {photoState.checked ? `사진 확인 완료 (${photoState.confirmed}/${photoState.total}장, 사진 탭에서 한 번에 확인)` : '사진 확인이 끝나지 않았습니다. 사진 탭 위쪽의 ‘사진 확인’을 체크하세요.'}
          </p>
          <Check label="비교 자료의 출처·권한·조건을 확인했으며 우위 표현을 쓰지 않습니다" checked={ack.compare} onChange={(v) => setAck({ ...ack, compare: v })} />
          <Check label="이 앱이 적법성이나 적정 가격을 보증하지 않음을 이해합니다" checked={ack.noGuarantee} onChange={(v) => setAck({ ...ack, noGuarantee: v })} />
        </div>
        <div className="row">
          <Field label={`승인자 성명 (개업공인중개사 ${project.office.brokerName || '(미입력)'} 와 일치)`}>
            <Input value={typed} onChange={(e) => setTyped(e.target.value)} />
          </Field>
          <Field label="메모(선택)">
            <Input value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
        </div>
        <div className="row">
          <Button disabled={!canApprove} onClick={() => replace({ ...project, approval: createApproval({ ...project, approval: undefined }, typed.trim(), note) })}>승인</Button>
          {project.approval ? <Button variant="destructive" onClick={() => replace({ ...project, approval: undefined })}>승인 취소</Button> : null}
        </div>
        {!canApprove && blockingErrors.some((e) => !APPROVABLE_WITH.includes(e.code)) ? <p className="note">승인 외의 차단 사유를 먼저 해결해야 승인할 수 있습니다.</p> : null}
      </Section>

      <Section title="MP4 내보내기 (1080×1920 · 30fps · H.264 · 배경 음악·아나운서 음성 선택 가능)">
        <div className="row">
          <Button variant="outline" onClick={() => render('review')}>검토용 MP4 (워터마크 포함)</Button>
          <Button disabled={!plan.allowed} onClick={() => render('publish')} title={plan.allowed ? '' : '차단 사유가 있어 게시용으로 내보낼 수 없습니다'}>게시용 MP4 내보내기</Button>
          <span className="note">예상 길이 {plan.storyboard.seconds.toFixed(1)}초</span>
        </div>
        {plan.storyboard.warnings.map((w) => <p key={w} className="warn-text">{w}</p>)}
        {blocked ? <Alert variant="destructive" className="my-3"><AlertDescription><pre className="font-sans text-sm whitespace-pre-wrap">{blocked}</pre></AlertDescription></Alert> : null}
        {job ? (
          <div className="my-3 flex flex-col gap-2 text-sm" role="status">
            <p>
              {job.mode === 'publish' ? '게시용' : '검토용'} 렌더: {job.status === 'queued' ? '대기 중 (앞선 렌더가 끝나면 시작합니다)' : job.status === 'running' ? `진행 중 ${Math.round(job.progress * 100)}%` : job.status === 'done' ? '완료' : `실패 — ${job.error}`}{' '}
              {job.file ? <a className="font-medium text-primary underline underline-offset-4" href={api.outputUrl(job.file)} target="_blank" rel="noopener noreferrer">{job.file} 열기</a> : null}
            </p>
            {job.status === 'running' ? (
              <div className="h-2 w-full max-w-md overflow-hidden rounded-full bg-muted" aria-hidden>
                <div className="h-full bg-primary transition-all" style={{ width: `${Math.round(job.progress * 100)}%` }} />
              </div>
            ) : null}
          </div>
        ) : null}
      </Section>
      <YoutubePublishSection projectId={projectId} refreshKey={job?.status} />
    </>
  );
};
