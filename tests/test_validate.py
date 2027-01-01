from __future__ import annotations

from typing import Any

from realestate.lib.approval import create_approval
from realestate.lib.export_guard import WATERMARK_REVIEW, WATERMARK_TEST, plan_render
from realestate.lib.facts import detail_rows
from realestate.lib.property import move_in_missing
from realestate.lib.samples import asking_row, sample_project
from realestate.lib.schema import (
    BrokerageRequest,
    CardSelection,
    Direction,
    ExceptionRecord,
    Floor,
    MaintenanceFee,
    MaintenanceItem,
    MoveIn,
    OtherTerm,
    Parking,
    PhotoRights,
    Project,
    RowUsage,
)
from realestate.lib.validate import validate_listing_for_export


def codes(p: Project) -> list[str]:
    return [e.code for e in validate_listing_for_export(p).blockingErrors]


def reapprove(p: Project) -> Project:
    return p.model_copy(update={"approval": create_approval(p.model_copy(update={"approval": None}), p.office.brokerName)})


def edit(p: Project, **listing: Any) -> Project:
    return reapprove(p.model_copy(update={"listing": p.listing.model_copy(update=listing)}))


def no_exception() -> ExceptionRecord:
    return ExceptionRecord(applied=False, reason="")


def test_approved_sample_has_no_blocking_errors():
    assert validate_listing_for_export(sample_project()).blockingErrors == []


