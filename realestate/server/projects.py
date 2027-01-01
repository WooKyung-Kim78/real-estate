"""매물 저장소와 소유자별 파일 폴더. 소유자(user_id/owner_id)는 항상 고정된 로컬 사용자 ID('local')다.

- ProjectRepo : SQLite projects 표 (모든 조회·수정이 owner_id 조건을 가진다)
- UserFiles   : data_dir()/users/<소유자ID>/media (업로드 사진·음성 클립), /out (렌더 결과 MP4)
- ProjectStore: 위 둘과 샘플·AI 메모 정리 결과를 묶은 상위 서비스. 오류는 HttpError(상태, 코드, 한글 메시지)로 던진다.

모두 프레임워크 비종속이라 FastAPI 라우트와 NiceGUI 화면이 직접 호출할 수 있다.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import struct
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from realestate.lib.ai.intake import IntakeApplyInput, apply_intake_to_project
from realestate.lib.app_types import WORKFLOW_STATUSES, ProjectCounts, ProjectSummary, WorkflowStatus
from realestate.lib.approval import invalidate_approval_if_changed
from realestate.lib.hash import js_number
from realestate.lib.jsutil import js_slice, to_iso_string
from realestate.lib.media import USER_MEDIA_FILE_RE, is_user_media, user_media_file
from realestate.lib.project_summary import project_title, summarize_project
from realestate.lib.schema import Project, parse_project

from .db import Db, now_iso
from .http import HttpError

PROJECT_ID_RE = re.compile(r"^p_[a-f0-9]{18}\Z")
SAMPLE_RE = re.compile(r"^project-[\w.-]+\.json\Z", re.ASCII)
MAX_PHOTO_BYTES = 25 * 1024 * 1024
MAX_PROJECT_BYTES = 5 * 1024 * 1024
QUOTA_MESSAGE = "사진 저장 용량을 초과했습니다. 사용하지 않는 매물을 영구 삭제해 공간을 확보하세요"


def is_workflow_status(v: object) -> bool:
    return isinstance(v, str) and v in WORKFLOW_STATUSES


def project_json(project: Project) -> dict[str, Any]:
    """API 응답·저장용 프로젝트 dict (값이 없는 선택 항목은 키를 뺀다)"""
    return project.to_json_dict()


def summary_json(s: ProjectSummary) -> dict[str, Any]:
    return s.model_dump(mode="json", exclude_none=True)


@dataclass
class ProjectRecord:
    id: str
    ownerId: str
    workflowStatus: WorkflowStatus
    createdAt: str
    updatedAt: str
    project: Project

    def meta(self) -> dict[str, str]:
        return {"workflowStatus": self.workflowStatus, "createdAt": self.createdAt, "updatedAt": self.updatedAt}

    def envelope(self) -> dict[str, Any]:
        """GET/POST 응답 모양: {id, project, workflowStatus, updatedAt}"""
        return {"id": self.id, "project": project_json(self.project), "workflowStatus": self.workflowStatus, "updatedAt": self.updatedAt}


@dataclass
class PurgeResult:
    ok: bool
    orphanFiles: list[str]
    reason: str | None = None  # 'NOT_FOUND' | 'NOT_DELETED'


def media_files_of(project: Project) -> set[str]:
    """프로젝트가 참조하는 업로드 파일(사진·가린 사본·음성 클립) 이름"""
    out: set[str] = set()
    for p in project.photos:
        for src in (p.src, p.ai.maskedSrc):
            if src and is_user_media(src):
                out.add(user_media_file(src))
    for c in project.audio.narration.clips:
        if is_user_media(c.src):
            out.add(user_media_file(c.src))
    return out


class ProjectRepo:
    def __init__(self, db: Db, now: Callable[[], datetime] | None = None) -> None:
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def _iso(self) -> str:
        return now_iso(self._now())

    @staticmethod
    def _to_record(r: Any) -> ProjectRecord | None:
        project, _ = parse_project(json.loads(r["data"]))
        if project is None:
            return None
        return ProjectRecord(r["id"], r["owner_id"], r["workflow_status"], r["created_at"], r["updated_at"], project)

    @staticmethod
    def _dump(project: Project) -> str:
        return json.dumps(project_json(project), ensure_ascii=False, separators=(",", ":"))

    def create(self, owner_id: str, project: Project, status: WorkflowStatus = "saved") -> ProjectRecord:
        id = "p_" + secrets.token_hex(9)
        now = self._iso()
        self._db.execute(
            "INSERT INTO projects (id, owner_id, workflow_status, title, created_at, updated_at, data) VALUES (?,?,?,?,?,?,?)",
            (id, owner_id, status, project_title(project), now, now, self._dump(project)),
        )
        rec = self.get(owner_id, id)
        assert rec is not None
        return rec

    def get(self, owner_id: str, id: str) -> ProjectRecord | None:
        r = self._db.execute("SELECT * FROM projects WHERE id = ? AND owner_id = ?", (id, owner_id)).fetchone()
        return self._to_record(r) if r else None

    def save(self, owner_id: str, id: str, project: Project) -> ProjectRecord | None:
        res = self._db.execute(
            "UPDATE projects SET data = ?, title = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
            (self._dump(project), project_title(project), self._iso(), id, owner_id),
        )
        return self.get(owner_id, id) if res.rowcount else None

    def set_status(self, owner_id: str, id: str, status: WorkflowStatus) -> ProjectRecord | None:
        res = self._db.execute(
            "UPDATE projects SET workflow_status = ?, updated_at = ? WHERE id = ? AND owner_id = ?", (status, self._iso(), id, owner_id)
        )
        return self.get(owner_id, id) if res.rowcount else None

    def purge(self, owner_id: str, id: str) -> PurgeResult:
        """영구 삭제는 ‘삭제’ 상태인 매물만 가능하다. 삭제한 매물이 참조하던 사진 파일 중 더 이상 쓰이지 않는 것의 이름을 돌려준다."""
        rec = self.get(owner_id, id)
        if rec is None:
            return PurgeResult(False, [], "NOT_FOUND")
        if rec.workflowStatus != "deleted":
            return PurgeResult(False, [], "NOT_DELETED")
        self._db.execute("DELETE FROM projects WHERE id = ? AND owner_id = ?", (id, owner_id))
        still = self.referenced_files(owner_id)
        return PurgeResult(True, sorted(f for f in media_files_of(rec.project) if f not in still))

    def referenced_files(self, owner_id: str) -> set[str]:
        """사용자의 모든 매물이 참조하는 업로드 파일 이름"""
        out: set[str] = set()
        for r in self._db.execute("SELECT data FROM projects WHERE owner_id = ?", (owner_id,)).fetchall():
            p, _ = parse_project(json.loads(r["data"]))
            if p:
                out |= media_files_of(p)
        return out

    def list(self, owner_id: str, status: WorkflowStatus | None = None) -> list[ProjectSummary]:
        if status:
            rows = self._db.execute(
                "SELECT * FROM projects WHERE owner_id = ? AND workflow_status = ? ORDER BY updated_at DESC, rowid DESC", (owner_id, status)
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM projects WHERE owner_id = ? AND workflow_status != 'deleted' ORDER BY updated_at DESC, rowid DESC",
                (owner_id,),
            ).fetchall()
        out: list[ProjectSummary] = []
        for r in rows:
            rec = self._to_record(r)
            if rec:
                out.append(summarize_project(rec.id, rec.project, rec.meta()))
        return out

    def counts(self, owner_id: str) -> ProjectCounts:
        """all 은 삭제를 제외한 전체"""
        c: ProjectCounts = {"all": 0, "saved": 0, "in_progress": 0, "completed": 0, "deleted": 0}
        for r in self._db.execute(
            "SELECT workflow_status AS s, COUNT(*) AS n FROM projects WHERE owner_id = ? GROUP BY workflow_status", (owner_id,)
        ):
            c[r["s"]] = int(r["n"])
            if r["s"] != "deleted":
                c["all"] += int(r["n"])
        return c

    def summary(self, owner_id: str, id: str) -> ProjectSummary | None:
        rec = self.get(owner_id, id)
        return summarize_project(rec.id, rec.project, rec.meta()) if rec else None


# ---------- 업로드 사진 ----------
@dataclass
class ImageInfo:
    ext: str  # 'png' | 'jpg'
    width: int | None = None
    height: int | None = None


_PNG_SIGNATURE = bytes([137, 80, 78, 71, 13, 10, 26, 10])


def image_info(buf: bytes) -> ImageInfo | None:
    """PNG·JPEG 인지 확인하고 가능하면 크기를 읽는다 (파일 이름·확장자는 믿지 않고 내용으로 판단한다)."""
    if len(buf) > 24 and buf[:8] == _PNG_SIGNATURE:
        return ImageInfo("png", struct.unpack(">I", buf[16:20])[0], struct.unpack(">I", buf[20:24])[0])
    if len(buf) > 4 and buf[0] == 0xFF and buf[1] == 0xD8 and buf[2] == 0xFF:
        i = 2
        while i + 9 < len(buf):
            if buf[i] != 0xFF:
                i += 1
                continue
            m = buf[i + 1]
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                return ImageInfo("jpg", struct.unpack(">H", buf[i + 7 : i + 9])[0], struct.unpack(">H", buf[i + 5 : i + 7])[0])
            i += 2 + struct.unpack(">H", buf[i + 2 : i + 4])[0]
        return ImageInfo("jpg")
    return None


class UserFiles:
    """data_dir/users/<id>/media 와 /out. 파일 이름은 내용 해시(사진·음성) 또는 매물ID-모드-시각(결과물)이라 정규식을 통과한 이름만 다룬다."""

    OUT_FILE_RE = re.compile(r"^p_[a-f0-9]{18}-(?:review|publish)-\d+\.mp4\Z")

    def __init__(self, data_dir: str | Path, quota_bytes: int = 500 * 1024 * 1024) -> None:
        self.data_dir = Path(data_dir)
        self.quota_bytes = quota_bytes

    def user_dir(self, user_id: str) -> Path:
        # 소유자 ID 는 고정 상수지만, 경로 조각으로 쓰기 전에 폴더 밖을 가리키지 않는지 확인한다
        if user_id in ("", ".", "..") or Path(user_id).name != user_id:
            raise ValueError("올바르지 않은 사용자 ID")
        return self.data_dir / "users" / user_id

    def media_dir(self, user_id: str) -> Path:
        d = self.user_dir(user_id) / "media"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def out_dir(self, user_id: str) -> Path:
        d = self.user_dir(user_id) / "out"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def used_bytes(self, user_id: str) -> int:
        return sum(f.stat().st_size for f in self.media_dir(user_id).iterdir() if f.is_file())

    def media_path(self, user_id: str, name: str) -> Path | None:
        """내 사진·음성 파일 경로 (형식이 다르거나 없으면 None)"""
        if not USER_MEDIA_FILE_RE.match(name):
            return None
        f = self.media_dir(user_id) / name
        return f if f.is_file() else None

    def out_path(self, user_id: str, name: str) -> Path | None:
        if not self.OUT_FILE_RE.match(name):
            return None
        f = self.out_dir(user_id) / name
        return f if f.is_file() else None

    def has_out(self, user_id: str, name: str) -> bool:
        return self.out_path(user_id, name) is not None

    def save_photo(self, user_id: str, body: bytes) -> dict[str, Any]:
        """업로드한 사진을 내용 해시 이름으로 저장하고 {photoId, src, width?, height?, sha256} 를 돌려준다. 같은 사진은 용량을 더 쓰지 않는다."""
        info = image_info(body)
        if info is None:
            raise HttpError(400, "BAD_IMAGE", "JPG 또는 PNG 파일만 올릴 수 있습니다")
        sha = hashlib.sha256(body).hexdigest()
        file = f"{sha[:32]}.{info.ext}"
        self.write_media(user_id, file, body)
        out: dict[str, Any] = {"photoId": f"ph-{sha[:10]}", "src": f"user-media/{file}"}
        if info.width is not None:
            out["width"] = info.width
        if info.height is not None:
            out["height"] = info.height
        out["sha256"] = sha
        return out

    def write_media(self, user_id: str, file: str, data: bytes, used: int | None = None) -> bool:
        """없는 파일만 쓴다 (용량 초과면 413). 새로 썼으면 True. used 는 이미 계산한 사용량(여러 개를 쓸 때)"""
        target = self.media_dir(user_id) / file
        if target.exists():
            return False
        if (self.used_bytes(user_id) if used is None else used) + len(data) > self.quota_bytes:
            raise HttpError(413, "QUOTA_EXCEEDED", QUOTA_MESSAGE)
        target.write_bytes(data)
        return True

    def remove_media(self, user_id: str, names: list[str]) -> None:
        for n in names:
            if USER_MEDIA_FILE_RE.match(n):
                (self.media_dir(user_id) / n).unlink(missing_ok=True)


# ---------- 상위 서비스 ----------
def js_string(v: Any) -> str:
    """JS String(v ?? '') 와 같은 변환 (JSON 에서 온 값)"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return js_number(v)
    if isinstance(v, list):
        return ",".join("" if x is None else js_string(x) for x in v)
    return "[object Object]"


