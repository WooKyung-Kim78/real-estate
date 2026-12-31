"""렌더 직전 점검과 공통 결과 형식. 앱 서버와 CLI 가 공유하는 단일 렌더 진입점은 render_project() 다.

게시용(publish) 요청은 항상 plan_render()(= validate_listing_for_export) 를 먼저 통과해야 한다.
Chrome·Remotion 은 쓰지 않는다. 글씨는 Pillow, 사진 합성은 numpy/OpenCV, 인코딩은 FFmpeg(렌더 모듈이 한 번에 파이프로 보낸다).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..lib.export_guard import ExportBlockedError, ExportMode, RenderPlan, plan_render
from ..lib.media import is_user_media, user_media_file
from ..lib.schema import Project
from ..paths import asset_dir


@dataclass
class RenderOutput:
    plan: RenderPlan
    file: str


def assets_root(root: str | Path | None) -> Path:
    """프로그램에 포함된 자료(public/) 폴더. root 를 주면 그 아래 public/ 을 쓴다."""
    return Path(root) / "public" if root else asset_dir()


def sanitize_audio_for_render(
    project: Project, root: str | Path | None = None, media_dir: str | Path | None = None
) -> tuple[Project, list[str]]:
    """렌더 직전에 소리 설정을 점검한다: 음악 파일이나 음성 클립 파일이 없으면 그 소리만 빼고 렌더한다 (파일이 없어 렌더가 실패하지 않게).
    렌더 과정에서는 음성 합성 API 를 호출하지 않으며, 미리 만들어 저장한 클립만 쓴다.
    바꿀 것이 없으면 같은 project 객체를 그대로 돌려준다.
    """
    notes: list[str] = []
    audio = project.audio
    if audio.music.id and not (assets_root(root) / "music" / audio.music.id).exists():
        notes.append(f"배경 음악 파일(public/music/{audio.music.id})이 없어 음악 없이 렌더합니다")
        audio = audio.model_copy(update={"music": audio.music.model_copy(update={"id": None})})
    if audio.narration.enabled:
        clips = [c for c in audio.narration.clips if clip_file(c.src, media_dir, root) is not None]
        if len(clips) != len(audio.narration.clips):
            notes.append("음성 파일이 없는 장면은 음성 없이 렌더합니다")
            audio = audio.model_copy(update={"narration": audio.narration.model_copy(update={"clips": clips})})
    return (project if audio is project.audio else project.model_copy(update={"audio": audio})), notes


def clip_file(src: str, media_dir: str | Path | None, root: str | Path | None = None) -> Path | None:
    """음성 클립 파일. user-media/… 는 media_dir 안에서, 그 밖의 경로는 앱 자료·데이터 폴더에서 찾는다. 없으면 None."""
    if is_user_media(src):
        if not media_dir:
            return None
        p = Path(media_dir) / user_media_file(src)
        return p if p.is_file() else None
    from ..paths import resolve_media

    return resolve_media(src)


def render_project(
    raw_project: Project,
    mode: ExportMode,
    out_file: str | Path,
    *,
    root: str | Path | None = None,
    on_progress: Callable[[float], None] | None = None,
    now: datetime | None = None,
    media_dir: str | Path | None = None,
    log: Callable[[str], None] | None = None,
    **options: object,
) -> RenderOutput:
    """프로젝트를 MP4 로 렌더한다. 게시 검증을 통과하지 못하면 렌더하지 않고 ExportBlockedError 를 던진다.
    추가 옵션(crf, preset, frame_concurrency, interpolator, encode_threads, loudnorm)은 FastRenderOptions 로 넘어간다.
    """
    project, notes = sanitize_audio_for_render(raw_project, root, media_dir)
    for n in notes:
        if log:
            log(n)
    plan = plan_render(project, mode, now or datetime.now(UTC))
    if not plan.allowed:
        raise ExportBlockedError(plan)
    # 무거운 모듈(numpy·OpenCV·Pillow)은 게시 가드를 통과한 뒤에만 불러온다
    from .fast_render import FastRenderOptions, render_planned

    opts = FastRenderOptions(root=root, media_dir=media_dir, on_progress=on_progress, log=log, now=now, **options)  # type: ignore[arg-type]
    return render_planned(project, plan, str(out_file), opts)
