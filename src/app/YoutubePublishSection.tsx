import React, { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { ExternalLinkIcon, EyeOffIcon, Loader2Icon, RefreshCwIcon, Trash2Icon, UploadIcon } from 'lucide-react';
import type { YoutubeProjectState, YoutubeUpload, YoutubeUploadStatus } from '../lib/app-types';
import { api } from './api';
import { Alert, AlertDescription, AlertTitle } from './components/ui/alert';
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './components/ui/alert-dialog';
import { Badge, type BadgeProps } from './components/ui/badge';
import { Button } from './components/ui/button';
import { Input } from './components/ui/input';
import { Skeleton } from './components/ui/skeleton';
import { Textarea } from './components/ui/textarea';
import { errorMessage, formatDateTime } from './lib/messages';
import { href, paths } from './router';
import { Check, Field, Section } from './ui';

const POLL_MS = 2000;

const STATUS_BADGE: Record<YoutubeUploadStatus, { label: string; variant: NonNullable<BadgeProps['variant']> }> = {
  uploading: { label: '업로드 중', variant: 'info' },
  uploaded: { label: '업로드됨(비공개)', variant: 'success' },
  failed: { label: '실패', variant: 'danger' },
  removed: { label: '삭제됨', variant: 'muted' },
};

type Busy = { id: string; action: 'private' | 'remove' } | null;

/** YouTube Shorts 게시: 서버가 판단한 게시 가능 여부·사유를 그대로 보여주고, 비공개 업로드와 사후 관리를 제공한다 */
export const YoutubePublishSection: React.FC<{ projectId: string; refreshKey?: string }> = ({ projectId, refreshKey }) => {
  const [state, setState] = useState<YoutubeProjectState | null>(null);
  const [loadError, setLoadError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [ack, setAck] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [busy, setBusy] = useState<Busy>(null);
  const [removeTarget, setRemoveTarget] = useState<YoutubeUpload | null>(null);
  const [removeError, setRemoveError] = useState('');
  const seq = useRef(0);

  const load = useCallback(
    async (silent = false) => {
      const mine = ++seq.current;
      if (!silent) setRefreshing(true);
      try {
        const next = await api.youtubeProject(projectId);
        if (mine !== seq.current) return;
        setState(next);
        setLoadError('');
      } catch (e) {
        if (mine !== seq.current || silent) return;
        setLoadError(errorMessage(e));
      } finally {
        if (mine === seq.current) setRefreshing(false);
      }
    },
    [projectId],
  );

  useEffect(() => {
    void load();
    return () => {
      seq.current++;
    };
  }, [load, refreshKey]);

  // 업로드 중인 항목이 있는 동안만 2초마다 상태를 확인한다
  const hasUploading = !!state?.uploads.some((u) => u.status === 'uploading');
  useEffect(() => {
    if (!hasUploading) return;
    const timer = setInterval(() => void load(true), POLL_MS);
    return () => clearInterval(timer);
  }, [hasUploading, load]);

  const startUpload = async () => {
    setUploading(true);
    setUploadError('');
    try {
      await api.youtubeUpload(projectId);
      toast.success('비공개 업로드를 시작했습니다');
      setUploadOpen(false);
      setAck(false);
      await load(true);
    } catch (e) {
      setUploadError(errorMessage(e));
    } finally {
      setUploading(false);
    }
  };

  const makePrivate = async (u: YoutubeUpload) => {
    setBusy({ id: u.id, action: 'private' });
    try {
      await api.youtubeMakePrivate(projectId, u.id);
      toast.success('영상을 비공개로 되돌렸습니다');
      await load(true);
    } catch (e) {
      toast.error(`비공개로 되돌리지 못했습니다: ${errorMessage(e)}`, { duration: 8000 });
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!removeTarget) return;
    setBusy({ id: removeTarget.id, action: 'remove' });
    setRemoveError('');
    try {
      await api.youtubeRemove(projectId, removeTarget.id);
      toast.success('YouTube 에서 영상을 삭제했습니다');
      setRemoveTarget(null);
      await load(true);
    } catch (e) {
      setRemoveError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const publishable = state?.publishable;
  const channelTitle = state?.status.channel?.title ?? '(연결된 채널)';

  return (
    <Section title="YouTube Shorts 게시" note="승인·검증을 마친 게시용 MP4 를 내 YouTube 채널에 비공개로 올립니다. 공개 전환은 YouTube Studio 에서 직접 합니다. 이 앱은 YouTube 정책 준수나 광고의 적법성을 보증하지 않으며, 최종 책임은 담당 개업공인중개사에게 있습니다.">
      {loadError ? (
        <Alert variant="destructive" className="my-3">
          <AlertTitle>YouTube 게시 상태를 불러오지 못했습니다</AlertTitle>
          <AlertDescription>
            <p>{loadError}</p>
            <Button size="sm" variant="outline" onClick={() => void load()}>
              다시 시도
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}
      {!state && !loadError ? (
        <div className="flex flex-col gap-3" aria-busy="true" aria-label="YouTube 게시 상태를 불러오는 중">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
      ) : null}

      {state ? (
        <div className="flex flex-col gap-4">
          {state.attention ? (
            <Alert variant="destructive">
              <AlertTitle>게시된 영상 확인이 필요합니다</AlertTitle>
              <AlertDescription>{state.attention}</AlertDescription>
            </Alert>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">연결된 채널:</span>
            {state.status.connected ? <strong>{channelTitle}</strong> : <Badge variant="muted">미연결</Badge>}
            <Button type="button" size="sm" variant="ghost" className="ml-auto" disabled={refreshing} onClick={() => void load()}>
              {refreshing ? <Loader2Icon className="animate-spin" /> : <RefreshCwIcon />} 상태 새로고침
            </Button>
          </div>

          {publishable?.ok ? (
            <div className="flex flex-col gap-3">
              <details className="rounded-md border p-3">
                <summary>업로드할 제목·설명 보기</summary>
                <div className="mt-3 flex flex-col gap-3">
                  <Field label={`제목 (${Array.from(state.copy.title).length}자)`}>
                    <Input readOnly value={state.copy.title} />
                  </Field>
                  <Field
                    label="설명"
                    hint={`${state.copy.descriptionBytes.toLocaleString('ko-KR')} / ${state.copy.descriptionMaxBytes.toLocaleString('ko-KR')} 바이트 · 승인된 같은 데이터로 서버가 만들며 여기서 고칠 수 없습니다.`}
                  >
                    <Textarea readOnly rows={10} className="max-h-[50dvh] overflow-auto" value={state.copy.description} />
                  </Field>
                </div>
              </details>
              <div>
                <Button
                  onClick={() => {
                    setAck(false);
                    setUploadError('');
                    setUploadOpen(true);
                  }}
                  disabled={hasUploading}
                >
                  <UploadIcon /> 비공개로 YouTube에 업로드
                </Button>
              </div>
            </div>
          ) : publishable ? (
            <Alert variant="warning">
              <AlertTitle>지금은 업로드할 수 없습니다</AlertTitle>
              <AlertDescription>
                <ul className="flex flex-col gap-2 text-left">
                  {publishable.blockers.map((b) => (
                    <li key={b.code} className="leading-relaxed">
                      <span>{b.message}</span> <code className="text-[10px]">{b.code}</code>
                      {b.code === 'NOT_CONNECTED' ? (
                        <div>
                          <a className="font-medium text-primary underline underline-offset-4" href={href(paths.settings)}>
                            설정에서 YouTube 채널 연결하기
                          </a>
                        </div>
                      ) : null}
                      {b.code === 'NO_RENDER' || b.code === 'STALE_RENDER' ? <div className="text-xs">위의 ‘게시용 MP4 내보내기’를 먼저 실행한 뒤 ‘상태 새로고침’을 누르세요.</div> : null}
                    </li>
                  ))}
                </ul>
              </AlertDescription>
            </Alert>
          ) : null}

          {state.uploads.length ? (
            <div className="flex flex-col gap-3">
              <h4 className="!my-0">업로드 기록</h4>
              <ul className="flex flex-col gap-3">
                {state.uploads.map((u) => {
                  const badge = STATUS_BADGE[u.status];
                  const rowBusy = busy?.id === u.id;
                  return (
                    <li key={u.id} className="flex flex-col gap-2 rounded-lg border p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={badge.variant}>
                          {u.status === 'uploading' ? <Loader2Icon className="animate-spin" /> : null}
                          {badge.label}
                        </Badge>
                        <span className="min-w-0 flex-1 font-medium break-words">{u.title}</span>
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {formatDateTime(u.createdAt)} · {u.file}
                      </div>
                      {u.stale && u.status !== 'removed' ? (
                        <Alert variant="warning">
                          <AlertDescription>게시 후 매물 정보가 바뀌었습니다. 기존 영상을 수정·삭제할지 담당자가 확인하세요.</AlertDescription>
                        </Alert>
                      ) : null}
                      {u.status === 'failed' && u.error ? (
                        <Alert variant="destructive">
                          <AlertDescription>{u.error}</AlertDescription>
                        </Alert>
                      ) : null}
                      <div className="flex flex-wrap items-center gap-2">
                        {u.watchUrl && u.status !== 'removed' ? (
                          <Button size="sm" variant="outline" asChild>
                            <a href={u.watchUrl} target="_blank" rel="noopener noreferrer">
                              <ExternalLinkIcon /> YouTube 에서 보기
                            </a>
                          </Button>
                        ) : null}
                        {u.status === 'uploaded' ? (
                          <>
                            <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void makePrivate(u)}>
                              {rowBusy && busy?.action === 'private' ? <Loader2Icon className="animate-spin" /> : <EyeOffIcon />} 비공개로 되돌리기
                            </Button>
                            <Button
                              size="sm"
                              variant="destructive"
                              disabled={busy !== null}
                              onClick={() => {
                                setRemoveError('');
                                setRemoveTarget(u);
                              }}
                            >
                              <Trash2Icon /> 영상 삭제
                            </Button>
                          </>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}

      <AlertDialog open={uploadOpen} onOpenChange={(o) => !uploading && setUploadOpen(o)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>비공개로 YouTube에 업로드할까요?</AlertDialogTitle>
            <AlertDialogDescription>
              담당 개업공인중개사가 최종 확인한 이 게시용 영상({publishable?.file ?? '파일명 없음'})을 내 채널 {channelTitle} 에 비공개로 업로드합니다. 공개 전환 전에 영상·제목·설명을 YouTube Studio 에서 다시 확인하세요.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <Check label="확인했습니다" checked={ack} onChange={setAck} disabled={uploading} />
          {uploadError ? (
            <Alert variant="destructive">
              <AlertDescription>{uploadError}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={uploading}>취소</AlertDialogCancel>
            <Button disabled={!ack || uploading} onClick={() => void startUpload()}>
              {uploading ? <Loader2Icon className="animate-spin" /> : <UploadIcon />} 비공개로 업로드
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={removeTarget !== null} onOpenChange={(o) => !o && busy === null && setRemoveTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>YouTube 영상을 삭제할까요?</AlertDialogTitle>
            <AlertDialogDescription>‘{removeTarget?.title}’ 영상을 YouTube 에서 삭제합니다. 삭제하면 되돌릴 수 없습니다.</AlertDialogDescription>
          </AlertDialogHeader>
          {removeError ? (
            <Alert variant="destructive">
              <AlertDescription>{removeError}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy !== null}>취소</AlertDialogCancel>
            <Button variant="destructive" disabled={busy !== null} onClick={() => void remove()}>
              {busy?.action === 'remove' ? <Loader2Icon className="animate-spin" /> : <Trash2Icon />} 영상 삭제
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Section>
  );
};
