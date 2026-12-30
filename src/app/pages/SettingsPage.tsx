import * as React from 'react';
import { toast } from 'sonner';
import { CheckCircle2Icon, CircleAlertIcon, KeyRoundIcon, Loader2Icon, Trash2Icon } from 'lucide-react';
import { ERROR_MESSAGE, type CaptionErrorCode } from '../../lib/ai/types';
import type { CompatSettings, PublicProvider } from '../../lib/app-types';
import { api, type PublicAiSettings } from '../api';
import { ROLE_LABEL, useAuth } from '../auth';
import { ChangePasswordForm } from '../components/ChangePasswordForm';
import { YoutubeConnectCard } from '../components/YoutubeConnectCard';
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '../components/ui/alert-dialog';
import { Badge } from '../components/ui/badge';
import { Button } from '../components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../components/ui/card';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../components/ui/select';
import { Separator } from '../components/ui/separator';
import { Skeleton } from '../components/ui/skeleton';
import { Switch } from '../components/ui/switch';
import { errorMessage, formatDateTime } from '../lib/messages';

const NETWORK_LABEL = { direct: '직접 연결', proxy: '고정 프록시 (AI_PROXY_URL)', pac: 'PAC 프록시 (AI_PAC_URL)' } as const;

const NETWORK_EXTRA =
  ' 사내망이면 서버 운영자가 AI_PAC_URL(PAC 주소) 또는 AI_PROXY_URL 을 설정하고, 사내 인증서 오류(SELF_SIGNED_CERT_IN_CHAIN 등)이면 --use-system-ca 옵션(npm run dev)으로 서버를 시작했는지 확인해야 합니다.';

/** 연결 테스트 오류 코드별 안내 */
const errorHelp = (code?: string): string => {
  if (!code) return '';
  const base = (ERROR_MESSAGE as Record<string, string | undefined>)[code as CaptionErrorCode];
  if (code === 'NETWORK') return `${base ?? '네트워크 오류입니다.'}${NETWORK_EXTRA}`;
  if (code === 'PAC_UNSUPPORTED') return 'PAC 가 SOCKS 프록시만 반환해 사용할 수 없습니다. 서버 운영자에게 고정 프록시(AI_PROXY_URL) 설정을 요청하세요.';
  return base ?? '';
};

