import re
from datetime import UTC, datetime
from typing import Any, ClassVar

import pytest
from pydantic import ValidationError

from realestate.lib.ai.guard import (
    apply_all_drafts,
    apply_draft_label,
    image_version_of,
    make_draft,
    select_batch_targets,
)
from realestate.lib.ai.intake import (
    IntakeApplyInput,
    IntakePreview,
    IntakeResult,
    apply_intake_to_project,
    build_intake_preview,
    extract_amounts_manwon,
    parse_korean_money_manwon,
    pyeong_to_m2,
    redact_for_ai,
)
from realestate.lib.ai.types import PhotoCaptionResult
from realestate.lib.samples import sample_project
from realestate.lib.schema import Photo, Project

NOTE = """엠베시애비뉴빌 동빙고동1-70 302호
전용 68평
방4화3
주차2대
( 렌트가능)3천3백/1200년 2년선납
(월세: 보증금2억/1200)/즉시입주
관리비 50만원"""


def raw(**over: Any) -> IntakeResult:
    """모델이 낼 법한 응답 (모의)"""
    base: dict[str, Any] = {
        "propertyType": "UNKNOWN",
        "sido": "서울특별시",
        "sigungu": "용산구",
        "legalDong": "동빙고동",
        "jibun": "1-70",
        "complexName": "엠베시애비뉴빌",
        "buildingDong": None,
        "addressInferred": True,
        "area": {"text": "전용 68평", "value": 68, "unit": "평", "isExclusive": True},
        "rooms": 4,
        "bathrooms": 3,
        "parkingSpaces": 2,
        "offers": [
            {
                "kind": "OTHER",
                "text": "( 렌트가능)3천3백/1200년 2년선납",
                "priceManwon": None,
                "depositManwon": 3300,
                "monthlyRentManwon": 1200,
            },
            {
                "kind": "MONTHLY_RENT",
                "text": "(월세: 보증금2억/1200)",
                "priceManwon": None,
                "depositManwon": 20000,
                "monthlyRentManwon": 1200,
            },
        ],
        "maintenanceFee": {"text": "관리비 50만원", "monthlyKrw": 500000},
        "moveIn": {"text": "즉시입주", "kind": "IMMEDIATE", "date": None},
        "photoFacts": [],
        "notes": [],
    }
    return IntakeResult.model_validate({**base, **over})


def field(p: IntakePreview, path: str):
    return next((f for f in p.fields if f.path == path), None)


class TestKoreanMoneyParser:
    def test_converts_eok_cheon_baek_man_to_manwon(self) -> None:
        assert parse_korean_money_manwon("3천3백") == 3300
        assert parse_korean_money_manwon("2억") == 20000
        assert parse_korean_money_manwon("1억2천") == 12000
        assert parse_korean_money_manwon("12억5천만원") == 125000
        assert parse_korean_money_manwon("1,200만원") == 1200
        assert parse_korean_money_manwon("50만원") == 50
        assert parse_korean_money_manwon("1.5억") == 15000
        assert parse_korean_money_manwon("금액미정") is None

    def test_extracts_all_amount_candidates_from_sentence(self) -> None:
        assert {20000, 1200} <= set(extract_amounts_manwon("(월세: 보증금2억/1200)"))
        assert {3300, 1200} <= set(extract_amounts_manwon("3천3백/1200년 2년선납"))

    def test_pyeong_to_m2_uses_400_over_121(self) -> None:
        assert pyeong_to_m2(68) == 224.79
        assert pyeong_to_m2(25) == 82.64


class TestRedaction:
    def test_removes_phone_and_email_keeps_address_and_amount(self) -> None:
        r = redact_for_ai("동빙고동1-70 302호 월세 1200 문의 010-1234-5678 / 02.123.4567 / a.b@c.com")
        assert r.redacted is True
        assert "동빙고동1-70" in r.text
        assert not re.search(r"010-1234|02\.123|a\.b@c", r.text)
        assert redact_for_ai("전용 68평").redacted is False


