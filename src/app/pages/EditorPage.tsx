import * as React from 'react';
import { toast } from 'sonner';
import { ArrowLeftIcon, BellIcon, BracesIcon, FlaskConicalIcon, Loader2Icon, MoreHorizontalIcon, SaveIcon } from 'lucide-react';
import { invalidateApprovalIfChanged } from '../../lib/approval';
import { parseProject, type Project } from '../../lib/schema';
import { validateListingForExport } from '../../lib/validate';
import type { WorkflowStatus } from '../../lib/app-types';
import { api } from '../api';
import { ApprovalTab } from '../ApprovalTab';
import { CompareTab } from '../CompareTab';
import { ListingTab } from '../ListingTab';
import { PhotosTab } from '../PhotosTab';
import { PreviewTab } from '../PreviewTab';
import { IssueCardsDialog, type EditorTab } from '../components/IssueCards';
import { splitIssues } from '../../lib/issues';
import { WorkflowSelect } from '../components/status';
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert';
import { Badge } from '../components/ui/badge';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Skeleton } from '../components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs';
import { Textarea } from '../components/ui/textarea';
import { errorMessage, notify } from '../lib/messages';
import { href, paths, useBlocker } from '../router';
import { setIn } from '../ui';

const TABS = [
  ['listing', '매물·사무소'],
  ['photos', '사진'],
  ['compare', '주변 매물 비교'],
  ['approval', '검증·승인·내보내기'],
  ['preview', '미리보기'],
] as const;
type TabKey = (typeof TABS)[number][0];

interface Loaded {
  project: Project;
  workflowStatus: WorkflowStatus;
}

export const EditorPage: React.FC<{ id: string }> = ({ id }) => {
  const [loaded, setLoaded] = React.useState<Loaded | null>(null);
  const [loadError, setLoadError] = React.useState('');
  const [reloadKey, setReloadKey] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    setLoaded(null);
    setLoadError('');
    api
      .loadProject(id)
      .then((env) => {
        if (cancelled) return;
        const parsed = parseProject(env.project);
        if (!parsed.project) return setLoadError(`저장된 매물 데이터 형식이 올바르지 않습니다: ${parsed.errors.join('; ')}`);
        setLoaded({ project: parsed.project, workflowStatus: env.workflowStatus });
      })
      .catch((e) => !cancelled && setLoadError(errorMessage(e)));
    return () => {
      cancelled = true;
    };
  }, [id, reloadKey]);

  if (loadError)
    return (
      <div className="flex flex-col gap-4">
        <Alert variant="destructive">
          <AlertTitle>매물을 불러오지 못했습니다</AlertTitle>
          <AlertDescription>
            <p>{loadError}</p>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => setReloadKey((k) => k + 1)}>
                다시 시도
              </Button>
              <Button size="sm" variant="ghost" asChild>
                <a href={href(paths.listings)}>목록으로</a>
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      </div>
    );
  if (!loaded)
    return (
      <div className="flex flex-col gap-4" aria-busy="true" aria-label="매물을 불러오는 중">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-9 w-full max-w-xl" />
        <Skeleton className="h-64 w-full" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  return <Editor id={id} initial={loaded} />;
};

