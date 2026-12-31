from __future__ import annotations

import pytest

from realestate.lib.ad_phrases import scan_ad_text
from realestate.lib.compare.cards import build_comparison_cards
from realestate.lib.export_guard import plan_render
from realestate.lib.format import format_manwon
from realestate.lib.hash import sha256, stable_stringify
from realestate.lib.jsutil import js_len
from realestate.lib.links import parse_allowed_external_url
from realestate.lib.samples import sample_project
from realestate.lib.schema import BuildingRegistry
from realestate.lib.storyboard import FPS, build_storyboard
from realestate.lib.youtube import generate_youtube_copy


@pytest.mark.parametrize("photos", [5, 6, 8, 10])
@pytest.mark.parametrize("reported_count", [5, 0])
def test_video_layout_45_to_55_seconds_intro_3_seconds(photos: int, reported_count: int):
    p = sample_project(photos=photos, reported_count=reported_count)
    sb = plan_render(p, "review").storyboard
    assert sb.seconds >= 45
    assert sb.seconds <= 55
    first = sb.scenes[0]
    assert first.type == "intro"
    assert first.from_ == 0
    assert first.duration == 3 * FPS
    compare = [s for s in sb.scenes if s.type == "compare"]
    assert len(compare) == (1 if reported_count else 0)
    for c in compare:
        assert c.duration / FPS >= 6
        assert c.duration / FPS <= 8
    assert sb.scenes[-1].type == "office"
    assert any(s.type == "conditions" for s in sb.scenes)
    assert any(s.type == "details" for s in sb.scenes)


def test_photos_follow_user_order_and_unused_photos_are_dropped():
    p = sample_project(photos=6)
    photos = [x.model_copy(update={"order": 6 - i, "useInVideo": i != 1}) for i, x in enumerate(p.photos)]
    sb = build_storyboard(p.model_copy(update={"photos": photos}), [])
    ids = [s.photo.photoId for s in sb.scenes if s.type in ("intro", "photo")]
    assert ids == ["p6", "p5", "p4", "p3", "p1"]


def test_many_rows_split_cards_instead_of_shrinking_text():
    sb = build_storyboard(sample_project(), [])
    parts = [s for s in sb.scenes if s.type == "details"]
    assert len(parts) > 1
    assert all(len(s.rows) <= 5 for s in parts)


def test_registry_notices_are_shown_automatically():
    p = sample_project()
    q = p.model_copy(
        update={"listing": p.listing.model_copy(update={"buildingRegistry": BuildingRegistry(violationBuilding="YES", unregistered="YES")})}
    )
    rows = [r for s in build_storyboard(q, []).scenes if s.type == "details" for r in s.rows]
    assert ("표시 사항", "위반건축물, 미등기건물") in rows


def test_unknown_maintenance_is_shown_as_unavailable_not_zero():
    p = sample_project()
    fee = p.listing.maintenanceFee.model_copy(update={"status": "UNKNOWN", "monthlyKrw": None, "items": []})
    q = p.model_copy(update={"listing": p.listing.model_copy(update={"maintenanceFee": fee})})
    rows = [r for s in build_storyboard(q, []).scenes if s.type == "conditions" for r in s.rows]
    assert next(v for k, v in rows if k == "관리비") == "확인 불가"


def test_office_required_rows_remain_without_cards():
    sb = build_storyboard(sample_project(reported_count=0), [])
    office = next(s for s in sb.scenes if s.type == "office")
    assert [k for k, _ in office.rows] == ["중개사무소", "소재지", "연락처", "등록번호", "개업공인중개사"]


class TestYoutubeCopy:
    def test_description_contains_scope_period_count_query_date_and_source(self):
        y = generate_youtube_copy(sample_project())
        assert js_len(y.title) <= 100
        assert "가상한빛아파트" in y.title
        for s in [
            "이 매물 호가",
            "최근 신고 실거래 참고",
            "유효 5건",
            "전용 84.97㎡ ±5㎡",
            "최근 90일",
            "조회일 2026년 12월 29일",
            "국토교통부 실거래가 공개시스템 CSV",
            "등록번호: 11000-2026-00001",
            "개업공인중개사: 김가상",
            "남향 (거실·안방 등 주실 기준)",
        ]:
            assert s in y.description
        assert y.warnings == []

    def test_no_comparison_block_when_cards_are_omitted(self):
        y = generate_youtube_copy(sample_project(reported_count=2))
        assert "주변 비교 참고" not in y.description
        assert "[중개사무소]" in y.description
        assert "02-000-0000" in y.description

    def test_no_superiority_phrases_are_generated(self):
        y = generate_youtube_copy(sample_project())
        assert scan_ad_text(f"{y.title}\n{y.description}") == []
        assert "보증하지 않습니다" in y.description

    def test_card_labels_differ_for_asking_and_reported(self):
        cards = build_comparison_cards(sample_project()).cards
        assert cards[0].subjectLabel == "이 매물 호가"
        assert cards[0].title == "최근 신고 실거래 참고"


class TestHelpers:
    def test_naver_link_allows_only_https_on_allowed_domains(self):
        assert parse_allowed_external_url("https://new.land.naver.com/complexes/1").ok is True
        assert parse_allowed_external_url("http://new.land.naver.com/x").ok is False
        assert parse_allowed_external_url("https://evil.example.com/x").ok is False
        assert parse_allowed_external_url("https://new.land.naver.com.evil.com/x").ok is False
        assert parse_allowed_external_url("https://user:pw@new.land.naver.com/x").ok is False
        assert parse_allowed_external_url("javascript:alert(1)").ok is False

    def test_amount_format_missing_is_unavailable_not_zero(self):
        assert format_manwon(125000) == "12억 5,000만원"
        assert format_manwon(120000) == "12억원"
        assert format_manwon(9500) == "9,500만원"
        assert format_manwon(None) == "확인 불가"

    def test_sha256_and_stable_stringify(self):
        assert sha256("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        assert stable_stringify({"b": 1, "a": [2, None]}) == stable_stringify({"a": [2, None], "b": 1})
