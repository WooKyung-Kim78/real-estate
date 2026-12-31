"""렌더 직전 소리 점검(sanitize_audio_for_render)과 FFmpeg 인자 구성. (TypeScript src/lib/narration.test.ts 의 ‘렌더 직전 소리 점검’ 이식)"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from realestate.lib.compare.cards import build_comparison_cards
from realestate.lib.export_guard import plan_render
from realestate.lib.narration import narration_hash, scene_narration_text
from realestate.lib.samples import sample_project
from realestate.lib.schema import NarrationClip, NarrationConfig, Project
from realestate.lib.storyboard import build_storyboard
from realestate.render.fast_render import FastRenderOptions, build_ffmpeg_args
from realestate.render.render_video import sanitize_audio_for_render


def with_narration(p: Project, clip_seconds: float | Callable[[str], float | None], voice: str = "sapi:Test") -> Project:
    scenes = build_storyboard(p, build_comparison_cards(p).cards).scenes
    clips = []
    for s in scenes:
        t = scene_narration_text(s, p)
        if not t:
            continue
        sec = clip_seconds(t) if callable(clip_seconds) else clip_seconds
        if sec is None:
            continue
        clips.append(NarrationClip(textHash=narration_hash(t, voice), src=f"user-media/{'a' * 32}.wav", seconds=sec))
    narration = NarrationConfig(enabled=True, voice=voice, generatedAt="x", clips=clips)
    return p.model_copy(update={"audio": p.audio.model_copy(update={"narration": narration})})


class TestSanitizeAudioForRender:
    def test_missing_music_and_clips_are_dropped_instead_of_failing_the_render(self, tmp_path: Path):
        root, media = tmp_path / "root", tmp_path / "media"
        root.mkdir()
        media.mkdir()
        p = with_narration(sample_project(), 3)
        missing, notes = sanitize_audio_for_render(p, root, media)
        assert missing.audio.music.id is None
        assert missing.audio.narration.clips == []
        assert len(notes) == 2

        (root / "public" / "music").mkdir(parents=True)
        (root / "public" / "music" / "bright-morning.wav").write_bytes(b"x")
        (media / f"{'a' * 32}.wav").write_bytes(b"x")
        ok, ok_notes = sanitize_audio_for_render(p, root, media)
        assert ok is p
        assert ok_notes == []

    def test_clips_without_a_media_dir_are_dropped_and_the_original_is_not_modified(self, tmp_path: Path):
        p = with_narration(sample_project(), 3)
        out, notes = sanitize_audio_for_render(p, tmp_path, None)
        assert out.audio.narration.clips == [] and out is not p
        assert len(p.audio.narration.clips) > 0 and p.audio.music.id == "bright-morning.wav"
        assert any("음성" in n for n in notes)

    def test_muted_narration_is_left_alone(self, tmp_path: Path):
        p = sample_project()
        (tmp_path / "public" / "music").mkdir(parents=True)
        (tmp_path / "public" / "music" / "bright-morning.wav").write_bytes(b"x")
        out, notes = sanitize_audio_for_render(p, tmp_path, None)
        assert out is p and notes == []


class TestFfmpegArgs:
    def test_rawvideo_pipe_input_and_tv_range_bt709_h264(self, monkeypatch: pytest.MonkeyPatch):
        for k in ("RENDER_PRESET", "RENDER_ENCODE_THREADS"):
            monkeypatch.delenv(k, raising=False)
        project = sample_project()
        plan = plan_render(project, "review")
        a = build_ffmpeg_args(project, plan, "out.mp4", FastRenderOptions())
        joined = " ".join(a)
        assert "-f rawvideo -pix_fmt rgb24 -s 1080x1920 -framerate 30 -i -" in joined
        assert "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p" in joined
        assert "-c:v libx264 -preset medium -crf 18 -profile:v high" in joined
        assert "-colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv" in joined
        assert "-movflags +faststart" in joined and a[-1] == "out.mp4"
        assert "loudnorm=I=-16:TP=-1.5:LRA=11" in joined  # 음악 있음 → 음량 정규화·AAC
        assert "-stream_loop -1" in joined and "-c:a aac -b:a 192k -ar 48000" in joined
        assert a[a.index("-t") + 1] == str(plan.storyboard.totalFrames / 30)

    def test_no_audio_means_no_audio_args_and_options_override_env(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("RENDER_PRESET", "fast")
        monkeypatch.setenv("RENDER_ENCODE_THREADS", "3")
        project = sample_project()
        project = project.model_copy(
            update={"audio": project.audio.model_copy(update={"music": project.audio.music.model_copy(update={"id": None})})}
        )
        plan = plan_render(project, "review")
        a = build_ffmpeg_args(project, plan, "o.mp4", FastRenderOptions())
        assert "-filter_complex" not in a and "-c:a" not in a and "[aout]" not in a
        assert a[a.index("-preset") + 1] == "fast" and a[a.index("-threads") + 1] == "3"
        b = build_ffmpeg_args(project, plan, "o.mp4", FastRenderOptions(preset="ultrafast", encode_threads=2, crf=23, loudnorm=False))
        assert b[b.index("-preset") + 1] == "ultrafast" and b[b.index("-threads") + 1] == "2" and b[b.index("-crf") + 1] == "23"

    def test_missing_clip_file_is_reported(self, tmp_path: Path):
        project = with_narration(sample_project(), 2)
        plan = plan_render(project, "review")
        with pytest.raises(FileNotFoundError):
            build_ffmpeg_args(project, plan, "o.mp4", FastRenderOptions(media_dir=tmp_path))
