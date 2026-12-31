import json
from pathlib import Path

from realestate.lib.compare.asking import AskingCsvInput, parse_asking_csv
from realestate.lib.compare.cards import compute_results
from realestate.lib.compare.molit import CsvProviderInput, merge_imported_rows, parse_molit_csv
from realestate.lib.schema import parse_project

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def sample(n: str) -> bytes:
    return (SAMPLES / n).read_bytes()


def enc(s: str) -> bytes:
    return s.encode("utf-8")


class TestMolitCsv:
    def test_header_after_notice_rows_and_unreadable_rows_reported_with_reason(self) -> None:
        r = parse_molit_csv(CsvProviderInput(fileName="molit-apt-sale.csv", bytes=sample("molit-apt-sale.csv"), verifiedAt="2026-12-29"))
        assert r.fileErrors == []
        assert r.detected == "SALE"
        assert len(r.rows) == 10
        assert len(r.errors) == 2
        assert "거래금액" in r.errors[0].reason
        assert "계약" in r.errors[1].reason
        assert all(e.lineNumber > 0 and e.raw for e in r.errors)
        cancelled = next((x for x in r.rows if x.cancelled == "YES"), None)
        assert cancelled is not None and cancelled.priceManwon == 110000
        first = r.rows[0]
        assert (first.kind, first.dealType, first.priceManwon, first.contractDate, first.floor) == (
            "REPORTED_TRANSACTION",
            "SALE",
            118500,
            "2026-12-03",
            7,
        )

    def test_rejects_whole_file_without_required_columns_or_with_non_manwon_unit(self) -> None:
        no_col = parse_molit_csv(
            CsvProviderInput(
                fileName="a.csv",
                bytes=enc('시군구,단지명,거래금액(만원)\n서울특별시 마포구 상암동,가상,"100,000"\n'),
                verifiedAt="2026-12-29",
            )
        )
        assert no_col.rows == []
        assert "필수 열" in no_col.fileErrors[0]
        won = parse_molit_csv(
            CsvProviderInput(
                fileName="a.csv",
                bytes=enc(
                    '시군구,번지,단지명,전용면적(㎡),계약년월,계약일,거래금액(원),층\n서울특별시 마포구 상암동,1-1,가상,84,202612,1,"1,000,000,000",3\n'
                ),
                verifiedAt="2026-12-29",
            )
        )
        assert won.rows == []
        assert "만원이 아닙니다" in won.fileErrors[0]

    def test_returns_error_without_header(self) -> None:
        r = parse_molit_csv(CsvProviderInput(fileName="x.csv", bytes=enc("a,b\n1,2\n"), verifiedAt="2026-12-29"))
        assert "헤더" in r.fileErrors[0]

    def test_rental_csv_jeonse_has_no_rent_and_monthly_keeps_pair(self) -> None:
        r = parse_molit_csv(CsvProviderInput(fileName="rent.csv", bytes=sample("molit-apt-rent.csv"), verifiedAt="2026-12-29"))
        assert r.errors == []
        jeonse = [x for x in r.rows if x.dealType == "JEONSE"]
        monthly = [x for x in r.rows if x.dealType == "MONTHLY_RENT"]
        assert len(jeonse) == 3
        assert all(x.monthlyRentManwon is None and x.depositManwon is not None and x.depositManwon > 0 for x in jeonse)
        assert [(x.depositManwon, x.monthlyRentManwon) for x in monthly] == [(5000, 120), (5000, 125), (3000, 150)]
        assert all(x.cancelled == "UNKNOWN" for x in r.rows)

    def test_missing_monthly_rent_is_row_error(self) -> None:
        csv = '시군구,번지,단지명,전월세구분,전용면적(㎡),계약년월,계약일,보증금(만원),월세금(만원),층\n서울특별시 마포구 상암동,1-1,가상,월세,84,202612,1,"5,000",,3\n'
        r = parse_molit_csv(CsvProviderInput(fileName="r.csv", bytes=enc(csv), verifiedAt="2026-12-29"))
        assert r.rows == []
        assert "월세금" in r.errors[0].reason

    def test_handles_utf8_bom_and_skips_reimport_of_same_file(self) -> None:
        data = b"\xef\xbb\xbf" + sample("molit-apt-sale.csv")
        first = parse_molit_csv(CsvProviderInput(fileName="s.csv", bytes=data, verifiedAt="2026-12-29"))
        assert len(first.rows) == 10
        merged = merge_imported_rows([], first)
        assert merge_imported_rows(merged.rows, first).skipped is True

    def test_sample_csv_gives_five_valid_same_complex_samples(self) -> None:
        parsed, errors = parse_project(json.loads((SAMPLES / "project-with-compare.json").read_text(encoding="utf-8")))
        assert errors == []
        assert parsed is not None
        reported = compute_results(parsed).reported
        assert reported is not None
        assert len(reported.same.included) == 5
        assert reported.same.summary is not None
        assert (reported.same.summary.n, reported.same.summary.minManwon, reported.same.summary.maxManwon) == (5, 117000, 122500)
        why = {e.row.sourceRowNumber: e.reason for e in reported.excluded}
        assert sorted(why.values()) == ["AREA_OUT_OF_RANGE", "CANCELLED", "DIFFERENT_COMPLEX", "DIFFERENT_COMPLEX", "OUT_OF_PERIOD"]


class TestAskingCsv:
    def test_records_app_view_and_video_reuse_separately(self) -> None:
        csv = (
            "거래유형,단지명,시군구,법정동,전용면적,출처,확인일,앱조회허용,영상재사용허용,매매가(만원),보증금(만원),월차임(만원)\n"
            '매매,가상한빛아파트,마포구,상암동,84.97,제휴,2026-12-28,Y,N,"124,000",,\n'
            '월세,가상한빛아파트,마포구,상암동,84.97,제휴,2026-12-28,Y,Y,,"5,000",\n'
            "매매,가상한빛아파트,마포구,상암동,84.97,제휴,2026-12-28,Y,Y,12억,,"
        )
        r = parse_asking_csv(AskingCsvInput(fileName="a.csv", bytes=enc(csv)))
        assert len(r.rows) == 1
        assert r.rows[0].usage.appViewAllowed is True
        assert r.rows[0].usage.videoReuseAllowed is False
        assert len(r.errors) == 2
        assert "월차임" in r.errors[0].reason

    def test_reads_sample_asking_csv(self) -> None:
        r = parse_asking_csv(AskingCsvInput(fileName="asking.csv", bytes=sample("asking.csv")))
        assert r.errors == []
        assert len(r.rows) == 4
        assert r.rows[-1].listingRef == "sample-sale-001"
