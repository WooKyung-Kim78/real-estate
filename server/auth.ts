import crypto from 'node:crypto';
import { passwordProblem, USERNAME_RE, type AdminUser, type Role, type SessionUser } from '../src/lib/app-types';
import type { Db } from './db';
import { nowIso } from './db';
import { dummyHash, hashPassword, randomToken, sha256Hex, verifyPassword } from './password';

export class AuthError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    public readonly status = 400,
    public readonly retryAfterSec?: number,
  ) {
    super(message);
    this.name = 'AuthError';
  }
}

interface UserRow {
  id: string;
  username: string;
  display_name: string;
  role: Role;
  password_hash: string;
  must_change_password: number;
  disabled: number;
  created_at: string;
  last_login_at: string | null;
}

export interface AuthOptions {
  now?: () => Date;
  /** 세션 유휴 만료 (마지막 사용 후), 기본 7일 */
  sessionIdleMs?: number;
  /** 세션 절대 만료 (생성 후), 기본 30일 */
  sessionMaxMs?: number;
  maxFailures?: number;
  lockMs?: number;
  hashParams?: Parameters<typeof hashPassword>[1];
}

const toSession = (u: UserRow): SessionUser => ({ id: u.id, username: u.username, displayName: u.display_name, role: u.role, mustChangePassword: !!u.must_change_password });

export class AuthService {
  private readonly now: () => Date;
  private readonly idleMs: number;
  private readonly maxMs: number;
  private readonly maxFailures: number;
  private readonly lockMs: number;
  private readonly failures = new Map<string, { count: number; lockedUntil: number; last: number }>();

  constructor(
    private readonly db: Db,
    private readonly opts: AuthOptions = {},
  ) {
    this.now = opts.now ?? (() => new Date());
    this.idleMs = opts.sessionIdleMs ?? 7 * 86_400_000;
    this.maxMs = opts.sessionMaxMs ?? 30 * 86_400_000;
    this.maxFailures = opts.maxFailures ?? 5;
    this.lockMs = opts.lockMs ?? 15 * 60_000;
  }

  // ---------- 사용자 ----------
  private row(id: string): UserRow | undefined {
    return this.db.prepare('SELECT * FROM users WHERE id = ?').get(id) as UserRow | undefined;
  }
  private byUsername(username: string): UserRow | undefined {
    return this.db.prepare('SELECT * FROM users WHERE username = ?').get(username.trim().toLowerCase()) as UserRow | undefined;
  }
  getUser(id: string): SessionUser | null {
    const r = this.row(id);
    return r ? toSession(r) : null;
  }
  userCount(): number {
    return (this.db.prepare('SELECT COUNT(*) AS n FROM users').get() as { n: number }).n;
  }
  private enabledAdminCount(excludeId?: string): number {
    return (this.db.prepare("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND disabled=0 AND id != ?").get(excludeId ?? '') as { n: number }).n;
  }

  async createUser(input: { username: string; displayName: string; password: string; role: Role; mustChangePassword?: boolean }): Promise<SessionUser> {
    const username = input.username.trim().toLowerCase();
    if (!USERNAME_RE.test(username)) throw new AuthError('INVALID_USERNAME', '아이디는 영문 소문자·숫자·._- 3~32자이며 영문/숫자로 시작해야 합니다');
    const problem = passwordProblem(input.password);
    if (problem) throw new AuthError('WEAK_PASSWORD', problem);
    const displayName = input.displayName.trim().slice(0, 40) || username;
    if (input.role !== 'admin' && input.role !== 'user') throw new AuthError('INVALID_ROLE', '역할이 올바르지 않습니다');
    if (this.byUsername(username)) throw new AuthError('USERNAME_TAKEN', '이미 사용 중인 아이디입니다', 409);
    const id = 'u_' + crypto.randomBytes(9).toString('hex');
    this.db
      .prepare('INSERT INTO users (id, username, display_name, role, password_hash, must_change_password, disabled, created_at) VALUES (?,?,?,?,?,?,0,?)')
      .run(id, username, displayName, input.role, await hashPassword(input.password, this.opts.hashParams), input.mustChangePassword ? 1 : 0, nowIso(this.now()));
    return toSession(this.row(id)!);
  }

  listUsers(): AdminUser[] {
    const rows = this.db
      .prepare(
        `SELECT u.*, (SELECT COUNT(*) FROM projects p WHERE p.owner_id = u.id AND p.workflow_status != 'deleted') AS project_count FROM users u ORDER BY u.created_at, u.username`,
      )
      .all() as unknown as (UserRow & { project_count: number })[];
    return rows.map((r) => this.toAdmin(r, r.project_count));
  }
  private toAdmin(r: UserRow, projectCount: number): AdminUser {
    return { id: r.id, username: r.username, displayName: r.display_name, role: r.role, disabled: !!r.disabled, createdAt: r.created_at, lastLoginAt: r.last_login_at ?? undefined, projectCount };
  }
  adminView(id: string): AdminUser | null {
    return this.listUsers().find((u) => u.id === id) ?? null;
  }

