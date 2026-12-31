from realestate.lib.compare.cards import build_comparison_cards
from realestate.lib.compare.engine import CompareResult, SubjectRank, compare_rows, rank_subject_among_asking
from realestate.lib.samples import SAMPLE_QUERY_DATE, asking_row, reported_row, sample_project
from realestate.lib.schema import CardSelection, CompareOptions, ComparisonRow, Listing

subject = sample_project().listing
options = CompareOptions()


def reported(rows: list[ComparisonRow], opts: CompareOptions = options, s: Listing = subject) -> CompareResult:
    return compare_rows("REPORTED_TRANSACTION", s, rows, SAMPLE_QUERY_DATE, opts)


def asking(rows: list[ComparisonRow], opts: CompareOptions = options, s: Listing = subject) -> CompareResult:
    return compare_rows("ASKING", s, rows, SAMPLE_QUERY_DATE, opts)


def reasons(r: CompareResult) -> dict[str, str]:
    return {e.row.rowId: e.reason for e in r.excluded}


class TestMixingBlocked:
    def test_asking_rows_and_other_deal_types_excluded_from_reported(self) -> None:
        r = reported([reported_row(0), asking_row(1), reported_row(2, dealType="JEONSE", priceManwon=None, depositManwon=60000)])
        got = reasons(r)
        assert got["ask-1"] == "KIND_MISMATCH"
        assert got["rt-2"] == "DEAL_TYPE_MISMATCH"
        assert [x.rowId for x in r.same.included] == ["rt-0"]

    def test_reported_rows_excluded_from_asking(self) -> None:
        r = asking([asking_row(1), reported_row(0)])
        assert reasons(r)["rt-0"] == "KIND_MISMATCH"

    def test_asking_and_reported_computed_separately(self) -> None:
        p = sample_project()
        q = p.model_copy(
            update={
                "comparison": p.comparison.model_copy(
                    update={
                        "askingRows": [asking_row(1), asking_row(2), asking_row(3)],
                        "cardSelection": CardSelection(reported=True, asking=True, nearby=False),
                    }
                )
            }
        )
        cards, _ = build_comparison_cards(q)
        assert [c.id for c in cards] == ["REPORTED", "ASKING"]
        assert cards[0].title != cards[1].title
        assert cards[0].groups[0].countText == "유효 5건"
        assert cards[1].groups[0].countText == "유효 3건"

    def test_rank_computed_only_within_asking_sample(self) -> None:
        a = asking([asking_row(1), asking_row(2), asking_row(3)])
        assert rank_subject_among_asking(subject, a) == SubjectRank(1, 4)
        assert rank_subject_among_asking(subject, reported([reported_row(0), reported_row(1), reported_row(2)])) is None