class TestPreview:
    def test_example_note_pairs_monthly_converts_pyeong_and_unchecks_inferred(self) -> None:
        p = build_intake_preview(raw(), NOTE)
        f = field(p, "listing.dealType")
        assert (f.value, f.defaultChecked) == ("MONTHLY_RENT", True)
        f = field(p, "listing.monthlyDepositManwon")
        assert (f.value, f.defaultChecked, f.review) == (20000, True, None)
        f = field(p, "listing.monthlyRentManwon")
        assert (f.value, f.defaultChecked) == (1200, True)
        assert field(p, "listing.salePriceManwon") is None
        assert field(p, "listing.jeonseDepositManwon") is None

        area = field(p, "listing.exclusiveAreaM2")
        assert (area.value, area.basis, area.defaultChecked) == (224.79, "converted", True)
        assert "공급면적" in area.review

        f = field(p, "listing.location.legalDong")
        assert (f.basis, f.defaultChecked) == ("explicit", True)
        assert field(p, "listing.location.jibun").value == "1-70"
        # 메모에 없는 시·도/시·군·구는 AI 추정이라 기본 해제
        f = field(p, "listing.location.sido")
        assert (f.basis, f.defaultChecked) == ("inferred", False)
        f = field(p, "listing.location.sigungu")
        assert (f.basis, f.defaultChecked) == ("inferred", False)

        assert field(p, "listing.rooms").value == 4
        assert field(p, "listing.bathrooms").value == 3
        assert field(p, "listing.parking").value == {"status": "AVAILABLE", "spaces": 2, "note": ""}
        f = field(p, "listing.maintenanceFee")
        assert f.value["monthlyKrw"] == 500000
        assert f.defaultChecked is True
        assert "비목별" in f.review
        # 즉시입주는 미확인이므로 기본 해제, 층·호수는 제안하지 않는다
        assert field(p, "listing.moveIn").defaultChecked is False
        assert not any(re.search(r"floor|호", f.path) for f in p.fields)
        # 연세·렌트 조건은 항목에 넣지 않고 메모로 남긴다
        assert "렌트가능" in "\n".join(p.notes)
        texts = [f.text for f in p.photoFacts]
        assert "욕실 3개" in texts and "방 4개" in texts

    def test_condition_already_in_notes_is_not_duplicated(self) -> None:
        p = build_intake_preview(raw(notes=["( 렌트가능)3천3백/1200년 2년선납"]), NOTE)
        assert len([n for n in p.notes if "렌트가능" in n]) == 1
        assert len([n for n in build_intake_preview(raw(), NOTE).notes if "렌트가능" in n]) == 1

    def test_amount_differing_from_source_is_flagged_and_unchecked(self) -> None:
        wrong = raw(
            offers=[
                {
                    "kind": "MONTHLY_RENT",
                    "text": "(월세: 보증금2억/1200)",
                    "priceManwon": None,
                    "depositManwon": 2000,
                    "monthlyRentManwon": 1200,
                }
            ]
        )
        f = field(build_intake_preview(wrong, NOTE), "listing.monthlyDepositManwon")
        assert f.defaultChecked is False
        assert "일치하지 않습니다" in f.review

    def test_pyeong_not_marked_exclusive_is_not_auto_selected(self) -> None:
        a = raw(area={"text": "68평", "value": 68, "unit": "평", "isExclusive": None})
        assert field(build_intake_preview(a, "68평 방4"), "listing.exclusiveAreaM2").defaultChecked is False

    def test_photo_fact_with_evidence_not_in_source_is_unchecked(self) -> None:
        p = build_intake_preview(raw(photoFacts=[{"space": "주방", "text": "올화이트 주방", "evidence": "올화이트 주방"}]), NOTE)
        f = next(f for f in p.photoFacts if f.text == "올화이트 주방")
        assert (f.source, f.defaultChecked) == ("note", False)

    def test_no_offer_warns_and_non_apartment_type_suggested(self) -> None:
        p = build_intake_preview(raw(propertyType="VILLA", offers=[]), NOTE)
        assert re.search("조건을 찾지 못했습니다", "\n".join(p.warnings))
        f = field(p, "listing.propertyType")
        assert (f.value, f.display, f.basis, f.defaultChecked) == ("VILLA", "빌라·다세대", "inferred", False)
        explicit = field(build_intake_preview(raw(propertyType="VILLA"), f"{NOTE}\n신축 빌라"), "listing.propertyType")
        assert (explicit.value, explicit.basis, explicit.defaultChecked, explicit.evidence) == ("VILLA", "explicit", True, "빌라")
        assert field(build_intake_preview(raw(propertyType="APARTMENT"), NOTE), "listing.propertyType") is None

    def test_model_response_is_read_leniently(self) -> None:
        assert IntakeResult.model_validate(raw().model_dump())
        messy = IntakeResult.model_validate(
            {
                **raw().model_dump(),
                "extra": 1,
                "propertyType": "빌라",
                "rooms": "4",
                "bathrooms": "many",
                "area": {"text": "전용 68평", "value": "68", "unit": "평형", "isExclusive": "true"},
                "offers": [
                    {"kind": "LEASE", "text": "(월세: 보증금2억/1200)", "depositManwon": "20,000", "monthlyRentManwon": 1200},
                    "garbage",
                ],
                "photoFacts": [
                    {"space": "주차장", "text": "x", "evidence": "x"},
                    {"space": "욕실", "text": "욕실 3개", "evidence": "방4화3"},
                ],
                "notes": None,
            }
        )
        assert messy.propertyType == "UNKNOWN"
        assert messy.rooms == 4
        assert messy.bathrooms is None
        assert messy.area is not None and (messy.area.value, messy.area.unit, messy.area.isExclusive) == (68, "평", True)
        assert messy.notes == []
        assert [o.model_dump() for o in messy.offers] == [
            {"kind": "OTHER", "text": "(월세: 보증금2억/1200)", "priceManwon": None, "depositManwon": 20000, "monthlyRentManwon": 1200}
        ]
        assert [f.space for f in messy.photoFacts] == ["욕실"]
        with pytest.raises(ValidationError):
            IntakeResult.model_validate([])
        with pytest.raises(ValidationError):
            IntakeResult.model_validate("text")