class TestRequiredItems:
    def test_monthly_rent_without_rent_is_blocked(self):
        p = edit(sample_project(), dealType="MONTHLY_RENT", salePriceManwon=None, monthlyDepositManwon=5000)
        assert "PRICE_MONTHLY_RENT" in codes(p)

    def test_monthly_rent_zero_is_blocked(self):
        p = edit(sample_project(), dealType="MONTHLY_RENT", salePriceManwon=None, monthlyDepositManwon=5000, monthlyRentManwon=0)
        assert "PRICE_MONTHLY_RENT" in codes(p)

    def test_unknown_maintenance_as_zero_is_blocked(self):
        p = edit(
            sample_project(),
            maintenanceFee=MaintenanceFee(
                status="UNKNOWN", monthlyKrw=0, isFixed=True, items=[], itemsUnverifiable=no_exception(), includedItemsNote=""
            ),
        )
        assert "MAINTENANCE_UNKNOWN_AS_ZERO" in codes(p)

    def test_unknown_maintenance_needs_reason_else_manual_review_warning(self):
        def unknown(itemsUnverifiable: ExceptionRecord) -> MaintenanceFee:
            return MaintenanceFee(status="UNKNOWN", isFixed=True, items=[], includedItemsNote="", itemsUnverifiable=itemsUnverifiable)

        blocked = edit(sample_project(), maintenanceFee=unknown(no_exception()))
        assert "MAINTENANCE_UNCONFIRMED" in codes(blocked)
        ok = edit(sample_project(), maintenanceFee=unknown(ExceptionRecord(applied=True, reason="의뢰인이 세부내역을 제시하지 않음")))
        r = validate_listing_for_export(ok)
        assert r.blockingErrors == []
        assert any(w.code == "MAINTENANCE_UNVERIFIABLE" and w.manualReview for w in r.warnings)

    def test_fixed_maintenance_of_100k_needs_items(self):
        base = sample_project().listing.maintenanceFee
        assert "MAINTENANCE_ITEMS_REQUIRED" in codes(edit(sample_project(), maintenanceFee=base.model_copy(update={"items": []})))
        one = [MaintenanceItem(name="일반관리비", amountKrw=1000)]
        assert "MAINTENANCE_ITEMS_SUM" in codes(edit(sample_project(), maintenanceFee=base.model_copy(update={"items": one})))

    def test_floor_required_and_floor_exception_needs_reason(self):
        no_floor = edit(sample_project(), floor=Floor(exception=no_exception()))
        assert {"FLOOR_TOTAL", "FLOOR_CURRENT"} <= set(codes(no_floor))
        ex_no_reason = edit(sample_project(), floor=Floor(totalFloors=25, band="고층", exception=ExceptionRecord(applied=True, reason="")))
        assert "FLOOR_EXCEPTION_REASON" in codes(ex_no_reason)
        ex_ok = edit(
            sample_project(),
            floor=Floor(totalFloors=25, band="고층", exception=ExceptionRecord(applied=True, reason="의뢰인이 해당 층 비공개 요청")),
        )
        assert codes(ex_ok) == []

    def test_location_exception_needs_reason(self):
        loc = sample_project().listing.location
        p = edit(
            sample_project(),
            location=loc.model_copy(update={"jibun": "", "buildingDong": "", "exception": ExceptionRecord(applied=True, reason="")}),
        )
        assert "LOCATION_EXCEPTION_REASON" in codes(p)

    def test_price_field_mismatch_is_blocked(self):
        assert "PRICE_FIELD_MISMATCH" in codes(edit(sample_project(), monthlyRentManwon=100))

    def test_direct_deal_is_unsupported(self):
        assert "UNSUPPORTED_DIRECT_DEAL" in codes(edit(sample_project(), engagement="DIRECT_DEAL"))

    def test_non_apartment_types_validated_with_manual_review_warning(self):
        for property_type in ["OFFICETEL", "VILLA", "COMMERCIAL", "LAND", "OTHER"]:
            r = validate_listing_for_export(edit(sample_project(), propertyType=property_type))
            assert "UNSUPPORTED_PROPERTY_TYPE" not in [e.code for e in r.blockingErrors], property_type
            warning = next(w for w in r.warnings if w.code == "PROPERTY_TYPE_MANUAL_REVIEW")
            assert warning.manualReview is True, property_type
        assert not any(w.code == "PROPERTY_TYPE_MANUAL_REVIEW" for w in validate_listing_for_export(sample_project()).warnings)

    def test_apartment_comparison_only(self):
        p = edit(sample_project(), propertyType="OFFICETEL")
        r = validate_listing_for_export(p)
        assert any(w.code == "COMPARISON_APARTMENT_ONLY" for w in r.warnings)
        assert r.blockingErrors == []

    def test_unverified_superiority_and_assistant_phrases_are_blocked(self):
        p = edit(sample_project(), highlights=["즉시입주 가능", "역 도보 3분", "주변 최저가 급매", "실장 직통 연락"])
        assert {"UNVERIFIED_CLAIM", "SUPERIORITY_CLAIM", "ASSISTANT_INFO"} <= set(codes(p))

    def test_brokerage_request_and_status_must_be_confirmed(self):
        p = edit(sample_project(), brokerageRequest=BrokerageRequest(confirmed=False, evidenceNote=""), status="UNKNOWN")
        assert {"NO_BROKERAGE_REQUEST", "STATUS_UNCONFIRMED"} <= set(codes(p))

    def test_move_in_is_required_and_its_issue_links_to_the_field(self):
        p = edit(sample_project(), moveIn=MoveIn(type="UNKNOWN"))
        issue = next(e for e in validate_listing_for_export(p).blockingErrors if e.code == "MOVE_IN_UNKNOWN")
        assert issue.field == "listing.moveIn"
        assert move_in_missing(p.listing) is True
        assert move_in_missing(edit(sample_project(), moveIn=MoveIn(type="DATE", date=None)).listing) is True
        assert move_in_missing(edit(sample_project(), moveIn=MoveIn(type="NEGOTIABLE_PERIOD", period="초순")).listing) is True
        assert move_in_missing(edit(sample_project(), moveIn=MoveIn(type="DATE", date="2027-03-01")).listing) is False
        assert move_in_missing(edit(sample_project(), moveIn=MoveIn(type="IMMEDIATE", immediateConfirmed=True)).listing) is False
        # 입주가능일을 요구하지 않는 유형(토지)은 필수가 아니다
        assert move_in_missing(edit(sample_project(), propertyType="LAND", moveIn=MoveIn(type="UNKNOWN")).listing) is False

    def test_other_price_terms_need_amounts_and_notes_are_scanned_for_forbidden_phrases(self):
        ok = edit(sample_project(), otherTerms=[OtherTerm(kind="JEONSE", depositManwon=45000)], priceNegotiable=True)
        assert "OTHER_TERM_INVALID" not in codes(ok)
        assert "PRICE_TERMS_REVIEW" in {w.code for w in validate_listing_for_export(ok).warnings}
        bad = edit(
            sample_project(),
            otherTerms=[
                OtherTerm(kind="MONTHLY_RENT", depositManwon=1000),
                OtherTerm(kind="SALE"),
                OtherTerm(kind="OTHER", note=" "),
                OtherTerm(kind="YEARLY_RENT", priceManwon=1200, note="주변 최저가"),
            ],
        )
        errors = validate_listing_for_export(bad).blockingErrors
        assert [e.code for e in errors].count("OTHER_TERM_INVALID") == 3
        assert any(e.code == "SUPERIORITY_CLAIM" and e.field == "listing.otherTerms.3.note" for e in errors)

    def test_empty_other_terms_and_false_negotiable_are_stored_as_unset(self):
        listing = sample_project().listing.model_copy(update={"otherTerms": [], "priceNegotiable": False})
        revalidated = type(listing).model_validate(listing.model_dump())
        assert revalidated.otherTerms is None and revalidated.priceNegotiable is None
        assert "otherTerms" not in sample_project().to_json_dict()["listing"]

    def test_office_required_fields(self):
        base = sample_project()
        office = base.office.model_copy(update={"phoneReported": False, "registrationNumber": "", "brokerName": ""})
        p = reapprove(base.model_copy(update={"office": office}))
        assert {"OFFICE_PHONE_UNREPORTED", "OFFICE_REG_NO", "BROKER_NAME"} <= set(codes(p))


