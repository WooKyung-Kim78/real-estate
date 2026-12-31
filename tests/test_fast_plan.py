from __future__ import annotations

import re

import pytest

from realestate.lib.export_guard import plan_render
from realestate.lib.fast_plan import (
    BASE_HEADROOM,
    LAST_FADE_OUT,
    OVERLAP,
    audio_plan,
    base_size,
    build_audio_filter,
    crop_window,
    layers_at,
    overlay_frames,
    overlay_index_at,
    overlay_manifest,
    photo_geometry,
    scene_total,
)
from realestate.lib.motion import MotionState, motion_at, motion_sequence
from realestate.lib.narration import SceneClip
from realestate.lib.samples import sample_project
from realestate.lib.schema import AudioConfig, MusicConfig, NarrationConfig, Project

W = 1080
H = 1920


def plan():
    return plan_render(sample_project(approved=False), "review")


class TestPhotoMotionMatchesCss:
    @staticmethod
    def css_map(m: MotionState, iw: float, ih: float, x: float, y: float) -> tuple[float, float]:
        """ListingVideo 의 PhotoFrame 과 같은 식을 독립적으로 다시 적는다 (object-fit: cover → object-position → translate/scale)"""
        c = max(W / iw, H / ih)
        left = ((W - iw * c) * m.posX) / 100
        top = ((H - ih * c) * m.posY) / 100
        x0 = left + c * x
        y0 = top + c * y
        return (m.scale * (x0 - W / 2) + W / 2 + (m.tx * W) / 100, m.scale * (y0 - H / 2) + H / 2 + (m.ty * H) / 100)

    def test_work_to_output_transform_matches_css_for_all_motions_and_progress(self):
        motions = motion_sequence([f"p{i}" for i in range(16)])
        for iw, ih in [(4000, 3000), (3000, 4000), (1920, 1080), (1000, 1000)]:
            for mo in motions:
                for p in [0, 0.3, 0.77, 1]:
                    g = photo_geometry(mo, p, iw, ih, W, H)
                    b = base_size(iw, ih, W, H).b
                    for x, y in [(0, 0), (iw / 2, ih / 2), (iw * 0.9, ih * 0.2)]:
                        ex, ey = self.css_map(motion_at(mo, p), iw, ih, x, y)
                        assert g.r * (x * b) + g.ox == pytest.approx(ex, abs=5e-7)
                        assert g.r * (y * b) + g.oy == pytest.approx(ey, abs=5e-7)

    def test_working_resolution_only_shrinks(self):
        for mo in motion_sequence([f"q{i}" for i in range(32)]):
            for p in [0, 0.5, 1]:
                assert photo_geometry(mo, p, 4000, 3000, W, H).r < 1
        assert BASE_HEADROOM > 1.2

    def test_crop_window_covers_output_and_remainder_is_sub_pixel(self):
        iw, ih = 4000, 3000
        bs = base_size(iw, ih, W, H)
        for mo in motion_sequence([f"w{i}" for i in range(24)]):
            for p in [0, 0.25, 0.5, 0.75, 1]:
                g = photo_geometry(mo, p, iw, ih, W, H)
                win = crop_window(g, W, H, bs.width, bs.height)
                assert win.left >= 0
                assert win.top >= 0
                assert win.left + win.width <= bs.width
                assert win.top + win.height <= bs.height
                assert win.dx <= 1e-9
                assert win.dx > -g.r - 1e-9
                assert win.dy <= 1e-9
                # 창을 r 배로 줄이고 (dx, dy) 만큼 옮긴 영역이 [0,W]×[0,H] 를 모두 덮는다
                assert win.dx + win.width * g.r >= W - 1e-6
                assert win.dy + win.height * g.r >= H - 1e-6


