"""프레임 합성 점검: 사진 확대·이동 기하(fast_plan 과 일치), 장면 전환 끝점, 워터마크 위치, 같은 카드 재사용 열쇠."""

from __future__ import annotations

import numpy as np
import pytest

from realestate.lib.export_guard import plan_render
from realestate.lib.fast_plan import OVERLAP, base_size, overlay_frames, overlay_index_at, photo_geometry, scene_total
from realestate.lib.motion import PhotoMotion
from realestate.lib.samples import sample_project
from realestate.render.fast_render import FrameComposer, H, PhotoBase, W, load_photo, warp_photo

IW, IH = 1200, 2000


def ramp_photo() -> PhotoBase:
    """x 좌표가 R, y 좌표가 G 로 들어 있는 사진(작업 해상도). 보간 결과에서 화면 좌표 → 사진 좌표 대응을 읽을 수 있다."""
    size = base_size(IW, IH, W, H)
    xs = np.arange(size.width)[None, :] * 250.0 / (size.width - 1)
    ys = np.arange(size.height)[:, None] * 250.0 / (size.height - 1)
    data = np.zeros((size.height, size.width, 3), np.uint8)
    data[..., 0] = np.broadcast_to(xs, (size.height, size.width)).astype(np.uint8)
    data[..., 1] = np.broadcast_to(ys, (size.height, size.width)).astype(np.uint8)
    data[..., 2] = 128
    return PhotoBase(data, size.width, size.height, IW, IH)


MOTION = PhotoMotion("driftDown", (1.08, 1.18), (30, 70), (25, 75), (3, -3), (3, -3))