class TestPropertyTypeRules:
    """매물 유형별 필수 항목 (고시 제2024-748호 제5·6조)"""

    @staticmethod
    def loc():
        return sample_project().listing.location

    @staticmethod
    def no_maintenance() -> MaintenanceFee:
        return MaintenanceFee(status="UNKNOWN", isFixed=True, items=[], itemsUnverifiable=no_exception(), includedItemsNote="")

    def test_housing_requires_jibun_and_building_dong(self):
        for property_type in ["APARTMENT", "OFFICETEL", "VILLA"]:
            c = codes(
                edit(sample_project(), propertyType=property_type, location=self.loc().model_copy(update={"buildingDong": "", "jibun": ""}))
            )
            assert {"LOCATION_DONG", "LOCATION_JIBUN"} <= set(c), property_type

    def test_building_without_dong_passes_with_exception_and_reason(self):
        def exception(reason: str) -> Project:
            loc = self.loc().model_copy(update={"buildingDong": "", "exception": ExceptionRecord(applied=True, reason=reason)})
            return edit(sample_project(), propertyType="VILLA", location=loc)

        assert "LOCATION_EXCEPTION_REASON" in codes(exception(""))
        ok = validate_listing_for_export(exception("단동 건물로 동 표기 없음"))
        assert ok.blockingErrors == []
        assert any(w.code == "LOCATION_EXCEPTION" and w.manualReview for w in ok.warnings)

    def test_commercial_relaxed_and_strict_items(self):
        base: dict[str, Any] = {
            "propertyType": "COMMERCIAL",
            "buildingUse": "제1종 근린생활시설",
            "direction": Direction(value="남", basis="주된 출입구"),
        }
        relaxed = edit(
            sample_project(),
            **base,
            location=self.loc().model_copy(update={"jibun": "", "buildingDong": ""}),
            rooms=None,
            maintenanceFee=self.no_maintenance(),
        )
        assert codes(relaxed) == []
        strict = edit(
            sample_project(),
            **{**base, "buildingUse": "", "direction": Direction(basis="")},
            bathrooms=None,
            parking=Parking(status="UNKNOWN", note=""),
            useApprovalDate=None,
            floor=Floor(exception=no_exception()),
        )
        c = codes(strict)
        assert {"BUILDING_USE", "BATHROOMS", "DIRECTION", "PARKING_UNKNOWN", "USE_APPROVAL_DATE", "FLOOR_TOTAL", "FLOOR_CURRENT"} <= set(c)
        assert "ROOMS" not in c

    def test_direction_basis_is_automatic_per_type(self):
        shop = edit(sample_project(), propertyType="COMMERCIAL", buildingUse="판매시설", direction=Direction(value="남", basis=""))
        assert codes(shop) == []
        assert next(v for k, v in detail_rows(shop.listing) if k == "방향") == "남향 (주된 출입구 기준)"
        assert next(v for k, v in detail_rows(sample_project().listing) if k == "방향") == "남향 (거실·안방 등 주실 기준)"

    def test_commercial_maintenance_unknown_as_zero_is_still_blocked(self):
        maintenance = self.no_maintenance().model_copy(update={"monthlyKrw": 0})
        p = edit(sample_project(), propertyType="COMMERCIAL", buildingUse="판매시설", maintenanceFee=maintenance)
        assert "MAINTENANCE_UNKNOWN_AS_ZERO" in codes(p)

    def test_land_requires_category_only(self):
        land: dict[str, Any] = {
            "propertyType": "LAND",
            "landCategory": "대",
            "location": self.loc().model_copy(update={"buildingDong": "", "complexName": "", "jibun": ""}),
            "floor": Floor(exception=no_exception()),
            "rooms": None,
            "bathrooms": None,
            "useApprovalDate": None,
            "parking": Parking(status="UNKNOWN", note=""),
            "direction": Direction(basis=""),
            "moveIn": MoveIn(type="UNKNOWN", immediateConfirmed=False),
            "maintenanceFee": self.no_maintenance(),
        }
        assert codes(edit(sample_project(), **land)) == []
        assert codes(edit(sample_project(), **{**land, "landCategory": ""})) == ["LAND_CATEGORY"]

    def test_other_requires_location_area_price_deal_only(self):
        other = edit(
            sample_project(),
            propertyType="OTHER",
            location=self.loc().model_copy(update={"buildingDong": "", "complexName": "", "jibun": ""}),
            floor=Floor(exception=no_exception()),
            rooms=None,
            bathrooms=None,
            useApprovalDate=None,
            parking=Parking(status="UNKNOWN", note=""),
            direction=Direction(basis=""),
            moveIn=MoveIn(type="UNKNOWN", immediateConfirmed=False),
            maintenanceFee=self.no_maintenance(),
        )
        assert codes(other) == []

    def test_officetel_and_villa_require_rooms_baths_floor_direction_move_in(self):
        for property_type in ["OFFICETEL", "VILLA"]:
            c = codes(
                edit(
                    sample_project(),
                    propertyType=property_type,
                    rooms=None,
                    bathrooms=None,
                    direction=Direction(basis=""),
                    moveIn=MoveIn(type="UNKNOWN", immediateConfirmed=False),
                    floor=Floor(exception=no_exception()),
                )
            )
            assert {"ROOMS", "BATHROOMS", "DIRECTION", "MOVE_IN_UNKNOWN", "FLOOR_TOTAL"} <= set(c), property_type