  /** 관리자의 사용자 수정. 자기 자신과 마지막 관리자에 대한 위험 동작은 막는다. */
  async updateUser(actorId: string, id: string, patch: { displayName?: string; role?: Role; disabled?: boolean; password?: string }): Promise<AdminUser> {
    const target = this.row(id);
    if (!target) throw new AuthError('NOT_FOUND', '사용자를 찾을 수 없습니다', 404);
    if (patch.role !== undefined && patch.role !== 'admin' && patch.role !== 'user') throw new AuthError('INVALID_ROLE', '역할이 올바르지 않습니다');
    const demoting = patch.role === 'user' && target.role === 'admin';
    const disabling = patch.disabled === true && !target.disabled;
    if (id === actorId && (demoting || disabling)) throw new AuthError('SELF_ACTION', '자기 자신의 권한을 낮추거나 계정을 비활성화할 수 없습니다', 409);
    if ((demoting || disabling) && target.role === 'admin' && this.enabledAdminCount(id) === 0) throw new AuthError('LAST_ADMIN', '마지막 관리자는 비활성화하거나 일반 사용자로 바꿀 수 없습니다', 409);
    if (patch.password !== undefined) {
      const problem = passwordProblem(patch.password);
      if (problem) throw new AuthError('WEAK_PASSWORD', problem);
    }
    if (patch.displayName !== undefined) this.db.prepare('UPDATE users SET display_name = ? WHERE id = ?').run(patch.displayName.trim().slice(0, 40) || target.username, id);
    if (patch.role !== undefined) this.db.prepare('UPDATE users SET role = ? WHERE id = ?').run(patch.role, id);
    if (patch.disabled !== undefined) this.db.prepare('UPDATE users SET disabled = ? WHERE id = ?').run(patch.disabled ? 1 : 0, id);
    if (patch.password !== undefined) {
      // 관리자가 정한 임시 비밀번호: 다음 로그인에서 반드시 바꾸게 하고 기존 세션은 모두 끊는다
      this.db.prepare('UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?').run(await hashPassword(patch.password, this.opts.hashParams), id);
    }
    if (patch.password !== undefined || disabling || demoting) this.destroyAllSessions(id);
    return this.adminView(id)!;
  }

  deleteUser(actorId: string, id: string): void {
    const target = this.row(id);
    if (!target) throw new AuthError('NOT_FOUND', '사용자를 찾을 수 없습니다', 404);
    if (id === actorId) throw new AuthError('SELF_ACTION', '자기 자신은 삭제할 수 없습니다', 409);
    if (target.role === 'admin' && this.enabledAdminCount(id) === 0) throw new AuthError('LAST_ADMIN', '마지막 관리자는 삭제할 수 없습니다', 409);
    this.db.prepare('DELETE FROM users WHERE id = ?').run(id); // 세션·키·설정·매물은 ON DELETE CASCADE
  }

  /** 서버 시작 시 사용자가 한 명도 없으면 환경 변수로 첫 관리자를 만든다 (기본 비밀번호는 두지 않는다) */
  async ensureBootstrapAdmin(env: Record<string, string | undefined>): Promise<{ created: boolean; reason?: string }> {
    if (this.userCount() > 0) return { created: false };
    const username = (env.ADMIN_USERNAME ?? 'admin').trim().toLowerCase();
    const password = env.ADMIN_INITIAL_PASSWORD ?? '';
    if (!password) return { created: false, reason: '사용자가 없습니다. 환경 변수 ADMIN_INITIAL_PASSWORD(와 선택적으로 ADMIN_USERNAME)를 설정하고 서버를 다시 시작하면 첫 관리자가 만들어집니다.' };
    const problem = passwordProblem(password);
    if (problem) return { created: false, reason: `ADMIN_INITIAL_PASSWORD 가 정책에 맞지 않습니다: ${problem}` };
    await this.createUser({ username, displayName: '관리자', password, role: 'admin', mustChangePassword: true });
    return { created: true };
  }

  // ---------- 로그인·세션 ----------
  private limiterKeys(ip: string, username: string) {
    return [{ key: `u:${username}|${ip}`, max: this.maxFailures }, { key: `ip:${ip}`, max: this.maxFailures * 6 }];
  }
  private checkLocked(ip: string, username: string) {
    const t = this.now().getTime();
    for (const { key } of this.limiterKeys(ip, username)) {
      const f = this.failures.get(key);
      if (f && f.lockedUntil > t) throw new AuthError('RATE_LIMITED', '로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요', 429, Math.ceil((f.lockedUntil - t) / 1000));
    }
  }
  private recordFailure(ip: string, username: string) {
    const t = this.now().getTime();
    for (const { key, max } of this.limiterKeys(ip, username)) {
      const f = this.failures.get(key);
      const fresh = !f || t - f.last > this.lockMs;
      const count = (fresh ? 0 : f!.count) + 1;
      this.failures.set(key, { count, last: t, lockedUntil: count >= max ? t + this.lockMs : 0 });
    }
    if (this.failures.size > 5000) for (const [k, v] of this.failures) if (t - v.last > this.lockMs) this.failures.delete(k);
  }