class TestPhotoGeometry:
    @pytest.mark.parametrize("interpolator", ["bicubic", "bilinear"])
    @pytest.mark.parametrize("p", [0.0, 0.37, 1.0])
    def test_output_pixels_follow_fast_plan_geometry(self, interpolator, p):
        pb = ramp_photo()
        g = photo_geometry(MOTION, p, IW, IH, W, H)
        out = np.empty((H, W, 3), np.uint8)
        warp_photo(pb, g, out, interpolator)
        # 출력 화소 중심 (x+0.5, y+0.5) 은 작업 해상도 좌표 (x+0.5-ox)/r 에서 왔다 → 화소 번호는 거기서 0.5 를 뺀 값
        for x, y in [(0, 0), (1079, 0), (540, 960), (13, 1500), (1079, 1919), (700, 77)]:
            sx = (x + 0.5 - g.ox) / g.r - 0.5
            sy = (y + 0.5 - g.oy) / g.r - 0.5
            assert 0 <= sx <= pb.bw - 1 and 0 <= sy <= pb.bh - 1, "배율이 이동보다 커서 사진이 화면을 항상 채운다"
            assert out[y, x, 0] == pytest.approx(sx * 250.0 / (pb.bw - 1), abs=1.6)
            assert out[y, x, 1] == pytest.approx(sy * 250.0 / (pb.bh - 1), abs=1.6)
            assert out[y, x, 2] == 128

    def test_zoom_in_shrinks_the_visible_source_window(self):
        pb = ramp_photo()
        zoom = PhotoMotion("zoomIn", (1.02, 1.2), (50, 50), (50, 50), (0, 0), (0, 0))
        spans = []
        for p in (0.0, 1.0):
            out = np.empty((H, W, 3), np.uint8)
            warp_photo(pb, photo_geometry(zoom, p, IW, IH, W, H), out)
            spans.append(int(out[960, 1079, 0]) - int(out[960, 0, 0]))
        assert spans[1] < spans[0]
        assert spans[1] / spans[0] == pytest.approx(1.02 / 1.2, rel=0.03)

    def test_bicubic_and_bilinear_agree_on_smooth_photos(self):
        pb = ramp_photo()
        g = photo_geometry(MOTION, 0.6, IW, IH, W, H)
        a, b = np.empty((H, W, 3), np.uint8), np.empty((H, W, 3), np.uint8)
        warp_photo(pb, g, a, "bicubic")
        warp_photo(pb, g, b, "bilinear")
        assert np.abs(a.astype(int) - b).max() <= 2

    def test_load_photo_resizes_once_to_base_size(self, tmp_path):
        from PIL import Image

        f = tmp_path / "p.png"
        Image.new("RGB", (IW // 2, IH // 2), (10, 200, 30)).save(f)
        pb = load_photo(f)
        size = base_size(IW // 2, IH // 2, W, H)
        assert (pb.bw, pb.bh, pb.iw, pb.ih) == (size.width, size.height, IW // 2, IH // 2)
        assert pb.data.shape == (size.height, size.width, 3) and tuple(pb.data[5, 5]) == (10, 200, 30)

    def test_load_photo_applies_exif_orientation_and_flattens_alpha(self, tmp_path):
        from PIL import Image

        im = Image.new("RGB", (400, 200), (255, 0, 0))
        exif = Image.Exif()
        exif[0x0112] = 6  # 오른쪽으로 90도 → 세로 사진
        f = tmp_path / "rot.jpg"
        im.save(f, exif=exif)
        pb = load_photo(f)
        assert (pb.iw, pb.ih) == (200, 400)
        assert pb.bh > pb.bw
        rgba = Image.new("RGBA", (200, 400), (255, 255, 255, 0))
        rgba.save(tmp_path / "t.png")
        assert tuple(load_photo(tmp_path / "t.png").data[10, 10]) == (0, 0, 0)


@pytest.fixture(scope="module")
def review():
    project = sample_project(photos=4)
    plan = plan_render(project, "review")
    return project, plan, FrameComposer(project, plan)


class TestComposition:
    def scene_frame(self, comp: FrameComposer, i: int, f: int) -> np.ndarray:
        buf = np.empty((H, W, 3), np.uint8)
        comp._scene_frame(i, f, buf)
        return buf

    def test_crossfade_endpoints_equal_the_scene_frames(self, review):
        _, plan, comp = review
        sb = plan.storyboard
        for i in (0, 1):  # 사진→사진, 사진→카드
            a, b = sb.scenes[i], sb.scenes[i + 1]
            start = comp.compose(b.from_)
            assert np.array_equal(start, self.scene_frame(comp, i, b.from_ - a.from_))  # 새 장면 투명도 0
            end = comp.compose(b.from_ + OVERLAP)
            assert np.array_equal(end, self.scene_frame(comp, i + 1, OVERLAP))  # 앞 장면은 이미 사라지고 새 장면 투명도 1
            mid = comp.compose(b.from_ + OVERLAP // 2).astype(int)
            lo = self.scene_frame(comp, i, b.from_ - a.from_ + OVERLAP // 2).astype(int)
            hi = self.scene_frame(comp, i + 1, OVERLAP // 2).astype(int)
            assert np.abs(mid - (lo + hi) / 2).max() <= 1

    def test_first_frame_has_no_fade_and_last_scene_fades_to_background(self, review):
        _, plan, comp = review
        sb = plan.storyboard
        assert np.array_equal(comp.compose(0), self.scene_frame(comp, 0, 0))
        last = comp.compose(sb.totalFrames - 1).astype(int)
        full = self.scene_frame(comp, len(sb.scenes) - 1, scene_total(sb, len(sb.scenes) - 1) - 1).astype(int)
        assert np.abs(last - full).mean() > 0.5  # 배경색 쪽으로 어두워진다

    def test_review_watermark_is_on_top_of_every_frame(self, review):
        project, plan, comp = review
        for g in (10, 400, plan.storyboard.totalFrames - 30):
            frame = comp.compose(g)
            banner = frame[8:80, 20:1060].reshape(-1, 3).astype(int)
            assert (banner[:, 0] - banner[:, 1] > 80).mean() > 0.6  # 위쪽 빨간 띠
        publish_plan = plan_render(project, "publish")
        assert publish_plan.watermark is None
        clean = FrameComposer(project, publish_plan).compose(10)
        assert not ((clean[8:80, 20:1060, 0].astype(int) - clean[8:80, 20:1060, 1]) > 80).mean() > 0.6

    def test_static_key_repeats_only_for_unmoving_cards(self, review):
        _, plan, comp = review
        sb = plan.storyboard
        photo = sb.scenes[1]
        assert comp.static_key(photo.from_ + 40) is None
        cond = next(s for s in sb.scenes if s.type == "conditions")
        end = overlay_frames(cond)[-1]
        k1, k2 = comp.static_key(cond.from_ + end + 3), comp.static_key(cond.from_ + end + 4)
        assert k1 is not None and k1 == k2
        assert comp.static_key(cond.from_ + 14) != comp.static_key(cond.from_ + 20)
        assert overlay_index_at(overlay_frames(cond), end + 3) == len(overlay_frames(cond)) - 1
        same = comp.compose(cond.from_ + end + 3)
        assert np.array_equal(same, comp.compose(cond.from_ + end + 4))

    def test_card_rows_fade_in_over_frames(self, review):
        _, plan, comp = review
        cond = next(s for s in plan.storyboard.scenes if s.type == "conditions")
        a = comp.compose(cond.from_ + 12).astype(int)
        b = comp.compose(cond.from_ + 24).astype(int)
        c = comp.compose(cond.from_ + 40).astype(int)
        ink = lambda f: int((f.max(axis=2) > 140).sum())
        assert ink(a) < ink(b) < ink(c)
