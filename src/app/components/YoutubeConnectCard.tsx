import * as React from 'react';
import { toast } from 'sonner';
import { CopyIcon, Loader2Icon, UnlinkIcon, VideoIcon } from 'lucide-react';
import type { YoutubeStatus } from '../../lib/app-types';
import { api } from '../api';
import { errorMessage, formatDateTime } from '../lib/messages';
import { Alert, AlertDescription, AlertTitle } from './ui/alert';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './ui/alert-dialog';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './ui/card';
import { Input } from './ui/input';
import { Label } from './ui/label';
import { Skeleton } from './ui/skeleton';

export const YoutubeConnectCard: React.FC = () => {
  const [s, setS] = React.useState<YoutubeStatus | null>(null);
  const [loadError, setLoadError] = React.useState('');
  const [busy, setBusy] = React.useState<'connect' | 'disconnect' | null>(null);
  const [error, setError] = React.useState('');
  const [confirmOpen, setConfirmOpen] = React.useState(false);

  const load = React.useCallback(() => {
    api
      .youtubeStatus()
      .then((next) => {
        setS(next);
        setLoadError('');
      })
      .catch((e) => setLoadError(errorMessage(e)));
  }, []);
  React.useEffect(load, [load]);

  const connect = async () => {
    setBusy('connect');
    setError('');
    try {
      const { url } = await api.youtubeConnect();
      window.location.assign(url);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
    }
  };

  const disconnect = async () => {
    setBusy('disconnect');
    setError('');
    try {
      await api.youtubeDisconnect();
      toast.success('YouTube 채널 연결을 해제했습니다');
      setConfirmOpen(false);
      load();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const copyUri = async (uri: string) => {
    try {
      await navigator.clipboard.writeText(uri);
      toast.success('리디렉션 URI를 복사했습니다');
    } catch {
      toast.error('복사하지 못했습니다. 주소를 직접 선택해 복사하세요.');
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <VideoIcon className="size-5" /> YouTube 채널 연결
          {s ? <Badge variant={s.connected ? 'success' : 'muted'}>{s.connected ? '연결됨' : '미연결'}</Badge> : null}
        </CardTitle>
        <CardDescription>승인된 게시용 영상을 내 YouTube 채널에 비공개로 업로드하려면 채널을 연결하세요.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {loadError ? (
          <Alert variant="destructive">
            <AlertTitle>YouTube 연결 상태를 불러오지 못했습니다</AlertTitle>
            <AlertDescription>
              <p>{loadError}</p>
              <Button size="sm" variant="outline" onClick={load}>
                다시 시도
              </Button>
            </AlertDescription>
          </Alert>
        ) : null}
        {!s && !loadError ? <Skeleton className="h-24 w-full" aria-busy="true" aria-label="YouTube 연결 상태를 불러오는 중" /> : null}

        {s && !s.configured ? (
          <Alert variant="warning">
            <AlertTitle>서버에 Google OAuth 설정이 없습니다</AlertTitle>
            <AlertDescription>
              <p>관리자가 서버에 Google OAuth 클라이언트(GOOGLE_CLIENT_ID/SECRET)를 설정해야 합니다. Google Cloud 콘솔의 승인된 리디렉션 URI에는 아래 주소를 등록합니다.</p>
              <div className="flex w-full flex-col gap-1.5 sm:flex-row">
                <Label htmlFor="yt-redirect-uri" className="sr-only">
                  리디렉션 URI
                </Label>
                <Input id="yt-redirect-uri" readOnly value={s.redirectUri} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
                <Button type="button" variant="outline" onClick={() => void copyUri(s.redirectUri)}>
                  <CopyIcon /> 복사
                </Button>
              </div>
            </AlertDescription>
          </Alert>
        ) : null}

        {s && s.configured && s.connected ? (
          <div className="flex flex-col gap-3 rounded-lg border p-4 sm:flex-row sm:items-center sm:justify-between">
            <dl className="text-sm">
              <dt className="text-xs text-muted-foreground">연결된 채널</dt>
              <dd className="font-medium">{s.channel?.title ?? '(채널명 없음)'}</dd>
              <dt className="mt-2 text-xs text-muted-foreground">연결일</dt>
              <dd>{formatDateTime(s.connectedAt)}</dd>
            </dl>
            <Button variant="outline" disabled={busy !== null} onClick={() => setConfirmOpen(true)}>
              <UnlinkIcon /> 연결 해제
            </Button>
          </div>
        ) : null}

        {s && s.configured && !s.connected ? (
          <div>
            <Button disabled={busy !== null} onClick={() => void connect()}>
              {busy === 'connect' ? <Loader2Icon className="animate-spin" /> : <VideoIcon />} 내 YouTube 채널 연결
            </Button>
          </div>
        ) : null}

        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}

        {s ? (
          <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-muted-foreground">
            {s.scopeNote ? <li>{s.scopeNote}</li> : null}
            <li>업로드는 항상 비공개로 올라가며, 공개 전환은 YouTube Studio에서 직접 합니다.</li>
            <li>토큰은 서버에 암호화되어 저장되고 화면에는 표시되지 않습니다.</li>
          </ul>
        ) : null}
      </CardContent>

      <AlertDialog open={confirmOpen} onOpenChange={(o) => busy === null && setConfirmOpen(o)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>YouTube 채널 연결을 해제할까요?</AlertDialogTitle>
            <AlertDialogDescription>
              {s?.channel?.title ? `‘${s.channel.title}’ 채널` : '채널'} 연결을 해제하면 이 앱에서 업로드·비공개 전환·삭제를 할 수 없습니다. 이미 올린 영상은 그대로 남으며, 다시 연결할 수 있습니다.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy !== null}>취소</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              disabled={busy !== null}
              onClick={(e) => {
                e.preventDefault();
                void disconnect();
              }}
            >
              {busy === 'disconnect' ? <Loader2Icon className="animate-spin" /> : null} 연결 해제
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
};