/** API 키 저장/삭제. 키 원문은 입력칸에만 잠시 있고, 저장하면 비운다. 브라우저 저장소에는 두지 않는다. */
const ApiKeyEditor: React.FC<{ provider: PublicProvider; apply: (s: PublicAiSettings) => void; idPrefix: string }> = ({ provider, apply, idPrefix }) => {
  const [key, setKey] = React.useState('');
  const [busy, setBusy] = React.useState<'save' | 'delete' | null>(null);
  const [error, setError] = React.useState('');
  const [confirmDelete, setConfirmDelete] = React.useState(false);

  React.useEffect(() => {
    setKey('');
    setError('');
  }, [provider.id]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const value = key.trim();
    if (!value || busy) return;
    setBusy('save');
    setError('');
    try {
      apply(await api.setAiKey(provider.id, value));
      setKey('');
      toast.success(`${provider.label} API 키를 저장했습니다`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    setBusy('delete');
    setError('');
    try {
      apply(await api.deleteAiKey(provider.id));
      setKey('');
      toast.success(`${provider.label} API 키를 삭제했습니다`);
      setConfirmDelete(false);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">API 키 ({provider.label})</h3>
        <Badge variant={provider.keyConfigured ? 'success' : 'muted'}>{provider.keyConfigured ? '설정됨' : '미설정'}</Badge>
      </div>
      <form onSubmit={save} className="flex flex-col gap-2 sm:flex-row" noValidate>
        <div className="flex-1">
          <Label htmlFor={`${idPrefix}-key`} className="sr-only">
            {provider.label} API 키
          </Label>
          <Input
            id={`${idPrefix}-key`}
            type="password"
            name={`${idPrefix}-api-key`}
            autoComplete="off"
            spellCheck={false}
            placeholder={provider.keyConfigured ? '새 키를 입력하면 교체됩니다' : 'API 키를 붙여넣으세요'}
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
        </div>
        <Button type="submit" disabled={!key.trim() || busy !== null}>
          {busy === 'save' ? <Loader2Icon className="animate-spin" /> : <KeyRoundIcon />} 키 저장
        </Button>
        <Button type="button" variant="outline" disabled={!provider.keyConfigured || busy !== null} onClick={() => setConfirmDelete(true)}>
          <Trash2Icon /> 키 삭제
        </Button>
      </form>
      <p className="text-xs leading-relaxed text-muted-foreground">키는 서버에 암호화해 보관하며, 저장한 뒤에는 화면 어디에도 다시 표시되지 않습니다. 이 브라우저(localStorage 등)에는 저장하지 않습니다.</p>
      {error ? (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      ) : null}
      <AlertDialog open={confirmDelete} onOpenChange={(o) => !busy && setConfirmDelete(o)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{provider.label} API 키를 삭제할까요?</AlertDialogTitle>
            <AlertDialogDescription>삭제하면 이 공급자의 AI 사진 설명을 쓸 수 없고, 다시 사용하려면 키를 새로 입력해야 합니다.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy !== null}>취소</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              disabled={busy !== null}
              onClick={(e) => {
                e.preventDefault();
                void remove();
              }}
            >
              {busy === 'delete' ? <Loader2Icon className="animate-spin" /> : null} 키 삭제
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

const CompatCard: React.FC<{ s: PublicAiSettings; compat: CompatSettings | null; apply: (s: PublicAiSettings) => void }> = ({ s, compat, apply }) => {
  const [baseUrl, setBaseUrl] = React.useState(compat?.baseUrl ?? '');
  const [label, setLabel] = React.useState(compat?.label ?? '');
  const [jsonMode, setJsonMode] = React.useState<CompatSettings['jsonMode']>(compat?.jsonMode ?? 'json_schema');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const provider = s.providers.find((p) => p.adminOnly);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!baseUrl.trim()) return setError('베이스 URL 을 입력하세요');
    setBusy(true);
    setError('');
    try {
      apply(await api.putCompatSettings({ baseUrl: baseUrl.trim(), label: label.trim(), jsonMode }));
      toast.success('OpenAI 호환 API 설정을 저장했습니다');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          OpenAI 호환 API <Badge variant="info">관리자 전용</Badge>
        </CardTitle>
        <CardDescription>
          OpenAI Chat Completions 형식(<code>POST {'{베이스 URL}'}/chat/completions</code>)을 쓰는 사내·사설 게이트웨이를 추가 공급자로 등록합니다. 조직의 AI 플랫폼으로 개인 사업(부동산 중개) 자료와 매물 사진을 보내는 것이 허용되는지 먼저
          확인하세요.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        <form onSubmit={save} className="flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="compat-base">베이스 URL</Label>
            <Input id="compat-base" type="url" inputMode="url" spellCheck={false} placeholder="https://gateway.example.com/api/v2" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
            <p className="text-xs text-muted-foreground">https 주소만 사용할 수 있습니다. 사진은 이 주소로 전송됩니다.</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="compat-label">표시 이름</Label>
            <Input id="compat-label" placeholder="사내 게이트웨이" value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="compat-json">JSON 모드</Label>
            <Select value={jsonMode} onValueChange={(v) => setJsonMode(v as CompatSettings['jsonMode'])}>
              <SelectTrigger id="compat-json" className="w-full sm:w-80">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="json_schema">json_schema (구조화 출력 사용)</SelectItem>
                <SelectItem value="prompt">prompt (프롬프트로 JSON 요청)</SelectItem>
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">게이트웨이가 response_format 을 거부하면 prompt 를 선택하세요.</p>
          </div>
          {error ? (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          ) : null}
          <div>
            <Button type="submit" disabled={busy}>
              {busy ? <Loader2Icon className="animate-spin" /> : null} 호환 API 설정 저장
            </Button>
          </div>
        </form>
        <Separator />
        {provider ? (
          <ApiKeyEditor provider={provider} apply={apply} idPrefix="compat" />
        ) : (
          <p className="text-sm text-muted-foreground">호환 API 설정을 저장하면 이곳에서 호환 API 키를 입력할 수 있습니다.</p>
        )}
      </CardContent>
    </Card>
  );
};

const AiCard: React.FC<{ s: PublicAiSettings; apply: (s: PublicAiSettings) => void; reload: () => void }> = ({ s, apply, reload }) => {
  const [model, setModel] = React.useState(s.model);
  const [busy, setBusy] = React.useState(false);
  const [testing, setTesting] = React.useState(false);
  const [error, setError] = React.useState('');
  const cur = s.providers.find((p) => p.id === s.provider);
  const c = s.connection;

  React.useEffect(() => setModel(s.model), [s.model]);

  const run = async (fn: () => Promise<PublicAiSettings>) => {
    setBusy(true);
    setError('');
    try {
      apply(await fn());
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setTesting(true);
    setError('');
    try {
      await api.testAiConnection();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      reload();
      setTesting(false);
    }
  };

  const otherKeyed = !s.keyConfigured ? s.providers.filter((p) => p.id !== s.provider && p.keyConfigured) : [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>AI 사진 설명</CardTitle>
        <CardDescription>
          사진별 영상 자막 초안을 AI가 작성합니다. 기본값은 꺼짐이며, 켜더라도 개인정보 검토를 마치고 외부 전송을 허용한 사진만 처리한 사본으로 전송됩니다. 미리보기와 MP4 렌더 과정에서는 AI 를 호출하지 않습니다.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}

        <div className="flex items-center gap-3">
          <Switch id="ai-enabled" checked={s.enabled} disabled={busy} onCheckedChange={(v) => void run(() => api.putAiSettings({ enabled: v }))} />
          <Label htmlFor="ai-enabled">AI 사진 설명 사용</Label>
          <Badge variant={s.enabled ? 'success' : 'muted'}>{s.enabled ? '켜짐' : '꺼짐'}</Badge>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ai-provider">AI 공급자</Label>
            <Select value={s.provider} onValueChange={(v) => void run(() => api.putAiSettings({ provider: v }))} disabled={busy}>
              <SelectTrigger id="ai-provider" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {s.providers.map((p) => (
                  <SelectItem key={p.id} value={p.id}>
                    {p.label}
                    {p.adminOnly ? ' (관리자 전용)' : ''}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">공급자를 바꾸면 모델과 연결 테스트·외부 전송 확인 상태도 다시 확인합니다.</p>
          </div>
          <form
            className="flex flex-col gap-1.5"
            onSubmit={(e) => {
              e.preventDefault();
              if (model.trim() && model.trim() !== s.model) void run(() => api.putAiSettings({ model: model.trim() }));
            }}
          >
            <Label htmlFor="ai-model">모델 ID</Label>
            <div className="flex gap-2">
              <Input id="ai-model" spellCheck={false} value={model} placeholder={cur?.defaultModel} onChange={(e) => setModel(e.target.value)} />
              <Button type="submit" variant="outline" disabled={busy || !model.trim() || model.trim() === s.model}>
                모델 변경
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">모델을 바꾸면 기존 연결 테스트 상태가 초기화됩니다.{cur ? ` 기본 모델: ${cur.defaultModel}` : ''}</p>
          </form>
        </div>

        {cur ? (
          <Alert variant="warning">
            <CircleAlertIcon />
            <AlertTitle>데이터 취급 안내 — {cur.label}</AlertTitle>
            <AlertDescription>
              <p>
                사진 전송처: <code>{cur.destination}</code>
              </p>
              <p>{cur.dataNotice}</p>
            </AlertDescription>
          </Alert>
        ) : null}

        <Separator />
        {cur ? <ApiKeyEditor provider={cur} apply={apply} idPrefix="ai" /> : <p className="text-sm text-muted-foreground">선택할 수 있는 AI 공급자가 없습니다.</p>}
        {otherKeyed.length ? <p className="text-sm text-warning">다른 공급자({otherKeyed.map((p) => p.label).join(', ')})의 키는 저장되어 있습니다. 위의 ‘AI 공급자’ 목록에서 선택하세요.</p> : null}

        <Separator />
        <div className="flex flex-col gap-3">
          <h3 className="text-sm font-semibold">연결 테스트</h3>
          <p className="text-xs text-muted-foreground">매물 사진이 아닌 개인정보 없는 테스트 이미지 1장(도형)으로 인증, 이미지 입력, 구조화된 응답까지 확인합니다.</p>
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" disabled={testing || busy || !s.enabled || !s.keyConfigured} onClick={() => void test()}>
              {testing ? <Loader2Icon className="animate-spin" /> : null} {testing ? '테스트 중…' : '연결 테스트'}
            </Button>
            {!s.enabled ? <span className="text-xs text-muted-foreground">AI 사용을 켜야 테스트할 수 있습니다.</span> : null}
            {s.enabled && !s.keyConfigured ? <span className="text-xs text-warning">선택한 공급자({cur?.label})의 API 키를 먼저 저장하세요.</span> : null}
          </div>
          {c.status === 'untested' ? <p className="text-sm text-muted-foreground">연결 테스트 전입니다.</p> : null}
          {c.status === 'ok' ? (
            <Alert variant="success">
              <CheckCircle2Icon />
              <AlertTitle>연결 성공</AlertTitle>
              <AlertDescription>
                {[c.provider, c.model, c.testedAt ? formatDateTime(c.testedAt) : ''].filter(Boolean).join(' · ')}
              </AlertDescription>
            </Alert>
          ) : null}
          {c.status === 'failed' ? (
            <Alert variant="destructive">
              <CircleAlertIcon />
              <AlertTitle>연결 실패{c.errorCode ? ` [${c.errorCode}]` : ''}</AlertTitle>
              <AlertDescription>
                {c.message ? <p>{c.message}</p> : null}
                {errorHelp(c.errorCode) ? <p>{errorHelp(c.errorCode)}</p> : null}
              </AlertDescription>
            </Alert>
          ) : null}
        </div>

        <Separator />
        <dl className="grid gap-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="font-medium">외부 전송 확인</dt>
            <dd className="mt-1 text-muted-foreground">
              <span className="block">사진 전송 확인: {s.consentAcknowledged ? '확인함' : '아직 — 처음 생성할 때 안내가 표시됩니다'}</span>
              <span className="block">매물 메모 전송 확인: {s.textConsentAcknowledged ? '확인함' : '아직 — 처음 메모를 분석할 때 안내가 표시됩니다'}</span>
              <span className="block">공급자를 바꾸면 다시 확인합니다.</span>
            </dd>
          </div>
          <div>
            <dt className="font-medium">서버 네트워크 경로</dt>
            <dd className="mt-1 text-muted-foreground">{NETWORK_LABEL[s.network]}</dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
};

export const SettingsPage: React.FC = () => {
  const { user, setUser } = useAuth();
  const [s, setS] = React.useState<PublicAiSettings | null>(null);
  const [loadError, setLoadError] = React.useState('');

  const load = React.useCallback(() => {
    api
      .getAiSettings()
      .then((next) => {
        setS(next);
        setLoadError('');
      })
      .catch((e) => setLoadError(errorMessage(e)));
  }, []);
  React.useEffect(load, [load]);

  // Google 인증을 마치고 돌아오면 #/settings?youtube=connected|error&reason=... 로 온다. 결과를 알리고 주소를 정리한다.
  React.useEffect(() => {
    const hash = window.location.hash;
    const q = hash.indexOf('?');
    if (q < 0) return;
    const params = new URLSearchParams(hash.slice(q + 1));
    const result = params.get('youtube');
    if (!result) return;
    if (result === 'connected') toast.success('YouTube 채널을 연결했습니다');
    else toast.error(`YouTube 채널을 연결하지 못했습니다${params.get('reason') ? `: ${params.get('reason')}` : ''}`, { duration: 10000 });
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#/settings`);
  }, []);

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-5">
      <div>
        <h1 className="text-xl font-semibold">설정</h1>
        <p className="text-sm text-muted-foreground">AI 사진 설명과 내 계정을 관리합니다. 설정과 API 키는 로그인한 사용자별로 따로 저장됩니다.</p>
      </div>

      {loadError ? (
        <Alert variant="destructive">
          <AlertTitle>설정을 불러오지 못했습니다</AlertTitle>
          <AlertDescription>
            <p>{loadError}</p>
            <Button size="sm" variant="outline" onClick={load}>
              다시 시도
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}
      {!s && !loadError ? (
        <div className="flex flex-col gap-4" aria-busy="true" aria-label="설정을 불러오는 중">
          <Skeleton className="h-72 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : null}
      {s ? <AiCard s={s} apply={setS} reload={load} /> : null}
      {s && s.compat !== undefined ? <CompatCard key={JSON.stringify(s.compat)} s={s} compat={s.compat} apply={setS} /> : null}

      <YoutubeConnectCard />

      <Card>
        <CardHeader>
          <CardTitle>계정</CardTitle>
          <CardDescription>
            {user.displayName} (@{user.username}) · {ROLE_LABEL[user.role]}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <h3 className="mb-3 text-sm font-semibold">비밀번호 변경</h3>
          <div className="max-w-sm">
            <ChangePasswordForm onChanged={setUser} />
          </div>
        </CardContent>
      </Card>
    </div>
  );
};