class TestApplyToProject:
    meta: ClassVar[dict[str, str]] = {"provider": "openai", "model": "m", "analyzedAt": "2026-12-30T00:00:00.000Z"}

    @staticmethod
    def blank() -> Project:
        return sample_project(approved=False).model_copy(update={"approval": None})

    def test_applies_only_selected_fields_and_leaves_request_status_office_approval(self) -> None:
        base = self.blank()
        p = build_intake_preview(raw(), NOTE)
        picked = [{"path": f.path, "value": f.value} for f in p.fields if f.defaultChecked]
        r = apply_intake_to_project(
            base,
            IntakeApplyInput(
                fields=picked,
                photoFacts=[{"space": f.space, "text": f.text} for f in p.photoFacts],
                notes=["( 렌트가능)3천3백/1200년 2년선납", "  "],
                meta=self.meta,
            ),
        )
        assert r.error is None
        assert r.project is not None
        assert r.project.intake is not None
        # 항목에 못 넣은 메모는 내부 메모로 보관 (listing·영상에는 들어가지 않음)
        assert r.project.intake.notes == ["( 렌트가능)3천3백/1200년 2년선납"]
        assert "렌트가능" not in r.project.listing.model_dump_json()
        l = r.project.listing
        assert [l.dealType, l.monthlyDepositManwon, l.monthlyRentManwon, l.rooms, l.bathrooms, l.exclusiveAreaM2] == [
            "MONTHLY_RENT",
            20000,
            1200,
            4,
            3,
            224.79,
        ]
        assert l.parking.status == "AVAILABLE" and l.parking.spaces == 2
        assert l.maintenanceFee.status == "CONFIRMED" and l.maintenanceFee.monthlyKrw == 500000
        assert l.location.sido == base.listing.location.sido  # 해제된 추정값은 적용되지 않음
        assert l.brokerageRequest == base.listing.brokerageRequest
        assert l.status == base.listing.status
        assert r.project.office == base.office
        assert r.project.approval is None
        assert "욕실 3개" in [f.text for f in r.project.intake.photoFacts]

    def test_rejects_disallowed_path_or_invalid_value(self) -> None:
        def apply(fields: list[dict[str, Any]]) -> str | None:
            return apply_intake_to_project(self.blank(), IntakeApplyInput(fields=fields, photoFacts=[], meta=self.meta)).error

        assert "적용할 수 없는" in (apply([{"path": "listing.status", "value": "AVAILABLE"}]) or "")
        assert apply([{"path": "listing.brokerageRequest", "value": {"confirmed": True}}])
        assert "값이 올바르지 않습니다" in (apply([{"path": "listing.rooms", "value": "many"}]) or "")

    def test_other_offers_become_other_price_terms_that_apply_to_the_listing(self) -> None:
        """월세 대표 조건 외의 전세 조건은 메모에만 남지 않고 ‘다른 금액 조건’으로 제안·적용된다 (금액이 원문과 맞을 때만 기본 체크)"""
        jeonse = {"kind": "JEONSE", "text": "전세 4억5천", "priceManwon": None, "depositManwon": 45000, "monthlyRentManwon": None}
        monthly = {"kind": "MONTHLY_RENT", "text": "(월세: 보증금2억/1200)", "priceManwon": None, "depositManwon": 20000, "monthlyRentManwon": 1200}
        p = build_intake_preview(raw(offers=[monthly, jeonse]), NOTE)
        f = field(p, "listing.otherTerms")
        assert (f.defaultChecked, f.review) == (True, None)
        assert f.value == [{"kind": "JEONSE", "depositManwon": 45000, "note": ""}]
        assert "전세 보증금 4억 5,000만원" in f.display
        assert field(p, "listing.monthlyDepositManwon").value == 20000  # 대표 조건은 그대로
        r = apply_intake_to_project(self.blank(), IntakeApplyInput(fields=[{"path": f.path, "value": f.value}], photoFacts=[], meta=self.meta))
        assert r.project is not None and r.project.listing.otherTerms is not None
        assert [(t.kind, t.depositManwon) for t in r.project.listing.otherTerms] == [("JEONSE", 45000)]

    def test_unverifiable_other_offer_is_copied_as_text_and_unchecked(self) -> None:
        f = field(build_intake_preview(raw(), NOTE), "listing.otherTerms")  # 기본 응답의 ‘렌트가능’ 조건(OTHER)
        assert f.defaultChecked is False and "원문" in (f.review or "")
        assert f.value == [{"kind": "OTHER", "note": "( 렌트가능)3천3백/1200년 2년선납"}]
        wrong = {"kind": "JEONSE", "text": "전세 4억5천", "priceManwon": None, "depositManwon": 4500, "monthlyRentManwon": None}
        f2 = field(build_intake_preview(raw(offers=[raw().offers[1].model_dump(), wrong]), NOTE), "listing.otherTerms")
        assert f2.defaultChecked is False and f2.value[0]["kind"] == "OTHER"


