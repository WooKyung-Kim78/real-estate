import * as React from 'react';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './components/ui/alert-dialog';

/** 의존성 없는 해시 라우터: #/login, #/listings, #/listings/:id, #/settings, #/admin/users */
export type Route =
  | { name: 'login' }
  | { name: 'listings' }
  | { name: 'editor'; id: string }
  | { name: 'settings' }
  | { name: 'admin-users' }
  | { name: 'not-found' };

const DEFAULT_PATH = '/listings';

const readPath = (): string => {
  const raw = window.location.hash.replace(/^#/, '').split('?')[0].replace(/\/+$/, '');
  return raw.startsWith('/') ? raw : DEFAULT_PATH;
};

export function parseRoute(path: string): Route {
  const parts = path.split('/').filter(Boolean).map(decodeURIComponent);
  if (parts.length === 0) return { name: 'listings' };
  if (parts[0] === 'login' && parts.length === 1) return { name: 'login' };
  if (parts[0] === 'listings' && parts.length === 1) return { name: 'listings' };
  if (parts[0] === 'listings' && parts.length === 2) return { name: 'editor', id: parts[1] };
  if (parts[0] === 'settings' && parts.length === 1) return { name: 'settings' };
  if (parts[0] === 'admin' && parts[1] === 'users' && parts.length === 2) return { name: 'admin-users' };
  return { name: 'not-found' };
}

export const paths = {
  login: '/login',
  listings: '/listings',
  editor: (id: string) => `/listings/${encodeURIComponent(id)}`,
  settings: '/settings',
  adminUsers: '/admin/users',
};

export const href = (path: string) => `#${path}`;

interface RouterValue {
  path: string;
  route: Route;
  navigate: (to: string, opts?: { replace?: boolean }) => void;
  /** 저장하지 않은 변경이 있는 동안 true 로 두면 다른 화면으로 이동할 때 확인창을 띄운다 */
  setBlocking: (blocking: boolean) => void;
}

const RouterContext = React.createContext<RouterValue | null>(null);

export const useRouter = (): RouterValue => {
  const v = React.useContext(RouterContext);
  if (!v) throw new Error('RouterProvider 밖에서 useRouter 를 쓸 수 없습니다');
  return v;
};

export function useBlocker(when: boolean) {
  const { setBlocking } = useRouter();
  React.useEffect(() => {
    setBlocking(when);
    return () => setBlocking(false);
  }, [when, setBlocking]);
  React.useEffect(() => {
    if (!when) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [when]);
}

export const RouterProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [path, setPath] = React.useState(readPath);
  const [pending, setPending] = React.useState<string | null>(null);
  const committed = React.useRef(path);
  const blocking = React.useRef(false);

  React.useEffect(() => {
    const onHashChange = () => {
      const next = readPath();
      if (next === committed.current) return;
      if (blocking.current) {
        // 이동을 되돌리고 확인을 받는다
        window.history.replaceState(null, '', href(committed.current));
        setPending(next);
        return;
      }
      committed.current = next;
      setPath(next);
    };
    window.addEventListener('hashchange', onHashChange);
    // 화면 안의 링크는 주소를 바꾸기 전에 막아 기록이 중복되지 않게 한다
    const onClick = (e: MouseEvent) => {
      if (!blocking.current || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = (e.target as Element | null)?.closest?.('a[href^="#/"]');
      if (!a || a.getAttribute('target') === '_blank') return;
      const next = (a.getAttribute('href') as string).slice(1);
      e.preventDefault();
      if (next !== committed.current) setPending(next);
    };
    document.addEventListener('click', onClick);
    return () => {
      window.removeEventListener('hashchange', onHashChange);
      document.removeEventListener('click', onClick);
    };
  }, []);

  const navigate = React.useCallback((to: string, opts?: { replace?: boolean }) => {
    const next = to.startsWith('/') ? to : `/${to}`;
    if (next === committed.current) return;
    if (blocking.current) return setPending(next);
    if (opts?.replace) window.location.replace(href(next));
    else window.location.hash = next;
  }, []);

  const setBlocking = React.useCallback((b: boolean) => {
    blocking.current = b;
  }, []);

  const value = React.useMemo<RouterValue>(() => ({ path, route: parseRoute(path), navigate, setBlocking }), [path, navigate, setBlocking]);

  const leave = () => {
    const next = pending;
    blocking.current = false;
    setPending(null);
    if (next) window.location.hash = next;
  };

  return (
    <RouterContext.Provider value={value}>
      {children}
      <AlertDialog open={pending !== null} onOpenChange={(o) => !o && setPending(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>저장하지 않은 변경이 있습니다</AlertDialogTitle>
            <AlertDialogDescription>이 화면을 떠나면 저장하지 않은 변경 내용이 사라집니다. 이동할까요?</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>계속 편집</AlertDialogCancel>
            <AlertDialogAction onClick={leave}>저장하지 않고 이동</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </RouterContext.Provider>
  );
};
