from __future__ import annotations

import math
import re
from collections.abc import Callable

from realestate.lib.compare.cards import build_comparison_cards
from realestate.lib.narration import find_clip, narration_hash, scene_narration_text, speakable
from realestate.lib.samples import sample_project
from realestate.lib.schema import NarrationClip, NarrationConfig, Project
from realestate.lib.storyboard import FPS, NARRATION_DELAY, build_storyboard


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


class TestNarrationText:
    def test_speakable_expands_units_symbols_and_dates(self):
        assert speakable("전용 84.97㎡ ±5㎡") == "전용 84.97제곱미터 플러스 마이너스 5제곱미터"
        assert speakable("11억 7,000만원 ~ 12억 2,500만원") == "11억 7000만원 에서 12억 2500만원"
        assert speakable("2026-12-29 기준 · 최근 90일") == "2026년 12월 29일 기준, 최근 90일"

    def test_reads_only_facts_shown_on_screen(self):
        p = sample_project()
        photos = [
            x.model_copy(update={"caption": "싱크대 옆으로 이어지는 조리대", "spaceLabel": "주방"}) if i == 1 else x
            for i, x in enumerate(p.photos)
        ]
        photo_caption = p.model_copy(update={"photos": photos})
        scenes = build_storyboard(photo_caption, build_comparison_cards(photo_caption).cards).scenes

        def text(type_: str) -> list[str]:
            return [scene_narration_text(s, photo_caption) for s in scenes if s.type == type_]

        assert text("intro")[0] == "아파트 마포구 상암동 매매, 전용 84.97제곱미터."
        assert any(t.startswith("주방 싱크대 옆으로 이어지는 조리대") for t in text("photo"))
        assert "매매가 12억 5000만원" in " ".join(text("conditions"))
        assert "(정액)" not in " ".join(text("conditions"))  # 괄호 보충 설명은 읽지 않는다
        assert "방 3개, 욕실 2개" in " ".join(text("details"))
        assert "소재지" not in " ".join(text("details"))  # 긴 소재지는 인트로에서만
        assert "같은 단지" in text("compare")[0]
        assert "보증하지 않습니다" in text("compare")[0]
        assert "개업공인중개사 김가상" in text("office")[0]
        assert all(not re.search(r"최저가|급매|시세보다", scene_narration_text(s, photo_caption)) for s in scenes)

    def test_clip_is_used_only_when_text_and_voice_match(self):
        p = with_narration(sample_project(), 3)
        t = "마포구 상암동."
        assert find_clip(p, t) is None  # 저장된 클립에 없는 문장
        first = p.audio.narration.clips[0]
        text = scene_narration_text(build_storyboard(p, []).scenes[0], p)
        clip = find_clip(p, text)
        assert clip is not None
        assert clip.seconds == first.seconds
        other_voice = p.model_copy(
            update={"audio": p.audio.model_copy(update={"narration": p.audio.narration.model_copy(update={"voice": "sapi:Other"})})}
        )
        assert find_clip(other_voice, text) is None
        disabled = p.model_copy(
            update={"audio": p.audio.model_copy(update={"narration": p.audio.narration.model_copy(update={"enabled": False})})}
        )
        assert find_clip(disabled, text) is None


class TestSceneDurationFollowsNarration:
    def test_long_audio_extends_scenes_short_audio_does_not(self):
        base = sample_project()
        cards = build_comparison_cards(base).cards
        short = build_storyboard(with_narration(base, 1), cards)
        long = build_storyboard(with_narration(base, 9), cards)
        plain = build_storyboard(base, cards)
        assert short.totalFrames == plain.totalFrames
        assert long.totalFrames > plain.totalFrames
        for s in long.scenes:
            if s.narration:
                assert s.duration >= math.ceil((s.narration.seconds + 0.5) * FPS) + NARRATION_DELAY

    def test_stale_clips_are_dropped_with_warning_and_disabled_narration_changes_nothing(self):
        base = sample_project()
        stale = with_narration(base, 3, "sapi:Test")
        changed = stale.model_copy(
            update={"listing": stale.listing.model_copy(update={"salePriceManwon": 130000})}
        )  # 거래 조건 낭독문이 바뀜
        sb = build_storyboard(changed, build_comparison_cards(changed).cards)
        assert re.search(r"아나운서 음성이 없거나 최신이 아닌 장면이 \d+개", "\n".join(sb.warnings))
        assert next(s for s in sb.scenes if s.type == "conditions").narration is None
        assert next(s for s in sb.scenes if s.type == "intro").narration is not None
        off = stale.model_copy(
            update={"audio": stale.audio.model_copy(update={"narration": stale.audio.narration.model_copy(update={"enabled": False})})}
        )
        assert (
            build_storyboard(off, build_comparison_cards(off).cards).totalFrames
            == build_storyboard(base, build_comparison_cards(base).cards).totalFrames
        )
