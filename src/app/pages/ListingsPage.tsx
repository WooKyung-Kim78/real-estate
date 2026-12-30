import * as React from 'react';
import { toast } from 'sonner';
import { ArchiveRestoreIcon, ChevronDownIcon, FlaskConicalIcon, ImageOffIcon, InboxIcon, Loader2Icon, MoreHorizontalIcon, PlusIcon, SearchIcon, Trash2Icon, FolderOpenIcon, ShieldCheckIcon } from 'lucide-react';
import { WORKFLOW_LABEL, type ProjectCounts, type ProjectSummary, type WorkflowStatus } from '../../lib/app-types';
import { photoUrl } from '../../lib/media';
import { api } from '../api';
import { WorkflowSelect } from '../components/status';
import { useNewListing } from '../components/NewListingDialog';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '../components/ui/alert-dialog';
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert';
import { Badge } from '../components/ui/badge';
import { Button } from '../components/ui/button';
import { Card, CardContent } from '../components/ui/card';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Input } from '../components/ui/input';
import { Skeleton } from '../components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../components/ui/table';
import { Tabs, TabsList, TabsTrigger } from '../components/ui/tabs';
import { useCreateProject } from '../hooks';
import { errorMessage, formatDate, notify } from '../lib/messages';
import { href, paths, useRouter } from '../router';

type Filter = WorkflowStatus | 'all';
const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: '전체' },
  { value: 'saved', label: WORKFLOW_LABEL.saved },
  { value: 'in_progress', label: WORKFLOW_LABEL.in_progress },
  { value: 'completed', label: WORKFLOW_LABEL.completed },
  { value: 'deleted', label: WORKFLOW_LABEL.deleted },
];
const sampleLabel = (name: string) => name.replace(/\.json$/i, '');

const Thumb: React.FC<{ src?: string; alt: string }> = ({ src, alt }) =>
  src ? (
    <img src={photoUrl(src)} alt={alt} loading="lazy" className="size-12 rounded-md border bg-muted object-cover" />
  ) : (
    <div className="flex size-12 items-center justify-center rounded-md border bg-muted text-muted-foreground" aria-label="대표 사진 없음">
      <ImageOffIcon className="size-4" />
    </div>
  );

