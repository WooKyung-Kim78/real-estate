"""영상 글씨·카드 정지 화면(Pillow) 점검: 크기, 글씨가 실제로 그려지는지, 긴 한글이 영역 안에서 줄 바꿈 되는지."""

from __future__ import annotations

import numpy as np
import pytest

from realestate.lib.export_guard import plan_render
from realestate.lib.samples import sample_project
from realestate.lib.schema import Project
from realestate.paths import asset_dir
from realestate.render.overlay import H, OverlayPainter, W, font_faces, layout_text

CONTENT_W = W - 64 - 130


@pytest.fixture(scope="module")
def project() -> Project:
    return sample_project(photos=4)


@pytest.fixture(scope="module")
def plan(project: Project):
    return plan_render(project, "review")


@pytest.fixture(scope="module")
def painter(project: Project, plan) -> OverlayPainter:
    return OverlayPainter(project, plan.storyboard.scenes, None)


def first_scene(plan, kind: str) -> int:
    return next(i for i, s in enumerate(plan.storyboard.scenes) if s.type == kind)


def bright(px: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> int:
    """영역 안에서 거의 흰색이고 불투명한(= 글씨 속) 화소 수"""
    r = px[y0:y1, x0:x1]
    return int(((r[..., :3].min(axis=2) > 235) & (r[..., 3] > 235)).sum())


class TestStills:
    def test_every_scene_type_is_rgba_1080x1920(self, plan, painter):
        kinds = set()
        for i, s in enumerate(plan.storyboard.scenes):
            px = painter.still(i, 0)
            assert px.shape == (H, W, 4) and px.dtype == np.uint8
            kinds.add(s.type)
        assert kinds == {"intro", "photo", "conditions", "details", "compare", "office"}

    def test_photo_scenes_are_transparent_with_dark_gradients(self, plan, painter):
        px = painter.still(first_scene(plan, "photo"), 0)
        a = px[..., 3]
        # 위 55% → 0, 아래 0 → 78% 검정 그라데이션과 그 사이 투명한 영역
        assert abs(int(a[0, 1070]) - 140) <= 1 and a[519, 1070] <= 1
        assert a[800, 1070] == 0
        assert abs(int(a[H - 1, 1070]) - 199) <= 1
        assert (px[0, 1070, :3] == 0).all()

    def test_photo_scene_draws_label_counter_and_footer(self, plan, painter, project):
        i = first_scene(plan, "photo")
        px = painter.still(i, 0)
        s = plan.storyboard.scenes[i]
        # 공간 라벨 칩(왼쪽 위): 반투명 남색 배경 위 흰 글씨
        assert bright(px, 280, 380, 64, 400) > 200
        assert px[300, 70, 3] > 150 and px[300, 70, 2] > px[300, 70, 0]
        # 번호 칩 오른쪽 끝은 1080 - (130 - 40) = 990
        chip = (px[295:370, 600:1080, 2] > 0).any(axis=0).nonzero()[0] + 600
        assert chip.max() == 989
        assert s.type == "photo" and s.photo.spaceLabel
        # 하단 중개사무소 문구: 안전 영역 안(화면 아래 600px 위)
        assert bright(px, H - 600 - 180, H - 600, 64, W - 130) > 200
        assert bright(px, H - 560, H, 0, W) == 0

    def test_intro_has_accent_chip_and_white_headline(self, plan, painter):
        px = painter.still(first_scene(plan, "intro"), 0)
        assert tuple(px[340, 70]) == (255, 209, 102, 255)
        assert bright(px, 395, 520, 64, 700) > 500

    def test_info_cards_are_opaque_and_rows_appear_in_order(self, plan, painter):
        i = first_scene(plan, "conditions")
        s = plan.storyboard.scenes[i]
        end = 20 + 6 * (len(s.rows) - 1)
        before, after = painter.still(i, 0), painter.still(i, end)
        assert (before[..., 3] == 255).all() and (after[..., 3] == 255).all()
        assert (after[..., :3].astype(int) - before[..., :3]).clip(0).sum() > 50_000 * len(s.rows) // 2
        # 행이 나타나기 전에는 제목만 있고, 중간 프레임에서는 앞선 행만 보인다
        mid = painter.still(i, 20)
        ink = lambda px: int((px[..., :3].max(axis=2) > 140).sum())
        assert ink(before) < ink(mid) < ink(after)

    def test_compare_card_is_opaque_and_inside_safe_area(self, plan, painter):
        px = painter.still(first_scene(plan, "compare"), 0)
        assert (px[..., 3] == 255).all()
        text = px[..., :3].max(axis=2) > 150
        ys, xs = text.nonzero()
        assert ys.min() >= 280 and ys.max() < H - 560 + 8
        assert xs.min() >= 60 and xs.max() <= W - 130 + 4

    def test_watermark_banner_and_diagonal_text(self, project, plan):
        text = plan.watermark
        assert text
        with_wm = OverlayPainter(project, plan.storyboard.scenes, text)
        i = first_scene(plan, "conditions")
        px, plain = with_wm.still(i, 0), OverlayPainter(project, plan.storyboard.scenes, None).still(i, 0)
        assert px[10, 5, 0] > 150 and px[10, 5, 1] < 60  # 위쪽 빨간 띠
        assert not (plain[10, 5, 0] > 150 and plain[10, 5, 1] < 60)
        # 대각선 큰 글씨가 화면 가운데 부근에 있다
        diff = (px.astype(int) - plain).any(axis=2)
        assert diff[800:1100, 100:980].sum() > 3000
        # 사진 장면은 투명 화면 위에 워터마크도 투명한 채로 얹힌다
        ph = with_wm.still(first_scene(plan, "photo"), 0)
        assert ph[H // 2 + 200, 3, 3] <= 100

    def test_font_falls_back_to_system_when_font_files_are_missing(self, project, plan, tmp_path):
        p = OverlayPainter(project, plan.storyboard.scenes, None, assets=tmp_path)  # public/fonts 없음
        px = p.still(first_scene(plan, "intro"), 0)
        assert bright(px, 395, 520, 64, 700) > 500
        assert all("BinggraeSamanco" not in f.path for f in font_faces("binggrae", True, str(tmp_path)))

    def test_system_font_selection(self, project, plan):
        sys_project = project.model_copy(update={"videoFont": "system"})
        px = OverlayPainter(sys_project, plan.storyboard.scenes, None).still(first_scene(plan, "intro"), 0)
        assert bright(px, 395, 520, 64, 700) > 500
        if (asset_dir() / "fonts" / "BinggraeSamanco.ttf").exists():
            assert font_faces("binggrae", False, str(asset_dir()))[0].path != font_faces("system", False, str(asset_dir()))[0].path


class TestTypesetting:
    LONG = "서울특별시 마포구 상암동 월드컵북로 396 누리꿈스퀘어 비즈니스타워 1층 가상 한빛공인중개사사무소 마포상암월드컵파크점"

    def test_long_korean_wraps_inside_the_box(self):
        b = layout_text(self.LONG, 38, bold=True, line_height=1.35, wrap="normal", width=CONTENT_W)
        assert len(b.lines) >= 2
        assert all(ln.width <= CONTENT_W + 0.01 for ln in b.lines)
        assert "".join(ch for ln in b.lines for ch, _, _ in ln.glyphs) == self.LONG.replace(" ", "")
        assert b.height == pytest.approx(len(b.lines) * 38 * 1.35)

    def test_keep_all_breaks_only_at_spaces(self):
        text = "남향 거실이라 오후까지 햇빛이 길게 들어오는 넓은 창과 확 트인 전망입니다"
        b = layout_text(text, 62, bold=True, line_height=1.35, wrap="keep-all", width=800)
        assert len(b.lines) >= 2 and all(ln.width <= 800.01 for ln in b.lines)
        flat = text.replace(" ", "")
        word_ends = set(np.cumsum([len(w) for w in text.split()]).tolist())
        pos = 0
        for ln in b.lines:
            pos += len(ln.glyphs)
            assert pos in word_ends  # 줄이 끊긴 자리는 항상 단어 끝
        assert pos == len(flat)

    def test_normal_wrap_may_break_inside_hangul_words_but_nowrap_never_wraps(self):
        word = "가나다라마바사아자차카타파하" * 6
        assert len(layout_text(word, 40, wrap="normal", width=500).lines) >= 2
        assert len(layout_text(word, 40, wrap="keep-all", width=500).lines) == 1  # 한 단어는 넘쳐도 그대로 둔다
        assert len(layout_text(self.LONG, 40, wrap="nowrap", width=500).lines) == 1

    def test_hyphenated_numbers_and_punctuation_do_not_start_a_line(self):
        b = layout_text("Walk-in closet 드레스룸 (붙박이장 포함) 2026-12-29 기준 안내입니다.", 62, bold=True, wrap="keep-all", width=800)
        assert not any(ln.glyphs and ln.glyphs[0][0] in ").,%" for ln in b.lines)

    def test_line_height_uses_rounded_font_metrics(self):
        normal = layout_text("가", 68, bold=True, wrap="nowrap")
        assert normal.line_h == round(normal.faces[0].ascent * 68) + round(normal.faces[0].descent * 68)
        fixed = layout_text("가", 60, bold=True, line_height=1.25, wrap="nowrap")
        assert fixed.line_h == 75
