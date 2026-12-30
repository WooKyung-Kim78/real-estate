import * as React from 'react';
import { toast } from 'sonner';
import { ArrowLeftIcon, FileTextIcon, Loader2Icon, SparklesIcon } from 'lucide-react';
import { INTAKE_TEXT_MAX } from '../../lib/ai/intake';
import type { PublicAiSettings } from '../../lib/app-types';
import { api, ApiError, type IntakeAnalysis } from '../api';
import { useCreateProject } from '../hooks';
import { errorMessage } from '../lib/messages';
import { cn } from '../lib/utils';
import { href, paths, useRouter } from '../router';
import { Alert, AlertDescription, AlertTitle } from './ui/alert';
import { Badge, type BadgeProps } from './ui/badge';
import { Button } from './ui/button';
import { Checkbox } from './ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog';
import { Label } from './ui/label';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './ui/table';
import { Textarea } from './ui/textarea';

type Stage = 'choose' | 'memo' | 'consent' | 'preview';

const PLACEHOLDER = ['엠베시애비뉴빌 동빙고동1-70 302호', '전용 68평 / 방4화3 / 주차2대', '(월세: 보증금2억/1200)/즉시입주', '관리비 50만원'].join('\n');

const BASIS: Record<'explicit' | 'converted' | 'inferred', { label: string; variant: NonNullable<BadgeProps['variant']> }> = {
  explicit: { label: '메모 그대로', variant: 'muted' },
  converted: { label: '환산', variant: 'info' },
  inferred: { label: 'AI 추정', variant: 'warning' },
};

const reviewClass = 'text-xs text-[color-mix(in_oklab,var(--warning)_60%,var(--foreground))]';

const NewListingContext = React.createContext<{ open: () => void } | null>(null);

export const useNewListing = () => {
  const v = React.useContext(NewListingContext);
  if (!v) throw new Error('NewListingProvider 밖에서 useNewListing 을 쓸 수 없습니다');
  return v;
};

export const NewListingProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [open, setOpen] = React.useState(false);
  const value = React.useMemo(() => ({ open: () => setOpen(true) }), []);
  return (
    <NewListingContext.Provider value={value}>
      {children}
      <NewListingDialog open={open} onOpenChange={setOpen} />
    </NewListingContext.Provider>
  );
};

