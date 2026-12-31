"""사용자·로그인·세션 서비스. 프레임워크에 의존하지 않아 FastAPI 라우트와 NiceGUI 화면이 직접 호출할 수 있다.

메서드는 모두 동기 함수다(scrypt 해시에 약 100ms 가 든다). asyncio 코드에서는 `await asyncio.to_thread(auth.authenticate, ...)` 로 부른다.
"""

from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from realestate.lib.app_types import USERNAME_RE, AdminUser, Role, SessionUser, password_problem
from realestate.lib.jsutil import js_slice, js_trim

from .db import Db, now_iso, parse_iso
from .password import ScryptParams, dummy_hash, hash_password, random_token, sha256_hex, verify_password

_ROLES = ("admin", "user")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class AuthError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, retry_after_sec: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retry_after_sec = retry_after_sec


@dataclass(frozen=True)
class AuthOptions:
    now: Callable[[], datetime] | None = None
    session_idle_ms: int = 7 * 86_400_000  # 세션 유휴 만료 (마지막 사용 후), 기본 7일
    session_max_ms: int = 30 * 86_400_000  # 세션 절대 만료 (생성 후), 기본 30일
    max_failures: int = 5
    lock_ms: int = 15 * 60_000
    hash_params: ScryptParams | None = None


@dataclass(frozen=True)
class SessionToken:
    token: str
    expires_at: datetime


@dataclass(frozen=True)
class BootstrapResult:
    created: bool
    reason: str | None = None


@dataclass
class _Failure:
    count: int
    last: int
    locked_until: int


def _ms(d: datetime) -> int:
    return (d.astimezone(UTC) - _EPOCH) // timedelta(milliseconds=1)


