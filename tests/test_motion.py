from __future__ import annotations

import json

import pytest

from realestate.lib.export_guard import plan_render
from realestate.lib.motion import MOTION_KINDS, hash_string, motion_at, motion_for, motion_sequence, mulberry32
from realestate.lib.samples import sample_project


def ids(n: int, prefix: str = "p") -> list[str]:
    return [f"{prefix}{i + 1}" for i in range(n)]


class TestSeededMotion:
    def test_same_photos_give_same_motion(self):
        assert motion_sequence(ids(10)) == motion_sequence(ids(10))
        assert motion_sequence(["a", "b", "c"]) != motion_sequence(["x", "y", "z"])
        assert hash_string("p1") == hash_string("p1")
        r = mulberry32(42)
        a = [r(), r(), r()]
        r2 = mulberry32(42)
        assert [r2(), r2(), r2()] == a

    def test_adjacent_motions_differ_and_variety_is_used(self):
        for prefix in ["p", "ph-", "room"]:
            seq = motion_sequence(ids(10, prefix))
            for i in range(1, len(seq)):
                assert seq[i].kind != seq[i - 1].kind, f"{prefix}{i}"
            assert len({m.kind for m in seq}) >= 4
        assert motion_sequence([]) == []

    def test_edges_never_revealed(self):
        for kind in MOTION_KINDS:
            for seed in range(40):
                m = motion_for(kind, mulberry32(seed))
                k = 0
                while k * 0.05 <= 1.0001:
                    p = k * 0.05
                    v = motion_at(m, p)
                    assert v.scale >= 1 + (2 * max(abs(v.tx), abs(v.ty))) / 100 - 1e-9, f"{kind}@{p}"
                    assert v.scale <= 1.21
                    for pos in (v.posX, v.posY):
                        assert pos >= 0
                        assert pos <= 100
                    k += 1

    def test_every_motion_moves_and_progress_is_clamped(self):
        for kind in MOTION_KINDS:
            m = motion_for(kind, mulberry32(7))
            a = motion_at(m, 0)
            b = motion_at(m, 1)
            assert json.dumps(a.__dict__) != json.dumps(b.__dict__)
            assert motion_at(m, -1) == a
            assert motion_at(m, 5) == b


@pytest.mark.parametrize("photos", [5, 8, 10])
def test_storyboard_has_motion_per_photo_scene(photos: int):
    sb = plan_render(sample_project(photos=photos), "review").storyboard
    with_motion = [s for s in sb.scenes if s.type in ("intro", "photo")]
    assert len(with_motion) == photos
    assert all(getattr(s, "motion", None) for s in with_motion)
    assert sb.seconds >= 45
    assert sb.seconds <= 55
    first = sb.scenes[0]
    assert first.type == "intro"
    assert first.from_ == 0
    assert first.duration == 90