const NewListingDialog: React.FC<{ open: boolean; onOpenChange: (o: boolean) => void }> = ({ open, onOpenChange }) => {
  const { navigate } = useRouter();
  const { create, busy: creatingBlank } = useCreateProject();
  const [stage, setStage] = React.useState<Stage>('choose');
  const [text, setText] = React.useState('');
  const [settings, setSettings] = React.useState<PublicAiSettings | null>(null);
  const [settingsError, setSettingsError] = React.useState('');
  const [analysis, setAnalysis] = React.useState<IntakeAnalysis | null>(null);
  const [fieldChecked, setFieldChecked] = React.useState<Record<string, boolean>>({});
  const [factChecked, setFactChecked] = React.useState<Record<string, boolean>>({});
  const [noteChecked, setNoteChecked] = React.useState<Record<string, boolean>>({});
  const [ack, setAck] = React.useState(false);
  const [busy, setBusy] = React.useState<'analyze' | 'create' | null>(null);
  const [error, setError] = React.useState('');

  React.useEffect(() => {
    if (!open) return;
    setStage('choose');
    setAnalysis(null);
    setError('');
    setAck(false);
  }, [open]);

  const loadSettings = React.useCallback(async () => {
    try {
      const s = await api.getAiSettings();
      setSettings(s);
      setSettingsError('');
      return s;
    } catch (e) {
      setSettingsError(errorMessage(e));
      return null;
    }
  }, []);

  const provider = settings?.providers.find((p) => p.id === settings.provider);
  const aiOff = !!settings && (!settings.enabled || !settings.keyConfigured);
  const close = () => !busy && onOpenChange(false);

  const analyze = async () => {
    setBusy('analyze');
    setError('');
    try {
      const r = await api.analyzeIntake(text.trim());
      setAnalysis(r);
      setFieldChecked(Object.fromEntries(r.preview.fields.map((f) => [f.key, f.defaultChecked])));
      setFactChecked(Object.fromEntries(r.preview.photoFacts.map((f) => [f.key, f.defaultChecked])));
      setNoteChecked(Object.fromEntries(r.preview.notes.map((n) => [n, true])));
      setStage('preview');
    } catch (e) {
      if (e instanceof ApiError && e.code === 'TEXT_CONSENT_REQUIRED') {
        await loadSettings();
        setAck(false);
        setStage('consent');
      } else {
        setError(errorMessage(e));
      }
    } finally {
      setBusy(null);
    }
  };

  const startAnalyze = async () => {
    const s = settings ?? (await loadSettings());
    if (s && !s.textConsentAcknowledged) {
      setAck(false);
      setStage('consent');
      return;
    }
    await analyze();
  };

  const consentAndAnalyze = async () => {
    if (!settings) return;
    setBusy('analyze');
    setError('');
    try {
      setSettings(await api.acknowledgeAiConsent(settings.provider, 'text'));
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
      return;
    }
    setBusy(null);
    setStage('memo');
    await analyze();
  };

  const createFromIntake = async () => {
    if (!analysis) return;
    const { preview } = analysis;
    setBusy('create');
    setError('');
    try {
      const env = await api.createProjectFromIntake({
        fields: preview.fields.filter((f) => fieldChecked[f.key]).map((f) => ({ path: f.path, value: f.value })),
        photoFacts: preview.photoFacts.filter((f) => factChecked[f.key]).map((f) => ({ space: f.space, text: f.text })),
        notes: preview.notes.filter((n) => noteChecked[n]),
        meta: { provider: analysis.provider, model: analysis.model, analyzedAt: analysis.analyzedAt },
      });
      toast.success('AI 초안으로 만들었습니다. 층·중개의뢰 확인·중개사무소·사진은 직접 입력·확인하세요.', { duration: 10000 });
      onOpenChange(false);
      navigate(paths.editor(env.id));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const goMemo = () => {
    setStage('memo');
    setError('');
    if (!settings) void loadSettings();
  };

  const errorAlert = error ? (
    <Alert variant="destructive">
      <AlertDescription>{error}</AlertDescription>
    </Alert>
  ) : null;

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? onOpenChange(true) : close())}>
      <DialogContent className={cn(stage === 'preview' ? 'sm:max-w-3xl' : 'sm:max-w-xl')}>
        {stage === 'choose' ? (
          <>
            <DialogHeader>
              <DialogTitle>새 매물 만들기</DialogTitle>
              <DialogDescription>매물 정보를 직접 입력하거나, 중개사가 적어 둔 메모를 AI 로 분석해 기초 데이터 초안을 만들 수 있습니다.</DialogDescription>
            </DialogHeader>
            <div className="flex flex-col gap-3">
              <button
                type="button"
                disabled={creatingBlank}
                onClick={() => void create().then(() => onOpenChange(false))}
                className="flex items-start gap-3 rounded-lg border p-4 text-left outline-none transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-60"
              >
                {creatingBlank ? <Loader2Icon className="mt-0.5 size-5 shrink-0 animate-spin" /> : <FileTextIcon className="mt-0.5 size-5 shrink-0 text-muted-foreground" />}
                <span>
                  <span className="block font-medium">직접 입력 (빈 매물)</span>
                  <span className="block text-sm text-muted-foreground">빈 매물을 만들고 편집 화면에서 항목을 직접 채웁니다.</span>
                </span>
              </button>
              <button
                type="button"
                onClick={goMemo}
                className="flex items-start gap-3 rounded-lg border border-primary/40 bg-primary/5 p-4 text-left outline-none transition-colors hover:bg-primary/10 focus-visible:ring-[3px] focus-visible:ring-ring/50"
              >
                <SparklesIcon className="mt-0.5 size-5 shrink-0 text-primary" />
                <span>
                  <span className="block font-medium">매물 메모로 시작 (AI)</span>
                  <span className="block text-sm text-muted-foreground">메모를 붙여넣으면 주소·면적·금액 등을 항목별 초안으로 정리합니다. 확인한 항목만 새 매물에 들어갑니다.</span>
                </span>
              </button>
            </div>
          </>
        ) : null}

        {stage === 'memo' ? (
          <>
            <DialogHeader>
              <DialogTitle>매물 메모로 시작</DialogTitle>
              <DialogDescription>중개사가 적어 둔 매물 메모를 붙여넣으세요.</DialogDescription>
            </DialogHeader>
            <form
              className="flex flex-col gap-4"
              onSubmit={(e) => {
                e.preventDefault();
                if (text.trim() && !aiOff && !busy) void startAnalyze();
              }}
            >
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="intake-text">매물 메모</Label>
                <Textarea id="intake-text" autoFocus rows={7} maxLength={INTAKE_TEXT_MAX} className="max-h-[40dvh] min-h-36 overflow-auto" placeholder={PLACEHOLDER} value={text} onChange={(e) => setText(e.target.value)} disabled={busy === 'analyze'} />
                <p className="text-right text-xs text-muted-foreground tabular-nums" aria-live="polite">
                  {text.length.toLocaleString('ko-KR')} / {INTAKE_TEXT_MAX.toLocaleString('ko-KR')}자
                </p>
              </div>
              <Alert variant="info">
                <AlertDescription>
                  {provider ? (
                    <p>
                      공급자: <strong>{provider.label}</strong> (전송처 <code>{provider.destination}</code>)
                    </p>
                  ) : settingsError ? (
                    <p>AI 설정을 불러오지 못했습니다: {settingsError}</p>
                  ) : (
                    <p>AI 설정을 불러오는 중…</p>
                  )}
                  <p>
                    메모의 주소·금액이 선택한 AI 공급자(이름·전송처 호스트 표시)로 전송됩니다. 전화번호·이메일은 자동으로 지우고 보냅니다. 사진은 보내지 않습니다. 결과는 초안이며 아래에서 항목별로 확인한 것만 새 매물에 들어갑니다.
                  </p>
                </AlertDescription>
              </Alert>
              {aiOff ? (
                <Alert variant="warning">
                  <AlertDescription>
                    <p>{!settings?.enabled ? 'AI 사진·메모 분석이 꺼져 있습니다.' : '선택한 AI 공급자의 API 키가 저장되어 있지 않습니다.'}</p>
                    <a className="font-medium text-primary underline underline-offset-4" href={href(paths.settings)} onClick={() => onOpenChange(false)}>
                      설정에서 AI 를 켜고 키를 저장하세요
                    </a>
                  </AlertDescription>
                </Alert>
              ) : null}
              {errorAlert}
              <DialogFooter>
                <Button type="button" variant="outline" disabled={busy !== null} onClick={() => setStage('choose')}>
                  <ArrowLeftIcon /> 뒤로
                </Button>
                <Button type="submit" disabled={!text.trim() || aiOff || !settings || busy !== null}>
                  {busy === 'analyze' ? <Loader2Icon className="animate-spin" /> : <SparklesIcon />} {busy === 'analyze' ? '분석 중…' : 'AI로 분석'}
                </Button>
              </DialogFooter>
            </form>
          </>
        ) : null}

        {stage === 'consent' ? (
          <>
            <DialogHeader>
              <DialogTitle>메모를 외부 AI 공급자({provider?.label ?? '선택한 공급자'})로 전송합니다</DialogTitle>
              <DialogDescription>처음 한 번 확인이 필요합니다. 공급자를 바꾸면 다시 확인합니다.</DialogDescription>
            </DialogHeader>
            <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed">
              <li>
                전송처: <code>{provider?.destination ?? '-'}</code>
              </li>
              <li>전송 내용: 입력한 메모(주소·금액 포함). 전화번호·이메일은 지우고 보내며 사진은 보내지 않습니다.</li>
              {provider?.dataNotice ? (
                <li>
                  <strong>데이터 취급:</strong> {provider.dataNotice}
                </li>
              ) : null}
            </ul>
            <label className="flex cursor-pointer items-start gap-2 text-sm leading-snug">
              <Checkbox className="mt-0.5" checked={ack} onCheckedChange={(c) => setAck(c === true)} disabled={busy !== null} />
              <span>메모(주소·금액 포함)를 이 공급자에 보내는 것에 동의합니다</span>
            </label>
            {errorAlert}
            <DialogFooter>
              <Button variant="outline" disabled={busy !== null} onClick={() => setStage('memo')}>
                취소
              </Button>
              <Button disabled={!ack || busy !== null || !settings} onClick={() => void consentAndAnalyze()}>
                {busy === 'analyze' ? <Loader2Icon className="animate-spin" /> : null} 동의하고 분석
              </Button>
            </DialogFooter>
          </>
        ) : null}

        {stage === 'preview' && analysis ? (
          <>
            <DialogHeader>
              <DialogTitle>AI 분석 결과 확인</DialogTitle>
              <DialogDescription>
                초안입니다. 체크한 항목만 새 매물에 들어가며, 값은 새 매물 편집 화면에서 고칠 수 있습니다. ({analysis.provider} · {analysis.model})
              </DialogDescription>
            </DialogHeader>
            <PreviewBody analysis={analysis} fieldChecked={fieldChecked} setFieldChecked={setFieldChecked} factChecked={factChecked} setFactChecked={setFactChecked} noteChecked={noteChecked} setNoteChecked={setNoteChecked} />
            {errorAlert}
            <DialogFooter>
              <Button variant="outline" disabled={busy !== null} onClick={() => onOpenChange(false)}>
                취소
              </Button>
              <Button variant="outline" disabled={busy !== null} onClick={goMemo}>
                다시 쓰기
              </Button>
              <Button disabled={busy !== null} onClick={() => void createFromIntake()}>
                {busy === 'create' ? <Loader2Icon className="animate-spin" /> : null} 선택한 항목으로 새 매물 만들기
              </Button>
            </DialogFooter>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
};

const PreviewBody: React.FC<{
  analysis: IntakeAnalysis;
  fieldChecked: Record<string, boolean>;
  setFieldChecked: React.Dispatch<React.SetStateAction<Record<string, boolean>>>;
  factChecked: Record<string, boolean>;
  setFactChecked: React.Dispatch<React.SetStateAction<Record<string, boolean>>>;
  noteChecked: Record<string, boolean>;
  setNoteChecked: React.Dispatch<React.SetStateAction<Record<string, boolean>>>;
}> = ({ analysis, fieldChecked, setFieldChecked, factChecked, setFactChecked, noteChecked, setNoteChecked }) => {
  const { fields, photoFacts, notes, warnings, contactsRedacted } = analysis.preview;
  return (
    <div className="flex flex-col gap-4">
      {warnings.map((w) => (
        <Alert key={w} variant="warning">
          <AlertDescription>{w}</AlertDescription>
        </Alert>
      ))}
      {contactsRedacted ? <p className="text-xs text-muted-foreground">연락처(전화번호·이메일)를 지우고 보냈습니다.</p> : null}

      <section aria-labelledby="intake-fields" className="flex flex-col gap-2">
        <h4 id="intake-fields" className="!my-0">
          새 매물에 넣을 항목
        </h4>
        {fields.length ? (
          <div className="rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead className="w-10 pl-3">
                    <span className="sr-only">포함</span>
                  </TableHead>
                  <TableHead>항목</TableHead>
                  <TableHead>값</TableHead>
                  <TableHead className="hidden sm:table-cell">근거</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {fields.map((f) => {
                  const on = !!fieldChecked[f.key];
                  const basis = BASIS[f.basis];
                  return (
                    <TableRow key={f.key} className={cn('align-top', !on && 'opacity-50')}>
                      <TableCell className="py-3 pl-3">
                        <Checkbox checked={on} onCheckedChange={(c) => setFieldChecked((s) => ({ ...s, [f.key]: c === true }))} aria-label={`${f.label} 포함`} />
                      </TableCell>
                      <TableCell className="py-3 font-medium whitespace-normal">{f.label}</TableCell>
                      <TableCell className="py-3 whitespace-normal">
                        <div>{f.display}</div>
                        <Badge variant={basis.variant} className="mt-1 sm:hidden">
                          {basis.label}
                        </Badge>
                        {f.evidence ? <div className="mt-1 text-xs text-muted-foreground">메모: “{f.evidence}”</div> : null}
                        {f.review ? <div className={cn('mt-1', reviewClass)}>{f.review}</div> : null}
                      </TableCell>
                      <TableCell className="hidden py-3 sm:table-cell">
                        <Badge variant={basis.variant}>{basis.label}</Badge>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">메모에서 새 매물에 넣을 수 있는 항목을 찾지 못했습니다.</p>
        )}
      </section>

      {photoFacts.length ? (
        <section aria-labelledby="intake-facts" className="flex flex-col gap-2">
          <h4 id="intake-facts" className="!my-0">
            사진 설명에 참고할 메모 정보
          </h4>
          <p className="text-xs text-muted-foreground">체크한 정보는 사진의 AI 자막 초안을 만들 때 참고합니다.</p>
          <ul className="flex flex-col gap-2 rounded-lg border p-3">
            {photoFacts.map((f) => (
              <li key={f.key} className={cn(!factChecked[f.key] && 'opacity-50')}>
                <label className="flex cursor-pointer items-start gap-2 text-sm leading-snug">
                  <Checkbox className="mt-0.5" checked={!!factChecked[f.key]} onCheckedChange={(c) => setFactChecked((s) => ({ ...s, [f.key]: c === true }))} />
                  <span className="min-w-0">
                    <span className="font-medium">{f.space}</span>: {f.text}{' '}
                    {f.source === 'derived' ? <Badge variant="info">자동 집계</Badge> : null}
                    {f.evidence ? <span className="block text-xs text-muted-foreground">메모: “{f.evidence}”</span> : null}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {notes.length ? (
        <section aria-labelledby="intake-notes" className="flex flex-col gap-2">
          <h4 id="intake-notes" className="!my-0">
            항목에 넣지 못한 메모
          </h4>
          <p className="text-xs text-muted-foreground">체크하면 새 매물의 ‘매물 메모’(내부 참고용)로 저장됩니다. 영상·설명란에는 쓰이지 않습니다.</p>
          <ul className="flex flex-col gap-2 rounded-lg border p-3">
            {notes.map((n) => (
              <li key={n} className={cn(!noteChecked[n] && 'opacity-50')}>
                <label className="flex cursor-pointer items-start gap-2 text-sm leading-snug">
                  <Checkbox className="mt-0.5" checked={!!noteChecked[n]} onCheckedChange={(c) => setNoteChecked((s) => ({ ...s, [n]: c === true }))} />
                  <span className="min-w-0">{n}</span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
};