def _sendable(p: Photo) -> Photo:
    return p.model_copy(
        update={
            "sha256": f"h-{p.photoId}",
            "spaceLabel": "기타 실내",
            "caption": "",
            "description": "",
            "ai": p.ai.model_copy(update={"sendAllowed": True}),
        }
    )


def _base() -> Project:
    p = sample_project(approved=False)
    photos = []
    for i, x in enumerate(p.photos[:3]):
        s = _sendable(x)
        checked = s.privacy.checked.model_copy(update={"faces": True, "mail": True, "vehiclePlate": True, "doorLock": True})
        photos.append(s.model_copy(update={"order": i, "privacy": s.privacy.model_copy(update={"status": "CLEARED", "checked": checked})}))
    return p.model_copy(update={"photos": photos})


def _draft_of(p: Project, i: int, allowed_facts: list[str] | None = None, **over: Any):
    fields: dict[str, Any] = {
        "caption": "욕실 세면대와 거울",
        "description": "욕실에 세면대가 있습니다.",
        "needsReview": False,
        "reviewReason": None,
        "spaceLabel": "욕실",
        "noteFactsUsed": [],
        **over,
    }
    return make_draft(
        PhotoCaptionResult.model_validate(fields),
        provider="openai",
        model="m",
        image_version=image_version_of(p.photos[i]),
        now=datetime(2026, 12, 30, tzinfo=UTC),
        allowed_facts=allowed_facts or [],
    )