class TestDuplicatesCancelledAndSamples:
    def test_cancelled_and_confirmed_duplicates_excluded(self) -> None:
        r = reported(
            [
                reported_row(0),
                reported_row(1, cancelled="YES"),
                reported_row(2),
                reported_row(2),  # 같은 행 ID 재입력
                reported_row(
                    3,
                    rowId="rt-reimport",
                    rawHash="raw0",
                    importBatchId="other-batch",
                    contractDate="2026-11-05",
                    floor=5,
                    priceManwon=118000,
                ),
            ]
        )
        got = reasons(r)
        assert got["rt-1"] == "CANCELLED"
        assert got["rt-reimport"] == "CONFIRMED_DUPLICATE"
        assert len([e for e in r.excluded if e.reason == "CONFIRMED_DUPLICATE"]) == 2
        assert [x.rowId for x in r.same.included] == ["rt-0", "rt-2"]

    def test_ambiguous_duplicates_go_to_review(self) -> None:
        a = reported_row(0)
        r = reported(
            [a, a.model_copy(update={"rowId": "rt-0b", "rawHash": "different"}), reported_row(1), reported_row(2), reported_row(3)]
        )
        assert [(x.row.rowId, x.reason) for x in r.review] == [("rt-0", "POSSIBLE_DUPLICATE"), ("rt-0b", "POSSIBLE_DUPLICATE")]
        assert len(r.same.included) == 3

    def test_same_name_different_location_is_different_complex(self) -> None:
        r = reported(
            [
                reported_row(
                    0, complex={"name": "가상한빛아파트", "sido": "서울특별시", "sigungu": "마포구", "legalDong": "성산동", "jibun": "55-1"}
                )
            ]
        )
        assert reasons(r)["rt-0"] == "DIFFERENT_COMPLEX"

    def test_same_name_without_location_goes_to_review(self) -> None:
        r = reported([reported_row(0, complex={"name": "가상한빛아파트", "sido": "", "sigungu": "", "legalDong": "", "jibun": ""})])
        assert r.review[0].reason == "COMPLEX_MATCH_UNCERTAIN"
        assert len(r.same.included) == 0

    def test_similar_names_go_to_review(self) -> None:
        r = reported(
            [
                reported_row(
                    0,
                    complex={
                        "name": "가상한빛아파트 1단지",
                        "sido": "서울특별시",
                        "sigungu": "마포구",
                        "legalDong": "상암동",
                        "jibun": "123-4",
                    },
                )
            ]
        )
        assert r.review[0].reason == "COMPLEX_MATCH_UNCERTAIN"

    def test_period_future_and_area_boundaries(self) -> None:
        r = reported(
            [
                reported_row(0, contractDate="2026-09-30"),  # 90일 정확히 → 포함
                reported_row(1, contractDate="2026-09-29"),  # 91일 → 제외
                reported_row(2, contractDate="2027-01-02"),
                reported_row(3, exclusiveAreaM2=89.97),  # +5.00 → 포함
                reported_row(4, exclusiveAreaM2=90.0),  # +5.03 → 제외
            ]
        )
        assert sorted(x.rowId for x in r.same.included) == ["rt-0", "rt-3"]
        got = reasons(r)
        assert got["rt-1"] == "OUT_OF_PERIOD"
        assert got["rt-2"] == "FUTURE_DATE"
        assert got["rt-4"] == "AREA_OUT_OF_RANGE"

    def test_missing_values_not_replaced_by_zero(self) -> None:
        r = reported([reported_row(0, priceManwon=None), reported_row(1, exclusiveAreaM2=None)])
        assert list(reasons(r).values()) == ["MISSING_FIELD", "MISSING_FIELD"]

    def test_fewer_than_three_has_no_range_and_card_omitted(self) -> None:
        r = reported([reported_row(0), reported_row(1)])
        assert r.same.insufficient is True
        assert r.same.summary is None
        cards, omitted = build_comparison_cards(sample_project(reported_count=2))
        assert cards == []
        assert (omitted[0].id, omitted[0].reason) == ("REPORTED", "INSUFFICIENT")

    def test_three_rows_make_min_median_max(self) -> None:
        r = reported([reported_row(0), reported_row(1), reported_row(2)])
        s = r.same.summary
        assert s is not None
        assert (s.n, s.minManwon, s.medianManwon, s.maxManwon, s.depositManwon) == (3, 118000, 119500, 121000, None)

    def test_subject_itself_excluded_and_lookalike_goes_to_review(self) -> None:
        self_row = asking_row(0, listingRef=subject.listingId)
        maybe = asking_row(1, floor=12, priceManwon=125000)
        r = asking([self_row, maybe, asking_row(2), asking_row(3), asking_row(4)])
        assert reasons(r)["ask-0"] == "SUBJECT_SELF"
        assert r.review[0].reason == "POSSIBLE_SUBJECT"
        assert [x.rowId for x in r.same.included] == ["ask-2", "ask-3", "ask-4"]

    def test_no_use_right_and_stale_asking_excluded(self) -> None:
        r = asking(
            [
                asking_row(1, usage={"appViewAllowed": False, "videoReuseAllowed": False, "basis": ""}),
                asking_row(2, verifiedAt="2026-12-10"),
            ]
        )
        got = reasons(r)
        assert got["ask-1"] == "NO_APP_USE_RIGHT"
        assert got["ask-2"] == "STALE_ASKING"

    def test_nearby_complex_only_when_explicitly_enabled(self) -> None:
        other = {"name": "가상다온아파트", "sido": "서울특별시", "sigungu": "마포구", "legalDong": "상암동", "jibun": "200-1"}
        rows = [
            reported_row(0),
            reported_row(1),
            reported_row(2),
            reported_row(3, complex=other),
            reported_row(4, complex=other),
            reported_row(5, complex=other),
        ]
        off = reported(rows)
        assert off.nearby is None
        assert len(off.same.included) == 3
        assert len([e for e in off.excluded if e.reason == "DIFFERENT_COMPLEX"]) == 3
        on = reported(rows, CompareOptions.model_validate({"nearby": {"enabled": True, "scope": "SAME_LEGAL_DONG"}}))
        assert len(on.same.included) == 3
        assert on.nearby is not None
        assert len(on.nearby.included) == 3
        assert on.same.summary is not None and on.same.summary.maxManwon == 121000
        assert on.nearby.summary is not None and on.nearby.summary.n == 3


