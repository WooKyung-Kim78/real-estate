import * as React from 'react';
import { toast } from 'sonner';
import { CircleAlertIcon, KeyRoundIcon, Loader2Icon, MoreHorizontalIcon, PencilIcon, PlusIcon, ShieldCheckIcon, ShieldIcon, Trash2Icon, UserCheckIcon, UserXIcon } from 'lucide-react';
import { PASSWORD_MIN_LENGTH, USERNAME_RE, passwordProblem, type AdminUser, type Role } from '../../lib/app-types';
import { api } from '../api';
import { ROLE_LABEL, useAuth } from '../auth';
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '../components/ui/alert-dialog';
import { Badge } from '../components/ui/badge';
import { Button } from '../components/ui/button';
import { Card, CardContent } from '../components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../components/ui/select';
import { Skeleton } from '../components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../components/ui/table';
import { errorMessage, formatDate, formatDateTime } from '../lib/messages';

type DialogState = { kind: 'rename' | 'password' | 'delete'; user: AdminUser } | null;

const FormError: React.FC<{ message: string }> = ({ message }) =>
  message ? (
    <Alert variant="destructive">
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  ) : null;

const CreateUserDialog: React.FC<{ open: boolean; onOpenChange: (o: boolean) => void; onCreated: (u: AdminUser) => void }> = ({ open, onOpenChange, onCreated }) => {
  const [username, setUsername] = React.useState('');
  const [displayName, setDisplayName] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [role, setRole] = React.useState<Role>('user');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    if (open) {
      setUsername('');
      setDisplayName('');
      setPassword('');
      setRole('user');
      setError('');
    }
  }, [open]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const name = username.trim();
    if (!USERNAME_RE.test(name)) return setError('아이디는 영문 소문자·숫자로 시작하고, 영문 소문자·숫자·점(.)·밑줄(_)·하이픈(-)으로 3~32자여야 합니다');
    if (!displayName.trim()) return setError('이름을 입력하세요');
    const problem = passwordProblem(password);
    if (problem) return setError(problem);
    setBusy(true);
    setError('');
    try {
      const r = await api.createUser({ username: name, displayName: displayName.trim(), password, role });
      toast.success(`${r.user.displayName}(@${r.user.username}) 사용자를 추가했습니다`);
      onCreated(r.user);
      onOpenChange(false);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>사용자 추가</DialogTitle>
          <DialogDescription>임시 비밀번호를 발급합니다. 사용자는 처음 로그인할 때 비밀번호를 바꿔야 합니다.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="new-username">아이디</Label>
            <Input id="new-username" autoFocus autoComplete="off" autoCapitalize="none" spellCheck={false} value={username} onChange={(e) => setUsername(e.target.value.toLowerCase())} />
            <p className="text-xs text-muted-foreground">영문 소문자·숫자·점·밑줄·하이픈, 3~32자</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="new-display">이름</Label>
            <Input id="new-display" autoComplete="off" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="new-password">임시 비밀번호</Label>
            <Input id="new-password" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <p className="text-xs text-muted-foreground">영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="new-role">역할</Label>
            <Select value={role} onValueChange={(v) => setRole(v as Role)}>
              <SelectTrigger id="new-role" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="user">{ROLE_LABEL.user}</SelectItem>
                <SelectItem value="admin">{ROLE_LABEL.admin}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <FormError message={error} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
              취소
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? <Loader2Icon className="animate-spin" /> : null} 추가
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
};

const RenameDialog: React.FC<{ user: AdminUser | null; onClose: () => void; onSaved: (u: AdminUser) => void }> = ({ user, onClose, onSaved }) => {
  const [name, setName] = React.useState('');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  React.useEffect(() => {
    setName(user?.displayName ?? '');
    setError('');
  }, [user]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user || busy) return;
    if (!name.trim()) return setError('이름을 입력하세요');
    setBusy(true);
    try {
      const r = await api.updateUser(user.id, { displayName: name.trim() });
      toast.success('이름을 수정했습니다');
      onSaved(r.user);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={user !== null} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>이름 수정</DialogTitle>
          <DialogDescription>@{user?.username}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="rename-display">이름</Label>
            <Input id="rename-display" autoFocus value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <FormError message={error} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              취소
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? <Loader2Icon className="animate-spin" /> : null} 저장
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
};

