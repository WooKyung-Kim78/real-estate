"""MP4 렌더 작업 큐. 렌더는 별도 프로세스(`python -m realestate.cli.render`)로 실행한다.

CLI 와 같은 진입점을 쓰므로 게시용 검증이 CLI 안에서 다시 실행되어 앱과 CLI 의 검증이 항상 같다.
RenderJobs 는 프레임워크 비종속이다. start() 는 실행 중인 asyncio 이벤트 루프 안에서 불러야 한다(큐 처리 작업을 만든다).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import threading
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from realestate.lib.export_guard import ExportBlockedError, ExportMode, plan_render
from realestate.lib.schema import Project
from realestate.paths import RUN_MODULE_FLAG, is_frozen
from realestate.server.http import HttpError
from realestate.server.projects import UserFiles

MAX_ACTIVE_PER_USER = 2
JOB_KEEP_MS = 3_600_000
_PROGRESS_RE = re.compile(r"렌더링 (\d+)%")


@dataclass
class RenderArgs:
    projectFile: str
    mode: ExportMode
    outFile: str
    mediaDir: str
    onProgress: Callable[[float], None]


@dataclass
class RenderResult:
    ok: bool
    code: int | None = None
    message: str = ""


RenderRunner = Callable[[RenderArgs], Awaitable[RenderResult]]
# 렌더 CLI 를 실행할 명령줄을 만든다 (시험에서 모의 명령으로 바꾼다)
RenderCommand = Callable[[RenderArgs], list[str]]


def default_render_command(a: RenderArgs) -> list[str]:
    # 묶은 실행 파일(PyInstaller)에는 `python -m` 이 없으므로 숨은 인자로 같은 모듈을 실행한다 (realestate.__main__)
    entry = [sys.executable, RUN_MODULE_FLAG, "realestate.cli.render"] if is_frozen() else [sys.executable, "-m", "realestate.cli.render"]
    return [
        *entry,
        "--project",
        a.projectFile,
        "--mode",
        a.mode,
        "--out",
        a.outFile,
        "--media-dir",
        a.mediaDir,
    ]


_CHILDREN: set[subprocess.Popen[bytes]] = set()
_CHILDREN_LOCK = threading.Lock()
_STOPPING = threading.Event()


def _kill_process_group(child: subprocess.Popen[bytes]) -> None:
    """POSIX: 렌더 프로세스는 새 세션(=자기 프로세스 그룹)으로 시작하므로 그룹 전체(FFmpeg 포함)를 끝낸다."""
    killpg = getattr(os, "killpg", None)
    try:
        if killpg is None:
            raise OSError
        killpg(child.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except (OSError, ProcessLookupError):
        child.kill()


def terminate_render_processes(*, stop_new: bool = False) -> int:
    """실행 중인 렌더 하위 프로세스(와 그 FFmpeg)를 모두 끝낸다 (프로그램 종료·업데이트 때). 끝낸 개수를 돌려준다.
    stop_new 이면 이후 시작하려는 렌더도 바로 실패시킨다 (프로그램이 끝나는 중일 때만 쓴다)."""
    if stop_new:
        _STOPPING.set()
    with _CHILDREN_LOCK:
        children = list(_CHILDREN)
    for child in children:
        if child.poll() is not None:
            continue
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    check=False,
                )
            else:
                _kill_process_group(child)
        except (OSError, subprocess.SubprocessError):
            child.kill()
    return len(children)


def _run_blocking(cmd: list[str], a: RenderArgs, cwd: str | None) -> RenderResult:
    if _STOPPING.is_set():
        return RenderResult(False, None, "프로그램이 종료되는 중이라 렌더를 시작하지 않았습니다")
    try:
        child = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            start_new_session=sys.platform != "win32",
        )
    except OSError as e:
        return RenderResult(False, None, str(e))
    with _CHILDREN_LOCK:
        _CHILDREN.add(child)
    if _STOPPING.is_set():
        terminate_render_processes()
    try:
        return _collect(child, a)
    finally:
        with _CHILDREN_LOCK:
            _CHILDREN.discard(child)


def _collect(child: subprocess.Popen[bytes], a: RenderArgs) -> RenderResult:
    tail: list[str] = []

    def drain_stderr() -> None:
        assert child.stderr is not None
        for chunk in iter(lambda: child.stderr.read(4096), b""):  # type: ignore[union-attr]
            tail.append(chunk.decode("utf-8", errors="replace"))
            del tail[:-8]

    t = threading.Thread(target=drain_stderr, daemon=True)
    t.start()
    assert child.stdout is not None
    for line in child.stdout:
        found = _PROGRESS_RE.findall(line.decode("utf-8", errors="replace"))
        if found:
            a.onProgress(int(found[-1]) / 100)
    code = child.wait()
    t.join(timeout=5)
    if code == 0 and Path(a.outFile).exists():
        return RenderResult(True)
    err = "".join(tail)[-1500:].strip()
    message = "검증 실패로 렌더가 차단되었습니다" if code == 2 else "\n".join(err.split("\n")[-6:]) or f"종료 코드 {code}"
    return RenderResult(False, code, message)


def subprocess_runner(root: str | Path | None = None, command: RenderCommand | None = None) -> RenderRunner:
    """렌더 CLI 를 별도 프로세스로 실행하는 기본 실행기. 진행률은 표준 출력의 ‘렌더링 NN%’ 줄에서 읽는다."""
    build = command or default_render_command

    async def run(a: RenderArgs) -> RenderResult:
        return await asyncio.to_thread(_run_blocking, build(a), a, str(root) if root else None)

    return run


@dataclass
class Job:
    id: str
    ownerId: str
    mode: ExportMode
    status: str = "queued"  # queued | running | done | failed
    progress: float = 0
    file: str | None = None
    error: str | None = None
    createdAt: int = 0

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "status": self.status, "progress": self.progress, "mode": self.mode}
        if self.file is not None:
            out["file"] = self.file
        if self.error is not None:
            out["error"] = self.error
        return out


def issue_json(i: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"code": i.code, "message": i.message}
    if i.field is not None:
        out["field"] = i.field
    if i.manualReview is not None:
        out["manualReview"] = i.manualReview
    return out


def blocked_body(e: ExportBlockedError) -> dict[str, Any]:
    """422 EXPORT_BLOCKED 응답 본문"""
    v = e.plan.validation
    return {
        "error": {"code": "EXPORT_BLOCKED", "message": e.plan.blockedReason or "내보내기가 차단되었습니다"},
        "blockingErrors": [issue_json(i) for i in v.blockingErrors],
        "warnings": [issue_json(i) for i in v.warnings],
    }


class RenderJobs:
    """렌더 작업 큐 (Chrome·FFmpeg 렌더링은 무거우므로 동시 실행을 제한한다). 작업 기록은 메모리에만 둔다."""

    def __init__(
        self,
        runner: RenderRunner,
        files: UserFiles,
        tmp_dir: str | Path,
        record_render: Callable[[str, str, str, str, Project], None] | None = None,
        max_concurrent: int = 1,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._runner = runner
        self._files = files
        self._tmp_dir = Path(tmp_dir)
        # (user_id, project_id, 파일 이름, 실제 모드, 매물) — 만든 시점의 승인 대상 버전을 기록한다 (YoutubeService.record_render)
        self._record = record_render
        self._max = max(1, max_concurrent)
        self._now = now or (lambda: datetime.now(UTC))
        self._jobs: dict[str, Job] = {}
        self._queue: list[Callable[[], Awaitable[None]]] = []
        self._running = 0
        self._tasks: set[asyncio.Task[None]] = set()

    def _ms(self) -> int:
        return int(self._now().timestamp() * 1000)

    def _gc(self) -> None:
        cutoff = self._ms() - JOB_KEEP_MS
        for id, j in list(self._jobs.items()):
            if j.status not in ("queued", "running") and j.createdAt < cutoff:
                del self._jobs[id]

    def _pump(self) -> None:
        while self._running < self._max and self._queue:
            nxt = self._queue.pop(0)
            self._running += 1
            task = asyncio.get_running_loop().create_task(self._run(nxt))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _run(self, fn: Callable[[], Awaitable[None]]) -> None:
        try:
            await fn()
        finally:
            self._running -= 1
            self._pump()

    def get(self, owner_id: str, job_id: str) -> Job | None:
        j = self._jobs.get(job_id)
        return j if j and j.ownerId == owner_id else None

    def active_count(self, owner_id: str) -> int:
        return sum(1 for j in self._jobs.values() if j.ownerId == owner_id and j.status in ("queued", "running"))

    async def idle(self) -> None:
        """시험용: 대기·진행 중인 작업이 모두 끝나기를 기다린다"""
        while self._tasks or self._queue:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
            await asyncio.sleep(0)

    def start(self, user_id: str, project_id: str, project: Project, mode: str) -> Job:
        """렌더 작업을 대기열에 넣는다. mode 는 'review' | 'publish'.

        오류: HttpError(400 BAD_MODE, 429 TOO_MANY_JOBS), ExportBlockedError(검증 차단 → blocked_body(e) 로 422 응답을 만든다)
        """
        if mode not in ("review", "publish"):
            raise HttpError(400, "BAD_MODE", "mode 는 review 또는 publish")
        plan = plan_render(project, mode, self._now())  # type: ignore[arg-type]
        if not plan.allowed:
            raise ExportBlockedError(plan)
        self._gc()
        if self.active_count(user_id) >= MAX_ACTIVE_PER_USER:
            raise HttpError(429, "TOO_MANY_JOBS", "진행 중인 렌더가 이미 있습니다. 끝난 뒤 다시 시도하세요")
        job = Job(id=str(uuid.uuid4()), ownerId=user_id, mode=mode, createdAt=self._ms())  # type: ignore[arg-type]
        self._jobs[job.id] = job
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        project_file = self._tmp_dir / f"{job.id}.json"
        out_name = f"{project_id}-{plan.effectiveMode}-{self._ms()}.mp4"
        out_file = self._files.out_dir(user_id) / out_name
        project_file.write_text(json.dumps(project.to_json_dict(), ensure_ascii=False), encoding="utf-8")

        async def work() -> None:
            job.status = "running"
            try:
                r = await self._runner(
                    RenderArgs(
                        str(project_file), mode, str(out_file), str(self._files.media_dir(user_id)), lambda p: setattr(job, "progress", p)
                    )  # type: ignore[arg-type]
                )
            except Exception as e:  # noqa: BLE001 - 실행기 오류도 작업 실패로 기록한다
                r = RenderResult(False, None, str(e) or type(e).__name__)
            finally:
                project_file.unlink(missing_ok=True)
            if r.ok:
                # 게시용 렌더는 만든 시점의 승인 대상 버전을 기록한다 (YouTube 업로드는 현재 버전과 같은 렌더만 허용)
                try:
                    if self._record:
                        self._record(user_id, project_id, out_name, plan.effectiveMode, project)
                except Exception as e:  # noqa: BLE001 - 기록 실패도 작업 실패로 보인다
                    job.status, job.error = "failed", str(e) or type(e).__name__
                    return
                job.status, job.progress, job.file = "done", 1, out_name
            else:
                job.status, job.error = "failed", r.message

        self._queue.append(work)
        self._pump()
        return job