class TestPhotoAndComparisonRights:
    def test_photo_checks_block(self):
        p = sample_project()
        photos = []
        for i, x in enumerate(p.photos):
            if i == 0:
                x = x.model_copy(update={"isActualPhotoOfListing": False})
            elif i == 1:
                x = x.model_copy(update={"rights": PhotoRights(status="UNCONFIRMED", basis="")})
            elif i == 2:
                x = x.model_copy(update={"privacy": x.privacy.model_copy(update={"status": "PENDING"})})
            elif i == 3:
                x = x.model_copy(update={"generativeEdited": True})
            photos.append(x)
        assert {"PHOTO_NOT_ACTUAL", "PHOTO_RIGHTS", "PHOTO_PRIVACY_PENDING", "PHOTO_GENERATIVE_EDIT"} <= set(
            codes(reapprove(p.model_copy(update={"photos": photos})))
        )

    def test_partial_privacy_checklist_blocks(self):
        p = sample_project()
        photos = list(p.photos)
        photos[0] = photos[0].model_copy(
            update={
                "privacy": photos[0].privacy.model_copy(
                    update={"checked": photos[0].privacy.checked.model_copy(update={"doorLock": False})}
                )
            }
        )
        assert "PHOTO_PRIVACY_INCOMPLETE" in codes(reapprove(p.model_copy(update={"photos": photos})))

    def test_photo_count_and_format(self):
        assert "PHOTO_COUNT" in codes(reapprove(sample_project(photos=11)))
        p = sample_project()
        photos = list(p.photos)
        photos[0] = photos[0].model_copy(update={"src": "local-media/a.gif"})
        assert "PHOTO_FORMAT" in codes(reapprove(p.model_copy(update={"photos": photos})))

    def test_asking_without_video_reuse_right_blocks(self):
        p = sample_project()
        asking = [
            asking_row(1),
            asking_row(2),
            asking_row(3, usage=RowUsage(appViewAllowed=True, videoReuseAllowed=False, basis="").model_dump()),
        ]
        comparison = p.comparison.model_copy(
            update={"askingRows": asking, "cardSelection": CardSelection(reported=True, asking=True, nearby=False)}
        )
        assert "COMPARISON_NO_VIDEO_RIGHT" in codes(reapprove(p.model_copy(update={"comparison": comparison})))

    def test_three_asking_rows_with_rights_pass(self):
        p = sample_project()
        comparison = p.comparison.model_copy(
            update={
                "askingRows": [asking_row(1), asking_row(2), asking_row(3)],
                "cardSelection": CardSelection(reported=True, asking=True, nearby=False),
            }
        )
        assert codes(reapprove(p.model_copy(update={"comparison": comparison}))) == []

    def test_reported_row_without_verified_date_blocks(self):
        p = sample_project()
        rows = list(p.comparison.reportedRows)
        rows[0] = rows[0].model_copy(update={"verifiedAt": None})
        comparison = p.comparison.model_copy(update={"reportedRows": rows})
        assert "COMPARISON_NO_SOURCE" in codes(reapprove(p.model_copy(update={"comparison": comparison})))

    def test_reported_row_in_asking_list_blocks(self):
        p = sample_project()
        comparison = p.comparison.model_copy(update={"askingRows": [p.comparison.reportedRows[0]]})
        assert "MIXED_KIND" in codes(reapprove(p.model_copy(update={"comparison": comparison})))