const Editor: React.FC<{ id: string; initial: Loaded }> = ({ id, initial }) => {
  const [tab, setTab] = React.useState<TabKey>('listing');
  const [project, setProject] = React.useState<Project>(initial.project);
  const [workflowStatus, setWorkflowStatus] = React.useState<WorkflowStatus>(initial.workflowStatus);
  const [dirty, setDirty] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [statusBusy, setStatusBusy] = React.useState(false);
  const [jsonText, setJsonText] = React.useState('');
  const [jsonOpen, setJsonOpen] = React.useState(false);
  const [jsonError, setJsonError] = React.useState('');

  useBlocker(dirty);

  // 게시 차단 사유는 입력할 때마다 다시 계산해 상단 알람에 반영한다. 저장하면 알람 배너를 켠다.
  const [issuesOpen, setIssuesOpen] = React.useState(false);
  const [alarmOn, setAlarmOn] = React.useState(false);
  const validation = React.useMemo(() => validateListingForExport(project, { now: new Date() }), [project]);
  const issueCount = splitIssues(validation.blockingErrors).blocking.length;
  const gotoTab = (t: EditorTab) => {
    setTab(t);
    setIssuesOpen(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  // 가격·사진·거래 상태·비교 자료·조건이 바뀌면 기존 승인을 즉시 무효화한다
  const projectRef = React.useRef(project);
  const replace = React.useCallback((next: Project) => {
    const q = invalidateApprovalIfChanged(next);
    if (next.approval && !q.approval) notify('승인 이후 데이터가 변경되어 기존 승인이 무효화되었습니다. 다시 승인하세요.');
    projectRef.current = q;
    setProject(q);
    setDirty(true);
  }, []);
  projectRef.current = project;
  const update = React.useCallback((path: string, value: unknown) => replace(setIn(projectRef.current, path, value)), [replace]);
  const mutate = React.useCallback((fn: (p: Project) => Project) => replace(fn(projectRef.current)), [replace]);

  const save = React.useCallback(async (): Promise<Project | null> => {
    setSaving(true);
    try {
      const r = await api.saveProject(id, project);
      const parsed = parseProject(r.project);
      const saved = parsed.project ?? project;
      if (parsed.project) setProject(parsed.project);
      if (r.summary?.workflowStatus) setWorkflowStatus(r.summary.workflowStatus);
      setDirty(false);
      setAlarmOn(true);
      const blocking = splitIssues(validateListingForExport(saved, { now: new Date() }).blockingErrors).blocking.length;
      if (blocking > 0)
        toast.warning(`저장했습니다${r.approvalInvalidated ? ' (승인 무효화됨)' : ''} — 게시 차단 사유 ${blocking}건`, { action: { label: '사유 보기', onClick: () => setIssuesOpen(true) } });
      else toast.success(`저장했습니다${r.approvalInvalidated ? ' (승인 무효화됨)' : ''}`);
      return parsed.project ?? null;
    } catch (e) {
      notify(`저장 실패: ${errorMessage(e)}`);
      return null;
    } finally {
      setSaving(false);
    }
  }, [id, project]);

  const saveRef = React.useRef(save);
  saveRef.current = save;
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        void saveRef.current();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const changeStatus = async (next: WorkflowStatus) => {
    const prev = workflowStatus;
    if (next === prev) return;
    setWorkflowStatus(next);
    setStatusBusy(true);
    try {
      await api.setProjectStatus(id, next);
    } catch (e) {
      setWorkflowStatus(prev);
      notify(`작업 상태를 바꾸지 못했습니다: ${errorMessage(e)}`);
    } finally {
      setStatusBusy(false);
    }
  };

  const importJson = () => {
    try {
      const parsed = parseProject(JSON.parse(jsonText));
      if (!parsed.project) return setJsonError(`JSON 형식 오류: ${parsed.errors.join('; ')}`);
      replace(parsed.project);
      toast('JSON 을 불러왔습니다. 저장하면 반영됩니다.');
      setJsonOpen(false);
    } catch (e) {
      setJsonError(`JSON 파싱 실패: ${errorMessage(e)}`);
    }
  };

  const l = project.listing;
  const title = l.location.complexName || '새 매물 (단지명 미입력)';
  const props = { project, update, replace, mutate };
  const closed = l.status === 'CONTRACT_COMPLETED' || l.status === 'REQUEST_WITHDRAWN';

  return (
    <div className="flex flex-col gap-4">
      <div className="sticky top-14 z-20 -mx-4 -mt-4 flex flex-col gap-2 border-b bg-background/95 px-4 py-3 backdrop-blur md:-mx-6 md:-mt-6 md:px-6">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Button variant="ghost" size="sm" asChild className="-ml-2">
            <a href={href(paths.listings)}>
              <ArrowLeftIcon /> 목록으로
            </a>
          </Button>
          <h1 className="min-w-0 flex-1 truncate text-lg font-semibold">{title}</h1>
          {dirty ? <Badge variant="warning">저장 안 됨</Badge> : <Badge variant="muted">저장됨</Badge>}
          <WorkflowSelect value={workflowStatus} onChange={(s) => void changeStatus(s)} label="작업 상태" disabled={statusBusy} />
          <Button variant={issueCount ? 'destructive' : 'outline'} size="sm" onClick={() => setIssuesOpen(true)} aria-label={`게시 차단 사유 ${issueCount}건 보기`} data-testid="issue-alarm">
            <BellIcon /> 차단 {issueCount}
          </Button>
          <Button onClick={() => void save()} disabled={saving}>
            {saving ? <Loader2Icon className="animate-spin" /> : <SaveIcon />} 저장
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="icon" aria-label="더보기">
                <MoreHorizontalIcon />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem
                onSelect={() => {
                  setJsonText(JSON.stringify(project, null, 2));
                  setJsonError('');
                  setJsonOpen(true);
                }}
              >
                <BracesIcon /> JSON 입력/보기
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {alarmOn && issueCount > 0 ? (
        <Alert variant="destructive" data-testid="issue-banner">
          <BellIcon />
          <AlertTitle>게시 차단 사유가 {issueCount}건 있습니다</AlertTitle>
          <AlertDescription>
            <p>{splitIssues(validation.blockingErrors).blocking[0]?.message}{issueCount > 1 ? ` 외 ${issueCount - 1}건` : ''}</p>
            <Button size="sm" variant="outline" onClick={() => setIssuesOpen(true)}>
              사유를 카드로 보기
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}
      {workflowStatus === 'deleted' ? (
        <Alert variant="info">
          <AlertDescription>삭제 상태의 매물입니다. 목록에서 복원하거나 위의 작업 상태를 바꿀 수 있습니다.</AlertDescription>
        </Alert>
      ) : null}
      {l.isTestData ? (
        <Alert variant="warning">
          <FlaskConicalIcon />
          <AlertDescription>테스트용 가상 데이터입니다 — 승인과 무관하게 ‘테스트용 · 게시 금지’</AlertDescription>
        </Alert>
      ) : null}
      {closed ? (
        <Alert variant="destructive">
          <AlertDescription>{l.status === 'CONTRACT_COMPLETED' ? '계약 완료' : '의뢰 철회'} 매물입니다. 기존 게시물의 수정·삭제 여부를 확인하세요.</AlertDescription>
        </Alert>
      ) : null}

      <Tabs value={tab} onValueChange={(v) => setTab(v as TabKey)}>
        <TabsList aria-label="편집 단계">
          {TABS.map(([key, label]) => (
            <TabsTrigger key={key} value={key}>
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="listing" className="legacy">
          <ListingTab {...props} />
        </TabsContent>
        <TabsContent value="photos" className="legacy">
          <PhotosTab {...props} projectId={id} setMsg={notify} save={save} />
        </TabsContent>
        <TabsContent value="compare" className="legacy">
          <CompareTab {...props} />
        </TabsContent>
        <TabsContent value="approval" className="legacy">
          <ApprovalTab {...props} projectId={id} save={save} />
        </TabsContent>
        <TabsContent value="preview" className="legacy">
          <PreviewTab {...props} projectId={id} save={save} />
        </TabsContent>
      </Tabs>

      <IssueCardsDialog open={issuesOpen} onOpenChange={setIssuesOpen} blockingErrors={validation.blockingErrors} warnings={validation.warnings} onGoto={gotoTab} />

      <Dialog open={jsonOpen} onOpenChange={setJsonOpen}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>JSON 입력/보기</DialogTitle>
            <DialogDescription>현재 매물 데이터를 JSON 으로 보거나, 붙여넣어 적용할 수 있습니다. 적용 후 저장해야 서버에 반영됩니다.</DialogDescription>
          </DialogHeader>
          <Textarea rows={16} className="max-h-[55dvh] overflow-auto font-mono text-xs" spellCheck={false} aria-label="매물 JSON" value={jsonText} onChange={(e) => setJsonText(e.target.value)} />
          {jsonError ? (
            <Alert variant="destructive">
              <AlertDescription>{jsonError}</AlertDescription>
            </Alert>
          ) : null}
          <DialogFooter>
            <Button variant="outline" onClick={() => setJsonOpen(false)}>
              닫기
            </Button>
            <Button onClick={importJson}>이 JSON 적용</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
};