class TestSceneOverlap:
    def test_scenes_overlap_and_alpha_ramps_up(self):
        sb = plan().storyboard
        second = sb.scenes[1]
        before = layers_at(sb, second.from_ - 1)
        assert len(before) == 1
        assert before[0].scene == 0
        assert before[0].alpha == 1
        start = layers_at(sb, second.from_)
        assert [layer.scene for layer in start] == [0, 1]
        assert start[1].alpha == 0
        mid = layers_at(sb, second.from_ + OVERLAP // 2)
        assert mid[1].alpha == pytest.approx(0.5, abs=5e-7)
        assert [layer.scene for layer in layers_at(sb, second.from_ + OVERLAP)] == [1]

    def test_first_scene_visible_from_start_and_last_fades_out(self):
        sb = plan().storyboard
        first = layers_at(sb, 0)
        assert [(layer.scene, layer.f, layer.alpha) for layer in first] == [(0, 0, 1)]
        last_idx = len(sb.scenes) - 1
        total = scene_total(sb, last_idx)
        assert total == sb.scenes[last_idx].duration
        near = layers_at(sb, sb.totalFrames - 1)
        assert len(near) == 1
        assert near[0].alpha == pytest.approx(1 / LAST_FADE_OUT, abs=5e-7)
        assert layers_at(sb, sb.totalFrames - LAST_FADE_OUT - 1)[0].alpha == 1

    def test_every_frame_has_at_least_one_layer(self):
        sb = plan().storyboard
        for g in range(sb.totalFrames):
            assert len(layers_at(sb, g)) > 0


class TestStillManifest:
    def test_stills_per_scene_type(self):
        sb = plan().storyboard
        for s in sb.scenes:
            frames = overlay_frames(s)
            assert frames[0] == 0
            if s.type in ("intro", "photo", "compare"):
                assert frames == [0]
            else:
                end = 20 + 6 * (len(s.rows) - 1)
                assert frames[-1] == end
                assert end < s.duration

    def test_index_picks_nearest_earlier_still_and_manifest_is_in_scene_order(self):
        assert overlay_index_at([0, 2, 4, 6], 0) == 0
        assert overlay_index_at([0, 2, 4, 6], 3) == 1
        assert overlay_index_at([0, 2, 4, 6], 99) == 3
        sb = plan().storyboard
        manifest = overlay_manifest(sb)
        assert (manifest[0].scene, manifest[0].f) == (0, 0)
        assert all(i == 0 or m.scene >= manifest[i - 1].scene for i, m in enumerate(manifest))
        assert len({m.scene for m in manifest}) == len(sb.scenes)


class TestAudio:
    @staticmethod
    def with_audio() -> Project:
        p = sample_project(approved=False)
        audio = AudioConfig(
            music=MusicConfig(id="bright-morning.wav", volume=0.2),
            narration=NarrationConfig(enabled=False, voice="", generatedAt="", clips=[]),
        )
        return p.model_copy(update={"audio": audio})

    def test_music_only_has_loop_and_fade_expression_and_full_volume(self):
        p = self.with_audio()
        sb = plan_render(p, "review").storyboard
        a = audio_plan(p, sb)
        assert a.music is not None
        assert (a.music.file, a.music.volume) == ("bright-morning.wav", 0.2)
        assert a.clips == []
        f = build_audio_filter(a, loudnorm=False)
        assert f is not None
        assert "[1:a]atrim=duration=" in f.graph
        assert "volume='0.2*min(1,t/1)*min(1,max(0,(" in f.graph
        assert "[aout]" in f.graph
        assert "loudnorm" not in f.graph

    def test_narration_scene_starts_after_delay_and_music_is_lowered(self):
        p = self.with_audio()
        sb = plan_render(p, "review").storyboard
        sb.scenes[1].narration = SceneClip("user-media/aaaaaaaaaaaaaaaa.wav", 3)
        a = audio_plan(p, sb)
        assert a.music is not None
        assert a.music.volume == pytest.approx(0.12, abs=5e-7)
        assert [(c.src, c.startSec) for c in a.clips] == [("user-media/aaaaaaaaaaaaaaaa.wav", (sb.scenes[1].from_ + 8) / 30)]
        f = build_audio_filter(a, loudnorm=True)
        assert f is not None
        assert "adelay=" in f.graph
        assert "amix=inputs=2:duration=longest:normalize=0" in f.graph
        assert "loudnorm=I=-16" in f.graph
        assert re.search(r"\[2:a\].*adelay=\d+:all=1\[n0\]", f.graph)

    def test_no_sound_means_no_filter(self):
        p = sample_project(approved=False)
        none = p.model_copy(update={"audio": p.audio.model_copy(update={"music": MusicConfig(id=None, volume=0.18)})})
        assert build_audio_filter(audio_plan(none, plan_render(none, "review").storyboard), loudnorm=True) is None
