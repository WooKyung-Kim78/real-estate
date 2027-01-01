from __future__ import annotations

import pytest

from realestate.lib.ad_phrases import scan_ad_text
from realestate.lib.approval import changed_versions, compute_versions, create_approval
from realestate.lib.compare.cards import build_comparison_cards
from realestate.lib.export_guard import plan_render
from realestate.lib.facts import condition_rows, maintenance_text
from realestate.lib.format import format_manwon
from realestate.lib.hash import hash_of, sha256, stable_stringify
from realestate.lib.jsutil import js_len
from realestate.lib.links import parse_allowed_external_url
from realestate.lib.samples import sample_project
from realestate.lib.schema import BuildingRegistry, OtherTerm
from realestate.lib.storyboard import FPS, build_storyboard
from realestate.lib.youtube import generate_youtube_copy
from realestate.render.overlay import BOTTOM_CARD, SAFE_TOP, H, OverlayPainter, TextStyle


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


def monthly_with_terms(p=None, **listing):
    p = p or sample_project()
    terms = [
        OtherTerm(kind="JEONSE", depositManwon=45000),
        OtherTerm(kind="MONTHLY_RENT", depositManwon=10000, monthlyRentManwon=55, note="2년 선납 가능"),
        OtherTerm(kind="YEARLY_RENT", priceManwon=1200),
    ]
    update = {
        "dealType": "MONTHLY_RENT",
        "salePriceManwon": None,
        "monthlyDepositManwon": 5000,
        "monthlyRentManwon": 70,
        "priceNegotiable": True,
        "otherTerms": terms,
        **listing,
    }
    return p.model_copy(update={"listing": p.listing.model_copy(update=update)})


class TestAllPriceConditionsAreShown:
    def test_monthly_rent_shows_deposit_rent_and_maintenance_together(self):
        p = monthly_with_terms(priceNegotiable=None, otherTerms=None)
        rows = dict(condition_rows(p.listing))
        assert (rows["보증금"], rows["월 차임"]) == ("5,000만원", "70만원")
        assert rows["관리비"].startswith("월 150,000원 (정액)")

    def test_negotiable_and_other_terms_get_their_own_rows_in_video_and_description(self):
        p = monthly_with_terms()
        rows = condition_rows(p.listing)
        assert ("가격 조정", "협의 가능") in rows
        assert ("다른 조건 1 · 전세", "보증금 4억 5,000만원") in rows
        assert ("다른 조건 2 · 월세", "보증금 1억원 / 월 차임 55만원\n2년 선납 가능") in rows
        assert ("다른 조건 3 · 연세", "연세 1,200만원") in rows
        shown = [r for s in build_storyboard(p, []).scenes if s.type == "conditions" for r in s.rows]
        assert all(r in shown for r in rows)
        description = generate_youtube_copy(p).description
        assert "협의 가능" in description and "보증금 4억 5,000만원" in description and "연세 1,200만원" in description

    def test_missing_other_term_amount_is_unavailable_not_zero(self):
        p = monthly_with_terms(otherTerms=[OtherTerm(kind="JEONSE")], priceNegotiable=None)
        assert ("다른 조건 · 전세", "보증금 확인 불가") in condition_rows(p.listing)

    def test_maintenance_items_and_included_note_are_both_shown(self):
        p = sample_project()
        fee = p.listing.maintenanceFee.model_copy(update={"includedItemsNote": "인터넷·TV 포함"})
        mt = maintenance_text(p.listing.model_copy(update={"maintenanceFee": fee}))
        assert mt.items and "일반관리비 60,000원" in mt.items and mt.items.endswith("포함 비목: 인터넷·TV 포함")

    def test_cards_split_by_height_and_every_card_fits_the_safe_area(self):
        p = monthly_with_terms()
        fee = p.listing.maintenanceFee.model_copy(update={"includedItemsNote": "인터넷·TV 포함"})
        p = p.model_copy(update={"listing": p.listing.model_copy(update={"maintenanceFee": fee})})
        scenes = [s for s in build_storyboard(p, []).scenes if s.type == "conditions"]
        assert len(scenes) >= 2
        assert [s.part for s in scenes] == list(range(1, len(scenes) + 1)) and all(s.parts == len(scenes) for s in scenes)
        painter = OverlayPainter(p, build_storyboard(p, []).scenes)
        for s in scenes:
            body_h, _ = painter._rows(s.rows, 99)
            title_h = painter._block("거래 조건", TextStyle(68, True), 900).height
            assert title_h + 44 + (body_h - 34) <= H - SAFE_TOP - BOTTOM_CARD + 40, (s.part, body_h)

    def test_existing_projects_keep_their_condition_cards(self):
        """새 줄이 없는 기존 매물(월세 + 관리비 비목)은 카드 수가 그대로다"""
        p = monthly_with_terms(priceNegotiable=None, otherTerms=None)
        scenes = [s for s in build_storyboard(p, []).scenes if s.type == "conditions"]
        assert len(scenes) == 1 and [k for k, _ in scenes[0].rows] == ["거래 형태", "보증금", "월 차임", "관리비", "입주가능일"]

    def test_unset_price_terms_do_not_change_approval_versions_but_set_ones_change_only_price(self):
        p = sample_project()
        v = compute_versions(p)
        d = p.listing.model_dump(mode="json")
        d.pop("priceNegotiable"), d.pop("otherTerms")
        assert v.listing == hash_of(d)
        assert v.price == hash_of(
            {"dealType": "SALE", "sale": p.listing.salePriceManwon, "jeonse": None, "monthlyDeposit": None, "monthlyRent": None}
        )
        approved = p.model_copy(update={"approval": create_approval(p, p.office.brokerName)})
        assert changed_versions(approved) == []
        nego = approved.model_copy(update={"listing": approved.listing.model_copy(update={"priceNegotiable": True})})
        assert changed_versions(nego) == ["listing", "price"]
        assert compute_versions(nego).terms == v.terms and compute_versions(nego).status == v.status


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