class TestApprovalAndExport:
    def test_unapproved_is_review_only(self):
        p = sample_project(approved=False)
        assert "NOT_APPROVED" in codes(p)
        assert plan_render(p, "review").watermark == WATERMARK_REVIEW
        pub = plan_render(p, "publish")
        assert pub.allowed is False
        assert pub.watermark == WATERMARK_REVIEW

    def test_price_change_invalidates_approval(self):
        p = sample_project()
        assert plan_render(p, "publish").allowed is True
        changed = p.model_copy(update={"listing": p.listing.model_copy(update={"salePriceManwon": 124000})})
        r = validate_listing_for_export(changed)
        assert "APPROVAL_INVALIDATED" in [e.code for e in r.blockingErrors]
        assert "가격" in next(e for e in r.blockingErrors if e.code == "APPROVAL_INVALIDATED").message
        assert plan_render(changed, "publish").allowed is False

    def test_comparison_photo_status_changes_invalidate_approval(self):
        p = sample_project()
        cond = p.model_copy(
            update={
                "comparison": p.comparison.model_copy(update={"options": p.comparison.options.model_copy(update={"areaToleranceM2": 3})})
            }
        )
        assert "APPROVAL_INVALIDATED" in codes(cond)
        rows = p.model_copy(update={"comparison": p.comparison.model_copy(update={"reportedRows": p.comparison.reportedRows[1:]})})
        assert "APPROVAL_INVALIDATED" in codes(rows)
        photos = [x.model_copy(update={"order": i + 1}) for i, x in enumerate(reversed(p.photos))]
        assert "APPROVAL_INVALIDATED" in codes(p.model_copy(update={"photos": photos}))
        status = p.model_copy(update={"listing": p.listing.model_copy(update={"statusCheckedAt": "2026-12-30"})})
        assert "APPROVAL_INVALIDATED" in codes(status)

    def test_approver_must_match_broker(self):
        p = sample_project()
        assert p.approval is not None
        other = p.model_copy(update={"approval": p.approval.model_copy(update={"approvedBy": "다른사람"})})
        assert "APPROVER_MISMATCH" in codes(other)

    def test_contract_completed_and_withdrawn_block_publish(self):
        for status in ["CONTRACT_COMPLETED", "REQUEST_WITHDRAWN"]:
            p = edit(sample_project(), status=status)
            r = validate_listing_for_export(p)
            e = next(x for x in r.blockingErrors if x.code == status)
            assert "수정 또는 삭제" in e.message
            assert plan_render(p, "publish").allowed is False

    def test_test_data_keeps_test_watermark(self):
        p = sample_project(is_test_data=True)
        assert p.approval is not None
        pub = plan_render(p, "publish")
        assert pub.allowed is False
        assert pub.watermark == WATERMARK_TEST
        assert plan_render(p, "review").watermark == WATERMARK_TEST

    def test_only_approved_clean_data_publishes_without_watermark(self):
        plan = plan_render(sample_project(), "publish")
        assert plan.allowed is True
        assert plan.watermark is None
        assert plan.effectiveMode == "publish"
