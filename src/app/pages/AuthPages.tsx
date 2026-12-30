import * as React from 'react';
import { Building2Icon, Loader2Icon } from 'lucide-react';
import { api, ApiError } from '../api';
import { useAuth } from '../auth';
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert';
import { Button } from '../components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../components/ui/card';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { ChangePasswordForm } from '../components/ChangePasswordForm';
import type { SessionUser } from '../../lib/app-types';

const Centered: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="flex min-h-dvh items-center justify-center bg-muted/40 p-4">
    <div className="flex w-full max-w-sm flex-col gap-6">
      <div className="flex flex-col items-center gap-2 text-center">
        <div className="flex size-11 items-center justify-center rounded-xl bg-primary text-primary-foreground" aria-hidden>
          <Building2Icon className="size-6" />
        </div>
        <h1 className="text-lg font-semibold">부동산 매물 쇼츠 제작기</h1>
      </div>
      {children}
    </div>
  </div>
);

export const LoginPage: React.FC<{ onLoggedIn: (user: SessionUser) => void; notice?: string }> = ({ onLoggedIn, notice }) => {
  const [username, setUsername] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!username.trim() || !password) return setError('아이디와 비밀번호를 입력하세요');
    setBusy(true);
    setError('');
    try {
      const r = await api.login(username.trim(), password);
      setPassword('');
      onLoggedIn(r.user);
    } catch (err) {
      if (err instanceof ApiError) setError(err.code === 'INVALID_CREDENTIALS' && !err.message ? '아이디 또는 비밀번호가 올바르지 않습니다' : err.message);
      else setError('서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Centered>
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">로그인</CardTitle>
          <CardDescription>발급받은 아이디와 비밀번호로 로그인하세요.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
            {notice ? (
              <Alert variant="info">
                <AlertDescription>{notice}</AlertDescription>
              </Alert>
            ) : null}
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="login-username">아이디</Label>
              <Input id="login-username" autoFocus autoComplete="username" autoCapitalize="none" spellCheck={false} value={username} onChange={(e) => setUsername(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="login-password">비밀번호</Label>
              <Input id="login-password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            {error ? (
              <Alert variant="destructive">
                <AlertTitle>로그인하지 못했습니다</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            ) : null}
            <Button type="submit" disabled={busy} className="w-full">
              {busy ? <Loader2Icon className="animate-spin" /> : null}
              로그인
            </Button>
          </form>
        </CardContent>
      </Card>
    </Centered>
  );
};

/** 관리자가 발급한 임시 비밀번호로 로그인한 경우: 비밀번호를 바꾸기 전에는 다른 화면을 쓸 수 없다 */
export const ForcePasswordChangePage: React.FC<{ onChanged: (user: SessionUser) => void }> = ({ onChanged }) => {
  const { user, logout } = useAuth();
  return (
    <Centered>
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">비밀번호를 변경하세요</CardTitle>
          <CardDescription>{user.displayName}님은 임시 비밀번호로 로그인했습니다. 새 비밀번호를 설정한 뒤에 사용할 수 있습니다.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <ChangePasswordForm onChanged={onChanged} submitLabel="변경하고 시작하기" />
          <Button variant="ghost" size="sm" onClick={() => void logout()}>
            로그아웃
          </Button>
        </CardContent>
      </Card>
    </Centered>
  );
};