export const ListingsPage: React.FC = () => {
  const { navigate } = useRouter();
  const [filter, setFilter] = React.useState<Filter>('all');
  const [query, setQuery] = React.useState('');
  const [projects, setProjects] = React.useState<ProjectSummary[] | null>(null);
  const [counts, setCounts] = React.useState<ProjectCounts | null>(null);
  const [error, setError] = React.useState('');
  const [samples, setSamples] = React.useState<string[]>([]);
  const [purgeTarget, setPurgeTarget] = React.useState<ProjectSummary | null>(null);
  const [purging, setPurging] = React.useState(false);
  const { create, busy: creating } = useCreateProject();
  const { open: openNewListing } = useNewListing();
  const seq = React.useRef(0);

  const load = React.useCallback(async (f: Filter, opts?: { silent?: boolean }) => {
    const mine = ++seq.current;
    if (!opts?.silent) setProjects(null);
    try {
      const r = await api.listProjects(f === 'all' ? undefined : f);
      if (mine !== seq.current) return;
      setProjects(r.projects);
      setCounts(r.counts);
      setError('');
    } catch (e) {
      if (mine !== seq.current) return;
      setError(errorMessage(e));
      if (!opts?.silent) setProjects([]);
    }
  }, []);

  React.useEffect(() => {
    void load(filter);
  }, [filter, load]);
  React.useEffect(() => {
    api.listSamples().then(setSamples).catch(() => setSamples([]));
  }, []);

  /** 낙관적 갱신: 먼저 화면을 바꾸고, 실패하면 이전 상태로 되돌린다 */
  const changeStatus = async (p: ProjectSummary, status: WorkflowStatus) => {
    if (p.workflowStatus === status) return;
    const prevProjects = projects;
    const prevCounts = counts;
    setProjects((list) => (list ?? []).flatMap((x) => (x.id !== p.id ? [x] : filter !== 'all' && filter !== status ? [] : [{ ...x, workflowStatus: status }])));
    setCounts((c) => (c ? { ...c, [p.workflowStatus]: Math.max(0, c[p.workflowStatus] - 1), [status]: c[status] + 1 } : c));
    try {
      await api.setProjectStatus(p.id, status);
      void load(filter, { silent: true });
      if (status === 'deleted') toast(`‘${p.title}’을(를) 삭제 상태로 옮겼습니다`, { action: { label: '되돌리기', onClick: () => void changeStatus({ ...p, workflowStatus: 'deleted' }, p.workflowStatus) } });
    } catch (e) {
      setProjects(prevProjects);
      setCounts(prevCounts);
      notify(`작업 상태를 바꾸지 못했습니다: ${errorMessage(e)}`);
    }
  };

  const purge = async () => {
    if (!purgeTarget) return;
    setPurging(true);
    try {
      await api.purgeProject(purgeTarget.id);
      toast.success(`‘${purgeTarget.title}’을(를) 영구 삭제했습니다`);
      setPurgeTarget(null);
      void load(filter, { silent: true });
    } catch (e) {
      notify(`영구 삭제하지 못했습니다: ${errorMessage(e)}`);
    } finally {
      setPurging(false);
    }
  };

  const q = query.trim().toLowerCase();
  const shown = (projects ?? []).filter((p) => !q || p.title.toLowerCase().includes(q));
  const loading = projects === null;

  const SampleMenu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" disabled={creating}>
          <FlaskConicalIcon /> 가상 샘플로 시작 <ChevronDownIcon className="size-3.5 opacity-60" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-80 w-64">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">가상 테스트 데이터로 만든 매물은 게시할 수 없습니다.</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {samples.length ? (
          samples.map((s) => (
            <DropdownMenuItem key={s} onSelect={() => void create(s)}>
              {sampleLabel(s)}
            </DropdownMenuItem>
          ))
        ) : (
          <div className="px-2 py-3 text-sm text-muted-foreground">사용할 수 있는 샘플이 없습니다.</div>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const NewButton = (
    <Button onClick={openNewListing}>
      <PlusIcon /> 새 매물
    </Button>
  );

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">내 매물</h1>
          <p className="text-sm text-muted-foreground">매물별로 작업 상태를 관리하고, 열어서 사진·검증·승인·MP4 내보내기를 진행하세요.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {SampleMenu}
          {NewButton}
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs value={filter} onValueChange={(v) => setFilter(v as Filter)} className="min-w-0">
          <TabsList aria-label="작업 상태 필터">
            {FILTERS.map((f) => (
              <TabsTrigger key={f.value} value={f.value}>
                {f.label}
                <Badge variant="secondary" className="px-1.5 text-[11px] tabular-nums" aria-label={`${counts?.[f.value] ?? 0}건`}>
                  {counts?.[f.value] ?? 0}
                </Badge>
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <div className="relative w-full sm:w-64">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input type="search" placeholder="제목 검색" aria-label="제목 검색" value={query} onChange={(e) => setQuery(e.target.value)} className="pl-8" />
        </div>
      </div>

      {error ? (
        <Alert variant="destructive">
          <AlertTitle>매물 목록을 불러오지 못했습니다</AlertTitle>
          <AlertDescription>
            <p>{error}</p>
            <Button size="sm" variant="outline" onClick={() => void load(filter)}>
              다시 시도
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      <Card className="gap-0 overflow-hidden py-0">
        <CardContent className="p-0">
          {loading ? (
            <div className="flex flex-col gap-3 p-4" aria-busy="true" aria-label="불러오는 중">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="flex items-center gap-3">
                  <Skeleton className="size-12" />
                  <Skeleton className="h-4 flex-1" />
                  <Skeleton className="hidden h-4 w-24 sm:block" />
                  <Skeleton className="h-8 w-24" />
                </div>
              ))}
            </div>
          ) : shown.length === 0 ? (
            <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
              <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground">
                <InboxIcon className="size-6" />
              </div>
              {projects && projects.length > 0 ? (
                <p className="text-sm text-muted-foreground">‘{query}’ 제목의 매물이 없습니다.</p>
              ) : filter === 'all' && !error ? (
                <>
                  <div>
                    <p className="font-medium">아직 등록한 매물이 없습니다</p>
                    <p className="mt-1 text-sm text-muted-foreground">새 매물을 만들거나 가상 샘플로 화면을 먼저 살펴보세요.</p>
                  </div>
                  <div className="flex flex-wrap justify-center gap-2">
                    {NewButton}
                    {SampleMenu}
                  </div>
                </>
              ) : (
                <p className="text-sm text-muted-foreground">{filter === 'all' ? '표시할 매물이 없습니다.' : `‘${WORKFLOW_LABEL[filter]}’ 상태의 매물이 없습니다.`}</p>
              )}
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead className="w-16 pl-4">
                    <span className="sr-only">대표 사진</span>
                  </TableHead>
                  <TableHead>제목</TableHead>
                  <TableHead className="hidden lg:table-cell">거래 · 가격</TableHead>
                  <TableHead className="hidden text-right md:table-cell">사진</TableHead>
                  <TableHead className="hidden sm:table-cell">승인</TableHead>
                  <TableHead className="hidden md:table-cell">수정일</TableHead>
                  <TableHead>작업 상태</TableHead>
                  <TableHead className="w-12 pr-4">
                    <span className="sr-only">동작</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell className="py-3 pl-4">
                      <Thumb src={p.thumbnail} alt={`${p.title} 대표 사진`} />
                    </TableCell>
                    <TableCell className="max-w-[16rem] min-w-40 py-3 whitespace-normal">
                      <a href={href(paths.editor(p.id))} className="font-medium underline-offset-4 outline-none hover:underline focus-visible:underline">
                        {p.title || '(제목 없음)'}
                      </a>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5 lg:hidden">
                        <span className="text-xs text-muted-foreground">{p.priceText}</span>
                      </div>
                      {p.isTestData ? (
                        <div className="mt-1">
                          <Badge variant="warning">
                            <FlaskConicalIcon /> 테스트 데이터
                          </Badge>
                        </div>
                      ) : null}
                    </TableCell>
                    <TableCell className="hidden py-3 text-sm whitespace-normal lg:table-cell">{p.priceText}</TableCell>
                    <TableCell className="hidden py-3 text-right tabular-nums md:table-cell">{p.photoCount}장</TableCell>
                    <TableCell className="hidden py-3 sm:table-cell">
                      {p.approved ? (
                        <Badge variant="success">
                          <ShieldCheckIcon /> 승인됨
                        </Badge>
                      ) : (
                        <Badge variant="muted">미승인</Badge>
                      )}
                    </TableCell>
                    <TableCell className="hidden py-3 text-muted-foreground md:table-cell">{formatDate(p.updatedAt)}</TableCell>
                    <TableCell className="py-3">
                      <WorkflowSelect value={p.workflowStatus} onChange={(s) => void changeStatus(p, s)} label={`${p.title} 작업 상태`} />
                    </TableCell>
                    <TableCell className="py-3 pr-4">
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon-sm" aria-label={`${p.title} 동작 메뉴`}>
                            <MoreHorizontalIcon />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => navigate(paths.editor(p.id))}>
                            <FolderOpenIcon /> 열기
                          </DropdownMenuItem>
                          {p.workflowStatus === 'deleted' ? (
                            <>
                              <DropdownMenuItem onSelect={() => void changeStatus(p, 'saved')}>
                                <ArchiveRestoreIcon /> 복원
                              </DropdownMenuItem>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem variant="destructive" onSelect={() => setPurgeTarget(p)}>
                                <Trash2Icon /> 영구 삭제
                              </DropdownMenuItem>
                            </>
                          ) : (
                            <DropdownMenuItem onSelect={() => void changeStatus(p, 'deleted')}>
                              <Trash2Icon /> 삭제 상태로 이동
                            </DropdownMenuItem>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <AlertDialog open={purgeTarget !== null} onOpenChange={(o) => !o && !purging && setPurgeTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>매물을 영구 삭제할까요?</AlertDialogTitle>
            <AlertDialogDescription>
              ‘{purgeTarget?.title}’과(와) 업로드한 사진이 완전히 지워지며 되돌릴 수 없습니다.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={purging}>취소</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              disabled={purging}
              onClick={(e) => {
                e.preventDefault();
                void purge();
              }}
            >
              {purging ? <Loader2Icon className="animate-spin" /> : null} 영구 삭제
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
