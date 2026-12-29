import * as React from 'react';
import type { SessionUser } from '../lib/app-types';

export interface AuthValue {
  user: SessionUser;
  setUser: (user: SessionUser) => void;
  logout: () => Promise<void>;
}

export const AuthContext = React.createContext<AuthValue | null>(null);

export const useAuth = (): AuthValue => {
  const v = React.useContext(AuthContext);
  if (!v) throw new Error('로그인 상태 밖에서 useAuth 를 쓸 수 없습니다');
  return v;
};

export const ROLE_LABEL = { admin: '관리자', user: '일반 사용자' } as const;
