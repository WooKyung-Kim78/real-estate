import * as React from 'react';
import { Building2Icon, ChevronsUpDownIcon, CirclePlusIcon, KeyRoundIcon, LayoutListIcon, Loader2Icon, LogOutIcon, PanelLeftIcon, SettingsIcon, UsersIcon } from 'lucide-react';
import { ROLE_LABEL, useAuth } from '../auth';
import { useCreateProject } from '../hooks';
import { cn } from '../lib/utils';
import { href, paths, useRouter, type Route } from '../router';
import { ChangePasswordForm } from './ChangePasswordForm';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from './ui/dialog';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from './ui/dropdown-menu';
import { Separator } from './ui/separator';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/sheet';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from './ui/tooltip';

const SERVICE_NAME = '아파트 매물 쇼츠 제작기';

const ROUTE_TITLE: Record<Route['name'], string[]> = {
  login: ['로그인'],
  listings: ['내 매물'],
  editor: ['내 매물', '매물 편집'],
  settings: ['설정'],
  'admin-users': ['관리자', '사용자'],
  'not-found': ['찾을 수 없는 화면'],
};

const navLinkClass = (active: boolean) =>
  cn(
    'flex h-9 items-center gap-2.5 rounded-md px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-[3px] focus-visible:ring-sidebar-ring/50 [&_svg]:size-4 [&_svg]:shrink-0',
    active ? 'bg-sidebar-accent text-sidebar-accent-foreground' : 'text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground',
  );

const SidebarNav: React.FC<{ onNavigate?: () => void }> = ({ onNavigate }) => {
  const { user } = useAuth();
  const { route } = useRouter();
  const { create, busy } = useCreateProject();
  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-14 items-center gap-2.5 border-b border-sidebar-border px-4">
        <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground" aria-hidden>
          <Building2Icon className="size-4" />
        </div>
        <div className="min-w-0 leading-tight">
          <div className="truncate text-sm font-semibold">{SERVICE_NAME}</div>
          <div className="truncate text-xs text-muted-foreground">개업공인중개사 검토용</div>
        </div>
      </div>
      <nav aria-label="주 메뉴" className="flex flex-1 flex-col gap-1 overflow-y-auto p-3">
        <a href={href(paths.listings)} className={navLinkClass(route.name === 'listings' || route.name === 'editor')} aria-current={route.name === 'listings' ? 'page' : undefined} onClick={onNavigate}>
          <LayoutListIcon /> 내 매물
        </a>
        <button
          type="button"
          className={cn(navLinkClass(false), 'w-full text-left disabled:opacity-60')}
          disabled={busy}
          onClick={() => {
            onNavigate?.();
            void create();
          }}
        >
          {busy ? <Loader2Icon className="animate-spin" /> : <CirclePlusIcon />} 새 매물
        </button>
        <a href={href(paths.settings)} className={navLinkClass(route.name === 'settings')} aria-current={route.name === 'settings' ? 'page' : undefined} onClick={onNavigate}>
          <SettingsIcon /> 설정
        </a>
        {user.role === 'admin' ? (
          <>
            <Separator className="my-2 bg-sidebar-border" />
            <div className="px-3 pb-1 text-xs font-medium text-muted-foreground">관리자</div>
            <a href={href(paths.adminUsers)} className={navLinkClass(route.name === 'admin-users')} aria-current={route.name === 'admin-users' ? 'page' : undefined} onClick={onNavigate}>
              <UsersIcon /> 사용자
            </a>
          </>
        ) : null}
      </nav>
      <div className="border-t border-sidebar-border p-3 text-xs leading-relaxed text-muted-foreground">
        이 앱은 광고의 적법성이나 가격의 적정성을 보증하지 않습니다. 최종 책임은 담당 개업공인중개사에게 있습니다.
      </div>
    </div>
  );
};

const UserMenu: React.FC = () => {
  const { user, logout } = useAuth();
  const [pwOpen, setPwOpen] = React.useState(false);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="h-9 gap-2 px-2" aria-label="사용자 메뉴">
            <span className="flex size-7 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary" aria-hidden>
              {(user.displayName || user.username).slice(0, 1).toUpperCase()}
            </span>
            <span className="hidden max-w-32 truncate text-sm sm:inline">{user.displayName}</span>
            <ChevronsUpDownIcon className="size-3.5 text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-60">
          <DropdownMenuLabel className="flex flex-col gap-1.5 py-2">
            <span className="truncate">{user.displayName}</span>
            <span className="flex items-center gap-2 text-xs font-normal text-muted-foreground">
              <span className="truncate">@{user.username}</span>
              <Badge variant={user.role === 'admin' ? 'info' : 'muted'}>{ROLE_LABEL[user.role]}</Badge>
            </span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setPwOpen(true)}>
            <KeyRoundIcon /> 비밀번호 변경
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void logout()}>
            <LogOutIcon /> 로그아웃
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={pwOpen} onOpenChange={setPwOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>비밀번호 변경</DialogTitle>
            <DialogDescription>현재 비밀번호를 확인한 뒤 새 비밀번호로 바꿉니다.</DialogDescription>
          </DialogHeader>
          <ChangePasswordForm onChanged={() => setPwOpen(false)} onCancel={() => setPwOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  );
};

export const AppShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { route, path } = useRouter();
  const [desktopOpen, setDesktopOpen] = React.useState(true);
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const crumbs = ROUTE_TITLE[route.name];

  React.useEffect(() => setMobileOpen(false), [path]);

  const toggle = () => {
    if (window.matchMedia('(min-width: 768px)').matches) setDesktopOpen((v) => !v);
    else setMobileOpen(true);
  };

  return (
    <TooltipProvider delayDuration={300}>
      <div className="flex min-h-dvh w-full">
        <aside className={cn('sticky top-0 hidden h-dvh w-64 shrink-0 border-r border-sidebar-border md:block', !desktopOpen && 'md:hidden')} aria-label="사이드바">
          <SidebarNav />
        </aside>
        <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
          <SheetContent side="left" className="w-72 gap-0 p-0 sm:max-w-72 [&>button]:hidden md:hidden">
            <SheetHeader className="sr-only">
              <SheetTitle>{SERVICE_NAME}</SheetTitle>
              <SheetDescription>주 메뉴</SheetDescription>
            </SheetHeader>
            <SidebarNav onNavigate={() => setMobileOpen(false)} />
          </SheetContent>
        </Sheet>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center gap-2 border-b bg-background/90 px-3 backdrop-blur md:px-4">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="ghost" size="icon" onClick={toggle} aria-label="메뉴 열기/닫기">
                  <PanelLeftIcon />
                </Button>
              </TooltipTrigger>
              <TooltipContent>메뉴 열기/닫기</TooltipContent>
            </Tooltip>
            <Separator orientation="vertical" className="mx-1 h-5" />
            <nav aria-label="현재 위치" className="min-w-0 flex-1">
              <ol className="flex items-center gap-1.5 text-sm">
                {crumbs.map((c, i) => (
                  <li key={c} className={cn('flex items-center gap-1.5 truncate', i === crumbs.length - 1 ? 'font-medium text-foreground' : 'text-muted-foreground')} aria-current={i === crumbs.length - 1 ? 'page' : undefined}>
                    {i > 0 ? <span aria-hidden>/</span> : null}
                    {c}
                  </li>
                ))}
              </ol>
            </nav>
            <UserMenu />
          </header>
          <main className="mx-auto w-full max-w-6xl flex-1 p-4 md:p-6">{children}</main>
        </div>
      </div>
    </TooltipProvider>
  );
};