class TestMonthlyRent:
    monthly = subject.model_copy(
        update={"dealType": "MONTHLY_RENT", "salePriceManwon": None, "monthlyDepositManwon": 5000, "monthlyRentManwon": 120}
    )

    @staticmethod
    def rent(i: int, dep: int, rent_v: int) -> ComparisonRow:
        return reported_row(i, dealType="MONTHLY_RENT", priceManwon=None, depositManwon=dep, monthlyRentManwon=rent_v)

    @staticmethod
    def arent(i: int, dep: int, rent_v: int) -> ComparisonRow:
        return asking_row(i, dealType="MONTHLY_RENT", priceManwon=None, depositManwon=dep, monthlyRentManwon=rent_v)

    def test_different_deposits_only_omit_rent_summary(self) -> None:
        rent = self.rent
        r = reported([rent(0, 3000, 150), rent(1, 3000, 160), rent(2, 1000, 200), rent(3, 2000, 180)], options, self.monthly)
        assert len(r.same.included) == 4
        assert len(r.same.comparable) == 0
        assert r.same.summary is None
        assert r.same.insufficient is True
        assert r.same.summaryOmittedReason is not None and "보증금" in r.same.summaryOmittedReason

    def test_only_same_deposit_used_in_summary(self) -> None:
        rent = self.rent
        r = reported([rent(0, 5000, 110), rent(1, 5000, 120), rent(2, 5000, 130), rent(3, 3000, 300)], options, self.monthly)
        s = r.same.summary
        assert s is not None
        assert (s.n, s.minManwon, s.medianManwon, s.maxManwon, s.depositManwon) == (3, 110, 120, 130, 5000)
        assert r.same.summaryOmittedReason is not None and "보증금이 다른 1건" in r.same.summaryOmittedReason

    def test_no_rank_from_monthly_rent_alone(self) -> None:
        arent = self.arent
        diff = asking([arent(1, 3000, 100), arent(2, 3000, 110), arent(3, 3000, 120)], options, self.monthly)
        assert rank_subject_among_asking(self.monthly, diff) is None
        same = asking([arent(1, 5000, 100), arent(2, 5000, 130), arent(3, 5000, 140)], options, self.monthly)
        assert rank_subject_among_asking(self.monthly, same) == SubjectRank(2, 4)

    def test_monthly_card_shows_pairs_only(self) -> None:
        rent = self.rent
        p = sample_project()
        q = p.model_copy(
            update={
                "listing": p.listing.model_copy(
                    update={"dealType": "MONTHLY_RENT", "salePriceManwon": None, "monthlyDepositManwon": 5000, "monthlyRentManwon": 120}
                ),
                "comparison": p.comparison.model_copy(
                    update={"reportedRows": [rent(0, 5000, 110), rent(1, 5000, 120), rent(2, 5000, 130), rent(3, 3000, 300)]}
                ),
            }
        )
        cards, _ = build_comparison_cards(q)
        assert cards[0].subjectValue == "보증금 5,000만원 / 월 120만원"
        assert cards[0].groups[0].lead == "보증금 5,000만원이 같은 거래만"
        assert cards[0].groups[0].rangeText == "월 110만원 ~ 130만원"