  async authenticate(usernameRaw: string, password: string, ip: string): Promise<SessionUser> {
    const username = usernameRaw.trim().toLowerCase();
    this.checkLocked(ip, username);
    const user = this.byUsername(username);
    // 아이디가 없어도 같은 비용으로 검증해 응답 시간으로 아이디 존재 여부를 알아내지 못하게 한다
    const ok = await verifyPassword(password, user?.password_hash ?? (await dummyHash()));
    if (!user || !ok) {
      this.recordFailure(ip, username);
      throw new AuthError('INVALID_CREDENTIALS', '아이디 또는 비밀번호가 올바르지 않습니다', 401);
    }
    if (user.disabled) throw new AuthError('ACCOUNT_DISABLED', '비활성화된 계정입니다. 관리자에게 문의하세요', 403);
    for (const { key } of this.limiterKeys(ip, username)) if (key.startsWith('u:')) this.failures.delete(key);
    this.db.prepare('UPDATE users SET last_login_at = ? WHERE id = ?').run(nowIso(this.now()), user.id);
    return toSession(this.row(user.id)!);
  }

  createSession(userId: string): { token: string; expiresAt: Date } {
    const token = randomToken(32);
    const now = this.now();
    const expiresAt = new Date(now.getTime() + this.idleMs);
    this.db.prepare('INSERT INTO sessions (id_hash, user_id, created_at, expires_at, last_seen_at) VALUES (?,?,?,?,?)').run(sha256Hex(token), userId, nowIso(now), nowIso(expiresAt), nowIso(now));
    return { token, expiresAt };
  }

  /** 세션 토큰으로 사용자를 찾는다. 토큰 원문은 저장하지 않고 해시만 비교한다. 만료·비활성 계정은 null. */
  getSession(token: string | undefined): SessionUser | null {
    if (!token || token.length < 20 || token.length > 128) return null;
    const idHash = sha256Hex(token);
    const s = this.db.prepare('SELECT * FROM sessions WHERE id_hash = ?').get(idHash) as { user_id: string; created_at: string; expires_at: string; last_seen_at: string } | undefined;
    if (!s) return null;
    const now = this.now();
    if (Date.parse(s.expires_at) <= now.getTime() || now.getTime() - Date.parse(s.created_at) > this.maxMs) {
      this.db.prepare('DELETE FROM sessions WHERE id_hash = ?').run(idHash);
      return null;
    }
    const u = this.row(s.user_id);
    if (!u || u.disabled) return null;
    if (now.getTime() - Date.parse(s.last_seen_at) > 3_600_000) {
      this.db.prepare('UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id_hash = ?').run(nowIso(now), nowIso(new Date(now.getTime() + this.idleMs)), idHash);
    }
    return toSession(u);
  }

  destroySession(token: string | undefined): void {
    if (token) this.db.prepare('DELETE FROM sessions WHERE id_hash = ?').run(sha256Hex(token));
  }
  destroyAllSessions(userId: string, exceptToken?: string): void {
    if (exceptToken) this.db.prepare('DELETE FROM sessions WHERE user_id = ? AND id_hash != ?').run(userId, sha256Hex(exceptToken));
    else this.db.prepare('DELETE FROM sessions WHERE user_id = ?').run(userId);
  }
  purgeExpiredSessions(): number {
    return Number(this.db.prepare('DELETE FROM sessions WHERE expires_at <= ?').run(nowIso(this.now())).changes);
  }

  async changePassword(userId: string, current: string, next: string, keepToken?: string): Promise<SessionUser> {
    const u = this.row(userId);
    if (!u) throw new AuthError('NOT_FOUND', '사용자를 찾을 수 없습니다', 404);
    if (!(await verifyPassword(current, u.password_hash))) throw new AuthError('INVALID_CREDENTIALS', '현재 비밀번호가 올바르지 않습니다', 401);
    const problem = passwordProblem(next);
    if (problem) throw new AuthError('WEAK_PASSWORD', problem);
    if (current === next) throw new AuthError('SAME_PASSWORD', '새 비밀번호는 현재 비밀번호와 달라야 합니다');
    this.db.prepare('UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?').run(await hashPassword(next, this.opts.hashParams), userId);
    this.destroyAllSessions(userId, keepToken); // 다른 기기의 세션은 끊는다
    return toSession(this.row(userId)!);
  }
}
