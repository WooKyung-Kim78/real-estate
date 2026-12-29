import * as React from 'react';
import type { SessionUser } from '../lib/app-types';
import { api, ApiError, setUnauthorizedHandler } from './api';
import { AuthContext } from './auth';
import { AppShell } from './components/AppShell';
import { Toaster } from './components/ui/sonner';
import { Alert, AlertDescription, AlertTitle } from './components/ui/alert';
import { Button } from './components/ui/button';
import { Skeleton } from './components/ui/skeleton';
import { AdminUsersPage } from './pages/AdminUsersPage';
import { ForcePasswordChangePage, LoginPage } from './pages/AuthPages';
import { EditorPage } from './pages/EditorPage';
import { ListingsPage } from './pages/ListingsPage';
import { SettingsPage } from './pages/SettingsPage';
import { href, paths, RouterProvider, useRouter } from './router';

type Session = { status: 'loading' } | { status: 'anonymous'; notice?: string } | { status: 'authed'; user: SessionUser };

const NotFound: React.FC = () => (
  <Alert>
    <AlertTitle>찾을 수 없는 화면입니다</AlertTitle>
    <AlertDescription>
      <Button size="sm" variant="outline" asChild>
        <a href={href(paths.listings)}>내 매물로 이동</a>
      </Button>
    </AlertDescription>
  </Alert>
);

const Forbidden: React.FC = () => (
  <Alert variant="destructive">
    <AlertTitle>권한이 없습니다</AlertTitle>
    <AlertDescription>
      <p>관리자만 사용할 수 있는 화면입니다.</p>
      <Button size="sm" variant="outline" asChild>
        <a href={href(paths.listings)}>내 매물로 이동</a>
      </Button>
    </AlertDescription>
  </Alert>
);

const Screens: React.FC<{ user: SessionUser }> = ({ user }) => {
  const { route, navigate } = useRouter();

  React.useEffect(() => {
    if (route.name === 'login') navigate(paths.listings, { replace: true });
  }, [route.name, navigate]);

  let page: React.ReactNode;
  switch (route.name) {
    case 'editor':
      page = <EditorPage key={route.id} id={route.id} />;
      break;
    case 'settings':
      page = <SettingsPage />;
      break;
    case 'admin-users':
      page = user.role === 'admin' ? <AdminUsersPage /> : <Forbidden />;
      break;
    case 'not-found':
      page = <NotFound />;
      break;
    default:
      page = <ListingsPage />;
  }
  return <AppShell>{page}</AppShell>;
};

const Gate: React.FC = () => {
  const [session, setSession] = React.useState<Session>({ status: 'loading' });
  const wasAuthed = React.useRef(false);

  React.useEffect(() => {
    setUnauthorizedHandler(() => {
      setSession({ status: 'anonymous', notice: wasAuthed.current ? '세션이 만료되었습니다. 다시 로그인하세요.' : undefined });
    });
    api
      .me()
      .then((r) => setSession({ status: 'authed', user: r.user }))
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) setSession((s) => (s.status === 'loading' ? { status: 'anonymous' } : s));
        else setSession({ status: 'anonymous', notice: '서버에 연결할 수 없습니다. 서버가 실행 중인지 확인하세요.' });
      });
    return () => {
      setUnauthorizedHandler(undefined);
    };
  }, []);

  React.useEffect(() => {
    if (session.status === 'authed') wasAuthed.current = true;
    // 로그아웃·세션 만료 후에는 주소를 로그인으로 돌려 이전 화면 주소가 남지 않게 한다
    else if (session.status === 'anonymous' && wasAuthed.current) window.location.hash = '/login';
  }, [session]);
  const setUser = React.useCallback((user: SessionUser) => setSession({ status: 'authed', user }), []);
  const logout = React.useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* 서버 응답과 무관하게 화면은 로그인 상태를 지운다 */
    }
    setSession({ status: 'anonymous' });
  }, []);

  if (session.status === 'loading')
    return (
      <div className="flex min-h-dvh items-center justify-center" aria-busy="true" aria-label="불러오는 중">
        <Skeleton className="h-10 w-48" />
      </div>
    );

  if (session.status === 'anonymous')
    return (
      <LoginPage
        notice={session.notice}
        onLoggedIn={(user) => {
          setSession({ status: 'authed', user });
        }}
      />
    );

  const { user } = session;
  return (
    <AuthContext.Provider value={{ user, setUser, logout }}>
      {user.mustChangePassword ? <ForcePasswordChangePage onChanged={setUser} /> : <Screens user={user} />}
    </AuthContext.Provider>
  );
};

export const App: React.FC = () => (
  <RouterProvider>
    <Gate />
    <Toaster />
  </RouterProvider>
);
