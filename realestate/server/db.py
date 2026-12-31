"""SQLite 저장소. 사용자·세션·AI 설정·암호화된 키·매물을 한 파일에 보관한다.

파일은 data_dir()/app.db (Git 제외). 스키마는 PRAGMA user_version 으로 순차 마이그레이션하며
TypeScript 판이 만든 기존 DB 와 같은 구조다.

연결은 autocommit(isolation_level=None) 이라 문장마다 바로 반영되고, 여러 문장을 묶을 때만 BEGIN/COMMIT 을 직접 쓴다.
행은 sqlite3.Row 라서 row["name"] 으로 읽고, dict(row) 로 바꿀 수 있다. 연결은 스레드 사이에서 공유할 수 있게 열린다.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

Db = sqlite3.Connection

MIGRATIONS: list[str] = [
    """
  CREATE TABLE users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','user')),
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_login_at TEXT
  );
  CREATE TABLE sessions (
    id_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
  );
  CREATE INDEX sessions_user ON sessions(user_id);
  CREATE TABLE ai_settings (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    data TEXT NOT NULL
  );
  CREATE TABLE ai_keys (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    enc TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, provider)
  );
  CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workflow_status TEXT NOT NULL DEFAULT 'saved' CHECK (workflow_status IN ('saved','in_progress','completed','deleted')),
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data TEXT NOT NULL
  );
  CREATE INDEX projects_owner ON projects(owner_id, workflow_status, updated_at);
  """,
    """
  CREATE TABLE youtube_accounts (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL,
    channel_title TEXT NOT NULL,
    refresh_enc TEXT NOT NULL,
    connected_at TEXT NOT NULL
  );
  CREATE TABLE renders (
    file TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    versions_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
  );
  CREATE INDEX renders_project ON renders(user_id, project_id, created_at);
  CREATE TABLE youtube_uploads (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL,
    file TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('uploading','uploaded','failed','removed')),
    video_id TEXT,
    title TEXT NOT NULL,
    versions_hash TEXT NOT NULL,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
  );
  CREATE INDEX youtube_uploads_project ON youtube_uploads(user_id, project_id, created_at);
  """,
]


def _statements(script: str) -> list[str]:
    # executescript 는 진행 중인 트랜잭션을 먼저 커밋해 버리므로, 문장 단위로 실행해 마이그레이션을 원자적으로 만든다
    return [s.strip() for s in script.split(";") if s.strip()]


def open_db(file: str | Path) -> Db:
    memory = str(file) == ":memory:"
    if not memory:
        Path(file).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(file), isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    if not memory:
        db.execute("PRAGMA journal_mode = WAL")
    current = int(db.execute("PRAGMA user_version").fetchone()[0])
    for v in range(current, len(MIGRATIONS)):
        db.execute("BEGIN")
        try:
            for stmt in _statements(MIGRATIONS[v]):
                db.execute(stmt)
            db.execute(f"PRAGMA user_version = {v + 1}")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return db


def now_iso(d: datetime | None = None) -> str:
    """JS Date.toISOString() 과 같은 형식 (UTC, 밀리초, 'Z'). 문자열 비교로 시각 순서를 비교할 수 있다."""
    d = d or datetime.now(UTC)
    d = d.astimezone(UTC) if d.tzinfo else d.replace(tzinfo=UTC)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def parse_iso(s: str) -> datetime | None:
    """now_iso 형식(또는 ISO 8601) 문자열을 UTC datetime 으로. 해석할 수 없으면 None."""
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.astimezone(UTC) if d.tzinfo else d.replace(tzinfo=UTC)