const ResetPasswordDialog: React.FC<{ user: AdminUser | null; onClose: () => void; onSaved: (u: AdminUser) => void }> = ({ user, onClose, onSaved }) => {
  const [password, setPassword] = React.useState('');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  React.useEffect(() => {
    setPassword('');
    setError('');
  }, [user]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user || busy) return;
    const problem = passwordProblem(password);
    if (problem) return setError(problem);
    setBusy(true);
    try {
      const r = await api.updateUser(user.id, { password });
      toast.success(`${user.displayName}님의 임시 비밀번호를 재설정했습니다`);
      setPassword('');
      onSaved(r.user);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={user !== null} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>임시 비밀번호 재설정</DialogTitle>
          <DialogDescription>
            {user?.displayName}(@{user?.username})의 비밀번호를 임시 비밀번호로 바꿉니다. 사용자는 다음 로그인 때 새 비밀번호를 설정해야 합니다.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="reset-password">임시 비밀번호</Label>
            <Input id="reset-password" type="password" autoFocus autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <p className="text-xs text-muted-foreground">영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상</p>
          </div>
          <FormError message={error} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              취소
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? <Loader2Icon className="animate-spin" /> : null} 재설정
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
};

export const AdminUsersPage: React.FC = () => {
  const { user: me } = useAuth();
  const [users, setUsers] = React.useState<AdminUser[] | null>(null);
  const [loadError, setLoadError] = React.useState('');
  const [createOpen, setCreateOpen] = React.useState(false);
  const [dialog, setDialog] = React.useState<DialogState>(null);
  const [deleting, setDeleting] = React.useState(false);
  const [deleteError, setDeleteError] = React.useState('');

  const load = React.useCallback(() => {
    api
      .listUsers()
      .then((r) => {
        setUsers(r.users);
        setLoadError('');
      })
      .catch((e) => setLoadError(errorMessage(e)));
  }, []);
  React.useEffect(load, [load]);

  const upsert = (u: AdminUser) => setUsers((list) => (list ?? []).map((x) => (x.id === u.id ? u : x)));
  const activeAdmins = (users ?? []).filter((u) => u.role === 'admin' && !u.disabled).length;

  /** 본인과 마지막 활성 관리자에게는 위험한 동작을 막는다 (서버도 막으며, 서버 오류 메시지는 그대로 표시한다) */
  const guard = (u: AdminUser): string | null => (u.id === me.id ? '본인 계정에는 사용할 수 없습니다' : u.role === 'admin' && !u.disabled && activeAdmins <= 1 ? '마지막 관리자에게는 사용할 수 없습니다' : null);

  const patch = async (u: AdminUser, p: { role?: Role; disabled?: boolean }, okMsg: string) => {
    try {
      const r = await api.updateUser(u.id, p);
      upsert(r.user);
      toast.success(okMsg);
    } catch (e) {
      toast.error(errorMessage(e), { duration: 8000 });
    }
  };

  const remove = async () => {
    if (dialog?.kind !== 'delete') return;
    setDeleting(true);
    setDeleteError('');
    try {
      await api.deleteUser(dialog.user.id);
      setUsers((list) => (list ?? []).filter((x) => x.id !== dialog.user.id));
      toast.success(`${dialog.user.displayName}(@${dialog.user.username}) 사용자를 삭제했습니다`);
      setDialog(null);
    } catch (e) {
      setDeleteError(errorMessage(e));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">사용자 관리</h1>
          <p className="text-sm text-muted-foreground">계정을 발급하고 역할·사용 여부를 관리합니다.</p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <PlusIcon /> 사용자 추가
        </Button>
      </div>

      <Alert variant="info">
        <ShieldCheckIcon />
        <AlertTitle>매물 내용은 볼 수 없습니다</AlertTitle>
        <AlertDescription>관리자는 다른 사용자의 매물 내용·사진·API 키를 볼 수 없습니다. 표에는 삭제 상태가 아닌 매물의 개수만 표시됩니다.</AlertDescription>
      </Alert>

      {loadError ? (
        <Alert variant="destructive">
          <AlertTitle>사용자 목록을 불러오지 못했습니다</AlertTitle>
          <AlertDescription>
            <p>{loadError}</p>
            <Button size="sm" variant="outline" onClick={load}>
              다시 시도
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      <Card className="gap-0 overflow-hidden py-0">
        <CardContent className="p-0">
          {users === null && !loadError ? (
            <div className="flex flex-col gap-3 p-4" aria-busy="true" aria-label="불러오는 중">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead className="pl-4">아이디</TableHead>
                  <TableHead>이름</TableHead>
                  <TableHead>역할</TableHead>
                  <TableHead>상태</TableHead>
                  <TableHead className="hidden text-right sm:table-cell">매물</TableHead>
                  <TableHead className="hidden md:table-cell">가입일</TableHead>
                  <TableHead className="hidden lg:table-cell">마지막 로그인</TableHead>
                  <TableHead className="w-12 pr-4">
                    <span className="sr-only">동작</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(users ?? []).map((u) => {
                  const blocked = guard(u);
                  const isMe = u.id === me.id;
                  return (
                    <TableRow key={u.id} className={u.disabled ? 'text-muted-foreground' : undefined}>
                      <TableCell className="py-3 pl-4 font-medium">
                        @{u.username}
                        {isMe ? <Badge variant="outline" className="ml-2">나</Badge> : null}
                      </TableCell>
                      <TableCell className="py-3 whitespace-normal">{u.displayName}</TableCell>
                      <TableCell className="py-3">
                        <Badge variant={u.role === 'admin' ? 'info' : 'muted'}>{ROLE_LABEL[u.role]}</Badge>
                      </TableCell>
                      <TableCell className="py-3">
                        <Badge variant={u.disabled ? 'danger' : 'success'}>{u.disabled ? '비활성' : '활성'}</Badge>
                      </TableCell>
                      <TableCell className="hidden py-3 text-right tabular-nums sm:table-cell">{u.projectCount}건</TableCell>
                      <TableCell className="hidden py-3 md:table-cell">{formatDate(u.createdAt)}</TableCell>
                      <TableCell className="hidden py-3 lg:table-cell">{u.lastLoginAt ? formatDateTime(u.lastLoginAt) : '없음'}</TableCell>
                      <TableCell className="py-3 pr-4">
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon-sm" aria-label={`@${u.username} 동작 메뉴`}>
                              <MoreHorizontalIcon />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="w-56">
                            <DropdownMenuItem onSelect={() => setDialog({ kind: 'rename', user: u })}>
                              <PencilIcon /> 이름 수정
                            </DropdownMenuItem>
                            <DropdownMenuItem onSelect={() => setDialog({ kind: 'password', user: u })}>
                              <KeyRoundIcon /> 임시 비밀번호 재설정
                            </DropdownMenuItem>
                            <DropdownMenuSeparator />
                            {blocked ? <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">{blocked}</DropdownMenuLabel> : null}
                            <DropdownMenuItem
                              disabled={!!blocked && !u.disabled}
                              onSelect={() => void patch(u, { disabled: !u.disabled }, u.disabled ? '사용자를 활성화했습니다' : '사용자를 비활성화했습니다')}
                            >
                              {u.disabled ? <UserCheckIcon /> : <UserXIcon />} {u.disabled ? '활성화' : '비활성화'}
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              disabled={!!blocked}
                              onSelect={() => void patch(u, { role: u.role === 'admin' ? 'user' : 'admin' }, u.role === 'admin' ? '일반 사용자로 변경했습니다' : '관리자로 변경했습니다')}
                            >
                              {u.role === 'admin' ? <ShieldIcon /> : <ShieldCheckIcon />} {u.role === 'admin' ? '일반 사용자로 변경' : '관리자로 변경'}
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              variant="destructive"
                              disabled={!!blocked}
                              onSelect={() => {
                                setDeleteError('');
                                setDialog({ kind: 'delete', user: u });
                              }}
                            >
                              <Trash2Icon /> 삭제
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <CreateUserDialog open={createOpen} onOpenChange={setCreateOpen} onCreated={(u) => setUsers((list) => [...(list ?? []), u])} />
      <RenameDialog user={dialog?.kind === 'rename' ? dialog.user : null} onClose={() => setDialog(null)} onSaved={upsert} />
      <ResetPasswordDialog user={dialog?.kind === 'password' ? dialog.user : null} onClose={() => setDialog(null)} onSaved={upsert} />

      <AlertDialog open={dialog?.kind === 'delete'} onOpenChange={(o) => !o && !deleting && setDialog(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>사용자를 삭제할까요?</AlertDialogTitle>
            <AlertDialogDescription>
              {dialog?.user.displayName}(@{dialog?.user.username}) 계정을 삭제하면 이 사용자의 <strong>모든 매물과 업로드한 사진도 함께 지워지며</strong> 되돌릴 수 없습니다. 계정만 막으려면 ‘비활성화’를 사용하세요.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {deleteError ? (
            <Alert variant="destructive">
              <CircleAlertIcon />
              <AlertDescription>{deleteError}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>취소</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              disabled={deleting}
              onClick={(e) => {
                e.preventDefault();
                void remove();
              }}
            >
              {deleting ? <Loader2Icon className="animate-spin" /> : null} 사용자와 매물 삭제
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