def _to_session(u: sqlite3.Row) -> SessionUser:
    return SessionUser(
        id=u["id"],
        username=u["username"],
        displayName=u["display_name"],
        role=u["role"],
        mustChangePassword=bool(u["must_change_password"]),
    )


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(self, db: Db, opts: AuthOptions | None = None) -> None:
        o = opts or AuthOptions()
        self._db = db
        self._hash_params = o.hash_params
        self._now = o.now or _utcnow
        self._idle_ms = o.session_idle_ms
        self._max_ms = o.session_max_ms
        self._max_failures = o.max_failures
        self._lock_ms = o.lock_ms
        self._failures: dict[str, _Failure] = {}

    def _hash(self, password: str) -> str:
        return hash_password(password, self._hash_params) if self._hash_params else hash_password(password)

    # ---------- 사용자 ----------
    def _row(self, id: str) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM users WHERE id = ?", (id,)).fetchone()  # type: ignore[no-any-return]

    def _by_username(self, username: str) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM users WHERE username = ?", (js_trim(username).lower(),)).fetchone()  # type: ignore[no-any-return]

    def get_user(self, id: str) -> SessionUser | None:
        r = self._row(id)
        return _to_session(r) if r else None

    def user_count(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"])

    def _enabled_admin_count(self, exclude_id: str | None = None) -> int:
        return int(
            self._db.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND disabled=0 AND id != ?", (exclude_id or "",)
            ).fetchone()["n"]
        )

    def create_user(self, username: str, display_name: str, password: str, role: Role, must_change_password: bool = False) -> SessionUser:
        name = js_trim(username).lower()
        if not USERNAME_RE.search(name):
            raise AuthError("INVALID_USERNAME", "아이디는 영문 소문자·숫자·._- 3~32자이며 영문/숫자로 시작해야 합니다")
        problem = password_problem(password)
        if problem:
            raise AuthError("WEAK_PASSWORD", problem)
        shown = js_slice(js_trim(display_name), 0, 40) or name
        if role not in _ROLES:
            raise AuthError("INVALID_ROLE", "역할이 올바르지 않습니다")
        if self._by_username(name):
            raise AuthError("USERNAME_TAKEN", "이미 사용 중인 아이디입니다", 409)
        id = "u_" + secrets.token_hex(9)
        try:
            self._db.execute(
                "INSERT INTO users (id, username, display_name, role, password_hash, must_change_password, disabled, created_at) VALUES (?,?,?,?,?,?,0,?)",
                (id, name, shown, role, self._hash(password), 1 if must_change_password else 0, now_iso(self._now())),
            )
        except sqlite3.IntegrityError:
            raise AuthError("USERNAME_TAKEN", "이미 사용 중인 아이디입니다", 409) from None
        row = self._row(id)
        assert row is not None
        return _to_session(row)

    def list_users(self) -> list[AdminUser]:
        rows = self._db.execute(
            "SELECT u.*, (SELECT COUNT(*) FROM projects p WHERE p.owner_id = u.id AND p.workflow_status != 'deleted') AS project_count "
            "FROM users u ORDER BY u.created_at, u.username"
        ).fetchall()
        return [self._to_admin(r, int(r["project_count"])) for r in rows]

    @staticmethod
    def _to_admin(r: sqlite3.Row, project_count: int) -> AdminUser:
        return AdminUser(
            id=r["id"],
            username=r["username"],
            displayName=r["display_name"],
            role=r["role"],
            disabled=bool(r["disabled"]),
            createdAt=r["created_at"],
            lastLoginAt=r["last_login_at"],
            projectCount=project_count,
        )

    def admin_view(self, id: str) -> AdminUser | None:
        return next((u for u in self.list_users() if u.id == id), None)

    def update_user(
        self,
        actor_id: str,
        id: str,
        *,
        display_name: str | None = None,
        role: Role | None = None,
        disabled: bool | None = None,
        password: str | None = None,
    ) -> AdminUser:
        """관리자의 사용자 수정. 자기 자신과 마지막 관리자에 대한 위험 동작은 막는다. 넘기지 않은(None) 항목은 바꾸지 않는다."""
        target = self._row(id)
        if target is None:
            raise AuthError("NOT_FOUND", "사용자를 찾을 수 없습니다", 404)
        if role is not None and role not in _ROLES:
            raise AuthError("INVALID_ROLE", "역할이 올바르지 않습니다")
        demoting = role == "user" and target["role"] == "admin"
        disabling = disabled is True and not target["disabled"]
        if id == actor_id and (demoting or disabling):
            raise AuthError("SELF_ACTION", "자기 자신의 권한을 낮추거나 계정을 비활성화할 수 없습니다", 409)
        if (demoting or disabling) and target["role"] == "admin" and self._enabled_admin_count(id) == 0:
            raise AuthError("LAST_ADMIN", "마지막 관리자는 비활성화하거나 일반 사용자로 바꿀 수 없습니다", 409)
        if password is not None:
            problem = password_problem(password)
            if problem:
                raise AuthError("WEAK_PASSWORD", problem)
        if display_name is not None:
            self._db.execute(
                "UPDATE users SET display_name = ? WHERE id = ?", (js_slice(js_trim(display_name), 0, 40) or target["username"], id)
            )
        if role is not None:
            self._db.execute("UPDATE users SET role = ? WHERE id = ?", (role, id))
        if disabled is not None:
            self._db.execute("UPDATE users SET disabled = ? WHERE id = ?", (1 if disabled else 0, id))
        if password is not None:
            # 관리자가 정한 임시 비밀번호: 다음 로그인에서 반드시 바꾸게 하고 기존 세션은 모두 끊는다
            self._db.execute("UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?", (self._hash(password), id))
        if password is not None or disabling or demoting:
            self.destroy_all_sessions(id)
        view = self.admin_view(id)
        assert view is not None
        return view

    def delete_user(self, actor_id: str, id: str) -> None:
        target = self._row(id)
        if target is None:
            raise AuthError("NOT_FOUND", "사용자를 찾을 수 없습니다", 404)
        if id == actor_id:
            raise AuthError("SELF_ACTION", "자기 자신은 삭제할 수 없습니다", 409)
        if target["role"] == "admin" and self._enabled_admin_count(id) == 0:
            raise AuthError("LAST_ADMIN", "마지막 관리자는 삭제할 수 없습니다", 409)
        self._db.execute("DELETE FROM users WHERE id = ?", (id,))  # 세션·키·설정·매물은 ON DELETE CASCADE

    def ensure_bootstrap_admin(self, env: Mapping[str, str | None]) -> BootstrapResult:
        """서버 시작 시 사용자가 한 명도 없으면 환경 변수로 첫 관리자를 만든다 (기본 비밀번호는 두지 않는다)"""
        if self.user_count() > 0:
            return BootstrapResult(False)
        username = js_trim(env.get("ADMIN_USERNAME") or "admin").lower()
        password = env.get("ADMIN_INITIAL_PASSWORD") or ""
        if not password:
            return BootstrapResult(
                False,
                "사용자가 없습니다. 환경 변수 ADMIN_INITIAL_PASSWORD(와 선택적으로 ADMIN_USERNAME)를 설정하고 서버를 다시 시작하면 첫 관리자가 만들어집니다.",
            )
        problem = password_problem(password)
        if problem:
            return BootstrapResult(False, f"ADMIN_INITIAL_PASSWORD 가 정책에 맞지 않습니다: {problem}")
        self.create_user(username, "관리자", password, "admin", must_change_password=True)
        return BootstrapResult(True)

    # ---------- 로그인·세션 ----------
    def _limiter_keys(self, ip: str, username: str) -> list[tuple[str, int]]:
        return [(f"u:{username}|{ip}", self._max_failures), (f"ip:{ip}", self._max_failures * 6)]

    def _check_locked(self, ip: str, username: str) -> None:
        t = _ms(self._now())
        for key, _ in self._limiter_keys(ip, username):
            f = self._failures.get(key)
            if f and f.locked_until > t:
                raise AuthError(
                    "RATE_LIMITED", "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요", 429, -(-(f.locked_until - t) // 1000)
                )

    def _record_failure(self, ip: str, username: str) -> None:
        t = _ms(self._now())
        for key, mx in self._limiter_keys(ip, username):
            f = self._failures.get(key)
            fresh = f is None or t - f.last > self._lock_ms
            count = (0 if fresh or f is None else f.count) + 1
            self._failures[key] = _Failure(count, t, t + self._lock_ms if count >= mx else 0)
        if len(self._failures) > 5000:
            for k in [k for k, v in self._failures.items() if t - v.last > self._lock_ms]:
                del self._failures[k]

    def authenticate(self, username_raw: str, password: str, ip: str) -> SessionUser:
        username = js_trim(username_raw).lower()
        self._check_locked(ip, username)
        user = self._by_username(username)
        # 아이디가 없어도 같은 비용으로 검증해 응답 시간으로 아이디 존재 여부를 알아내지 못하게 한다
        ok = verify_password(password, user["password_hash"] if user else dummy_hash())
        if user is None or not ok:
            self._record_failure(ip, username)
            raise AuthError("INVALID_CREDENTIALS", "아이디 또는 비밀번호가 올바르지 않습니다", 401)
        if user["disabled"]:
            raise AuthError("ACCOUNT_DISABLED", "비활성화된 계정입니다. 관리자에게 문의하세요", 403)
        for key, _ in self._limiter_keys(ip, username):
            if key.startswith("u:"):
                self._failures.pop(key, None)
        self._db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso(self._now()), user["id"]))
        row = self._row(user["id"])
        assert row is not None
        return _to_session(row)

    def create_session(self, user_id: str) -> SessionToken:
        token = random_token(32)
        now = self._now()
        expires_at = now + timedelta(milliseconds=self._idle_ms)
        self._db.execute(
            "INSERT INTO sessions (id_hash, user_id, created_at, expires_at, last_seen_at) VALUES (?,?,?,?,?)",
            (sha256_hex(token), user_id, now_iso(now), now_iso(expires_at), now_iso(now)),
        )
        return SessionToken(token, expires_at)

    def get_session(self, token: str | None) -> SessionUser | None:
        """세션 토큰으로 사용자를 찾는다. 토큰 원문은 저장하지 않고 해시만 비교한다. 만료·비활성 계정은 None."""
        if not token or len(token) < 20 or len(token) > 128:
            return None
        id_hash = sha256_hex(token)
        s = self._db.execute("SELECT * FROM sessions WHERE id_hash = ?", (id_hash,)).fetchone()
        if s is None:
            return None
        now = self._now()
        now_ms = _ms(now)
        expires, created, seen = parse_iso(s["expires_at"]), parse_iso(s["created_at"]), parse_iso(s["last_seen_at"])
        if expires is None or created is None or _ms(expires) <= now_ms or now_ms - _ms(created) > self._max_ms:
            self._db.execute("DELETE FROM sessions WHERE id_hash = ?", (id_hash,))
            return None
        u = self._row(s["user_id"])
        if u is None or u["disabled"]:
            return None
        if seen is None or now_ms - _ms(seen) > 3_600_000:
            self._db.execute(
                "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id_hash = ?",
                (now_iso(now), now_iso(now + timedelta(milliseconds=self._idle_ms)), id_hash),
            )
        return _to_session(u)

    def destroy_session(self, token: str | None) -> None:
        if token:
            self._db.execute("DELETE FROM sessions WHERE id_hash = ?", (sha256_hex(token),))

    def destroy_all_sessions(self, user_id: str, except_token: str | None = None) -> None:
        if except_token:
            self._db.execute("DELETE FROM sessions WHERE user_id = ? AND id_hash != ?", (user_id, sha256_hex(except_token)))
        else:
            self._db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def purge_expired_sessions(self) -> int:
        return self._db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso(self._now()),)).rowcount

    def change_password(self, user_id: str, current: str, next_password: str, keep_token: str | None = None) -> SessionUser:
        u = self._row(user_id)
        if u is None:
            raise AuthError("NOT_FOUND", "사용자를 찾을 수 없습니다", 404)
        if not verify_password(current, u["password_hash"]):
            raise AuthError("INVALID_CREDENTIALS", "현재 비밀번호가 올바르지 않습니다", 401)
        problem = password_problem(next_password)
        if problem:
            raise AuthError("WEAK_PASSWORD", problem)
        if current == next_password:
            raise AuthError("SAME_PASSWORD", "새 비밀번호는 현재 비밀번호와 달라야 합니다")
        self._db.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?", (self._hash(next_password), user_id))
        self.destroy_all_sessions(user_id, keep_token)  # 다른 기기의 세션은 끊는다
        row = self._row(user_id)
        assert row is not None
        return _to_session(row)