def _field(d: Any, key: str) -> Any:
    return d.get(key) if isinstance(d, dict) else None


class ProjectStore:
    """매물 만들기·저장·상태·영구 삭제. 오류는 HttpError 로 던진다."""

    def __init__(
        self,
        repo: ProjectRepo,
        files: UserFiles,
        samples_dir: str | Path,
        now: Callable[[], datetime] | None = None,
        has_live_uploads: Callable[[str, str], bool] | None = None,
    ) -> None:
        self.repo = repo
        self.files = files
        self.samples_dir = Path(samples_dir)
        self._now = now or (lambda: datetime.now(UTC))
        # YouTube 에 올린 영상이 남아 있는 매물은 영구 삭제하지 못하게 한다 (app 이 YoutubeService.has_live_uploads 를 연결)
        self.has_live_uploads = has_live_uploads

    def require(self, user_id: str, id: str) -> ProjectRecord:
        """내 매물. 형식이 틀리거나 없거나 남의 것이면 같은 404"""
        rec = self.repo.get(user_id, id) if PROJECT_ID_RE.match(id) else None
        if rec is None:
            raise HttpError(404, "NOT_FOUND", "매물을 찾을 수 없습니다")
        return rec

    def sample_names(self) -> list[str]:
        if not self.samples_dir.is_dir():
            return []
        return sorted(f.name for f in self.samples_dir.iterdir() if SAMPLE_RE.match(f.name))

    def list(self, user_id: str, status: str | None = None) -> dict[str, Any]:
        if status and not is_workflow_status(status):
            raise HttpError(400, "BAD_STATUS", "상태 값이 올바르지 않습니다")
        return {
            "projects": [summary_json(s) for s in self.repo.list(user_id, status or None)],  # type: ignore[arg-type]
            "counts": self.repo.counts(user_id),
        }

    def create(self, user_id: str, body: dict[str, Any] | None = None) -> ProjectRecord:
        """body.sample(샘플 파일 이름) 이 있으면 샘플로, 아니면 빈 매물(사무소 정보는 가장 최근 매물에서 이어받음)로 만든다.
        body.intake 가 있으면 사용자가 확인한 항목만 새 매물에 적용한다 (허용 경로만, 스키마 재검증)."""
        b = body or {}
        sample = b.get("sample")
        if isinstance(sample, str):
            f = self.samples_dir / sample
            if not SAMPLE_RE.match(sample) or not f.is_file():
                raise HttpError(404, "NOT_FOUND", "샘플이 없습니다")
            parsed, _ = parse_project(json.loads(f.read_text(encoding="utf-8")))
            if parsed is None:
                raise HttpError(500, "BAD_SAMPLE", "샘플 형식 오류")
            project = parsed.model_copy(update={"approval": None})
        else:
            latest = next(iter(self.repo.list(user_id)), None)
            rec = self.repo.get(user_id, latest.id) if latest else None
            office = rec.project.office.model_dump() if rec else {}
            project = Project.model_validate(
                {"listing": {"listingId": "L-" + secrets.token_hex(4), "dealType": "SALE", "isTestData": False}, "office": office}
            )
            it = b.get("intake")
            if isinstance(it, (dict, list)):
                project = self._apply_intake(project, it if isinstance(it, dict) else {})
        rec = self.repo.create(user_id, self._with_new_listing_defaults(project), "saved")
        return rec

    def _with_new_listing_defaults(self, project: Project) -> Project:
        """새 매물의 기본값: 중개의뢰 확인(의뢰일 = 오늘)과 거래 가능 상태(확인일 = 오늘). 값이 이미 있는 샘플은 그대로 둔다."""
        today = self._now().astimezone().strftime("%Y-%m-%d")
        listing = project.listing
        update: dict[str, Any] = {}
        if not listing.brokerageRequest.confirmed:
            update["brokerageRequest"] = listing.brokerageRequest.model_copy(
                update={"confirmed": True, "requestedAt": listing.brokerageRequest.requestedAt or today}
            )
        if listing.status == "UNKNOWN":
            update["status"] = "AVAILABLE"
            update["statusCheckedAt"] = listing.statusCheckedAt or today
        elif listing.status == "AVAILABLE" and not listing.statusCheckedAt:
            update["statusCheckedAt"] = today
        return project.model_copy(update={"listing": listing.model_copy(update=update)}) if update else project

    def _apply_intake(self, project: Project, it: dict[str, Any]) -> Project:
        m = it.get("meta")
        m = m if isinstance(m, dict) else {}
        fields = it.get("fields")
        facts = it.get("photoFacts")
        notes = it.get("notes")
        applied = apply_intake_to_project(
            project,
            IntakeApplyInput(
                fields=[{"path": js_string(_field(f, "path")), "value": _field(f, "value")} for f in fields[:40]]
                if isinstance(fields, list)
                else [],
                photoFacts=[{"space": js_string(_field(f, "space")), "text": js_string(_field(f, "text"))} for f in facts[:20]]
                if isinstance(facts, list)
                else [],
                notes=[js_string(n) for n in notes[:12]] if isinstance(notes, list) else [],
                meta={
                    "provider": js_slice(js_string(m.get("provider")), 0, 40),
                    "model": js_slice(js_string(m.get("model")), 0, 100),
                    "analyzedAt": js_slice(
                        js_string(m["analyzedAt"]) if m.get("analyzedAt") is not None else to_iso_string(self._now()), 0, 40
                    ),
                },
            ),
        )
        if applied.project is None:
            raise HttpError(400, "BAD_INTAKE", applied.error or "적용할 수 없습니다")
        return applied.project

    def save(self, user_id: str, id: str, raw: Any) -> dict[str, Any]:
        """편집한 매물을 저장한다. 승인 이후 대상 데이터가 바뀌었으면 기존 승인을 무효화하고 approvalInvalidated=True.

        돌려주는 값: {"project": dict, "approvalInvalidated": bool, "summary": dict}"""
        project, errors = parse_project(raw)
        if project is None:
            raise HttpError(400, "BAD_PROJECT", "매물 형식 오류: " + "; ".join(errors[:5]))
        saved = invalidate_approval_if_changed(project)
        updated = self.repo.save(user_id, id, saved)
        if updated is None:
            raise HttpError(404, "NOT_FOUND", "매물을 찾을 수 없습니다")
        return {
            "project": project_json(updated.project),
            "approvalInvalidated": project.approval is not None and saved.approval is None,
            "summary": summary_json(summarize_project(id, updated.project, updated.meta())),
        }

    def set_status(self, user_id: str, id: str, status: Any) -> dict[str, Any]:
        if not is_workflow_status(status):
            raise HttpError(400, "BAD_STATUS", f"상태는 {', '.join(WORKFLOW_STATUSES)} 중 하나여야 합니다")
        self.repo.set_status(user_id, id, status)
        s = self.repo.summary(user_id, id)
        return {"summary": summary_json(s) if s else None}

    def purge(self, user_id: str, id: str) -> None:
        """영구 삭제 (삭제 상태인 매물만). 다른 매물이 쓰지 않는 사진 파일도 지운다."""
        if self.has_live_uploads and self.has_live_uploads(user_id, id):
            raise HttpError(
                409, "YOUTUBE_LIVE", "YouTube 에 올린 영상이 남아 있습니다. 먼저 ‘영상 삭제’로 YouTube 에서 지운 뒤 영구 삭제하세요"
            )
        r = self.repo.purge(user_id, id)
        if not r.ok:
            if r.reason == "NOT_DELETED":
                raise HttpError(409, "NOT_DELETED", "먼저 삭제 상태로 옮긴 매물만 영구 삭제할 수 있습니다")
            raise HttpError(404, r.reason or "NOT_FOUND", "매물을 찾을 수 없습니다")
        self.files.remove_media(user_id, r.orphanFiles)
