"""짧은 프로젝트를 실제로 렌더해 MP4 의 크기·길이·소리와 게시 가드·진행률을 확인한다 (파이썬 렌더 엔진, Chrome 없음)."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import pytest

from realestate.lib.export_guard import ExportBlockedError, plan_render
from realestate.lib.narration import narration_hash, scene_narration_text
from realestate.lib.samples import sample_project
from realestate.lib.schema import NarrationClip, NarrationConfig, Project
from realestate.lib.storyboard import FPS, Storyboard
from realestate.render.fast_render import FastRenderOptions, probe_video, render_planned
from realestate.render.render_video import render_project

CLIP = f"user-media/{'a' * 32}.wav"


def write_wav(path: Path, seconds: float = 1.0) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        n = int(24000 * seconds)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i * 0.07))) for i in range(n)))


def short(plan, scenes: int = 3, last: int = 45):
    """앞의 몇 장면만 남긴 짧은 계획 (장면 전환·마지막 장면 페이드 아웃은 그대로 거친다)"""
    sc = plan.storyboard.scenes[:scenes]
    for s in sc[1:]:
        s.duration = min(s.duration, last)
    start = 0
    for s in sc:
        s.from_ = start
        start += s.duration
    plan.storyboard = Storyboard(scenes=sc, totalFrames=start, seconds=start / FPS, warnings=[])
    return plan


@pytest.fixture(scope="module")
def narrated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Project, Path]:
    media = tmp_path_factory.mktemp("media")
    write_wav(media / f"{'a' * 32}.wav", 1.0)
    p = sample_project(photos=3)
    plan = plan_render(p, "review")
    text = scene_narration_text(plan.storyboard.scenes[0], p)
    n = NarrationConfig(
        enabled=True,
        voice="sapi:Test",
        generatedAt="x",
        clips=[NarrationClip(textHash=narration_hash(text, "sapi:Test"), src=CLIP, seconds=1.0)],
    )
    return p.model_copy(update={"audio": p.audio.model_copy(update={"narration": n})}), media


def test_short_render_has_expected_size_duration_and_audio(narrated, tmp_path: Path):
    project, media = narrated
    plan = short(plan_render(project, "review"), scenes=2, last=30)
    assert plan.storyboard.scenes[0].narration is not None
    out = tmp_path / "sub" / "short.mp4"
    seen: list[float] = []
    logs: list[str] = []
    opts = FastRenderOptions(media_dir=media, preset="ultrafast", frame_concurrency=2, on_progress=seen.append, log=logs.append)
    result = render_planned(project, plan, str(out), opts)
    assert result.file == str(out) and out.stat().st_size > 10_000
    info = probe_video(out)
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["duration"] == pytest.approx(plan.storyboard.totalFrames / FPS, abs=0.15)
    assert info["has_audio"] is True
    assert seen[0] == 0 and seen[-1] == 1 and seen == sorted(seen) and len(seen) > 5
    assert logs and "프레임" in logs[-1]


def test_render_without_audio_has_no_audio_stream(tmp_path: Path):
    project = sample_project(photos=3)
    project = project.model_copy(
        update={"audio": project.audio.model_copy(update={"music": project.audio.music.model_copy(update={"id": None})})}
    )
    plan = short(plan_render(project, "review"), scenes=2, last=20)
    out = tmp_path / "silent.mp4"
    render_planned(project, plan, str(out), FastRenderOptions(preset="ultrafast", frame_concurrency=1, interpolator="bilinear"))
    info = probe_video(out)
    assert info["has_video"] and info["has_audio"] is False


def test_render_project_blocks_unapproved_publish_without_writing_a_file(tmp_path: Path):
    project = sample_project(photos=3, is_test_data=True)
    out = tmp_path / "blocked.mp4"
    with pytest.raises(ExportBlockedError):
        render_project(project, "publish", out)
    assert not out.exists()


def test_failed_encode_removes_partial_output_and_reports_ffmpeg_error(tmp_path: Path):
    project = sample_project(photos=3)
    plan = short(plan_render(project, "review"), scenes=2, last=15)
    out = tmp_path / "bad.mp4"
    with pytest.raises(RuntimeError, match="FFmpeg"):
        render_planned(project, plan, str(out), FastRenderOptions(preset="no-such-preset", frame_concurrency=1))
    assert not out.exists()