def _with_drafts(p: Project, drafts: list[Any]) -> Project:
    return p.model_copy(
        update={
            "photos": [
                x.model_copy(update={"ai": x.ai.model_copy(update={"draft": drafts[i]})}) if drafts[i] else x
                for i, x in enumerate(p.photos)
            ]
        }
    )


class TestPhotoLabelsAndNoteFacts:
    def test_batch_targets_include_unlabeled_photos_even_with_caption(self) -> None:
        p = _base()
        photos = [
            p.photos[0].model_copy(update={"caption": "직접 쓴 자막", "spaceLabel": "거실"}),  # 제외
            p.photos[1].model_copy(update={"caption": "자막만 있음"}),  # 라벨 미정 → 포함
            p.photos[2],  # 아무것도 없음 → 포함
        ]
        assert select_batch_targets(photos).ids == [photos[1].photoId, photos[2].photoId]

    def test_ai_label_does_not_overwrite_user_label_and_is_not_applied_automatically(self) -> None:
        b = _base()
        p = _with_drafts(b, [_draft_of(b, 0), None, None])
        assert p.photos[0].spaceLabel == "기타 실내"  # 초안만으로는 그대로
        assert apply_draft_label(p, p.photos[0].photoId).project.photos[0].spaceLabel == "욕실"
        manual = p.model_copy(
            update={"photos": [x.model_copy(update={"spaceLabel": "거실"}) if i == 0 else x for i, x in enumerate(p.photos)]}
        )
        assert apply_draft_label(manual, manual.photos[0].photoId).error == "EXISTING_LABEL"
        assert apply_draft_label(manual, manual.photos[0].photoId, overwrite_existing=True).project.photos[0].spaceLabel == "욕실"

    def test_bulk_apply_fills_labels_and_captions_but_keeps_manual_and_needs_review(self) -> None:
        b = _base()
        p0 = _with_drafts(
            b.model_copy(
                update={"photos": [x.model_copy(update={"caption": "직접 쓴 자막"}) if i == 1 else x for i, x in enumerate(b.photos)]}
            ),
            [
                _draft_of(b, 0),  # 적용
                _draft_of(b, 1, caption="AI 자막입니다", spaceLabel="침실"),  # 라벨만 (자막은 직접 쓴 것 보존)
                _draft_of(b, 2, needsReview=True, reviewReason="불확실", spaceLabel="주방"),  # 라벨만, 자막 보류
            ],
        )
        project, summary = apply_all_drafts(p0)
        assert [x.spaceLabel for x in project.photos] == ["욕실", "침실", "주방"]
        assert [x.caption for x in project.photos] == ["욕실 세면대와 거울", "직접 쓴 자막", ""]
        assert (summary.labels, summary.captions, summary.needsReview, summary.existing) == (3, 1, 1, 1)

    def test_needs_review_draft_included_only_when_explicitly_requested(self) -> None:
        b = _base()
        p0 = _with_drafts(b, [None, None, _draft_of(b, 2, needsReview=True, reviewReason="불확실", spaceLabel="주방")])
        assert apply_all_drafts(p0).project.photos[2].caption == ""
        forced = apply_all_drafts(p0, include_needs_review=True)
        assert (forced.project.photos[2].caption, forced.project.photos[2].spaceLabel) == ("욕실 세면대와 거울", "주방")
        assert (forced.summary.captions, forced.summary.needsReview) == (1, 0)

    def test_memo_facts_force_review_and_unlisted_sentences_are_dropped(self) -> None:
        b = _base()
        d = _draft_of(b, 0, ["욕실 3개", "방 4개"], noteFactsUsed=["욕실 3개", "모델이 지어낸 문장"])
        assert d.noteFactsUsed == ["욕실 3개"]
        assert d.needsReview is True
        assert d.reviewReason and "메모" in d.reviewReason
        assert _draft_of(b, 0, ["욕실 3개"], noteFactsUsed=[]).needsReview is False
