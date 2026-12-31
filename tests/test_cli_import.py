import json
import subprocess
import sys
from pathlib import Path

import pytest

from realestate.cli import import_molit
from realestate.lib.samples import sample_project

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"


def write_project(tmp_path: Path, **comparison: object) -> Path:
    p = sample_project(approved=False, reported_count=0)
    data = p.to_json_dict()
    data["comparison"] = {**data["comparison"], **comparison}
    file = tmp_path / "project.json"
    file.write_text(json.dumps(data), encoding="utf-8")
    return file


class TestImportMolitCli:
    def test_prints_summary_only_without_project(self, capsys: pytest.CaptureFixture[str]) -> None:
        code = import_molit.main(["--csv", str(SAMPLES / "molit-apt-sale.csv"), "--date", "2026-12-29"])
        out = capsys.readouterr().out
        assert code == 0
        assert "(utf-8, 매매)" in out
        assert "읽은 행 10건, 읽을 수 없는 행 2건" in out
        assert out.count("  줄 ") == 2

    def test_usage_error_without_csv(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert import_molit.main([]) == 1
        assert "사용법" in capsys.readouterr().err

    def test_file_error_exits_with_code_2(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        bad = tmp_path / "bad.csv"
        bad.write_text("a,b\n1,2\n", encoding="utf-8")
        assert import_molit.main(["--csv", str(bad)]) == 2
        captured = capsys.readouterr()
        assert "파일 오류: 헤더 행을 찾지 못했습니다" in captured.err
        assert "읽은 행 0건" in captured.out

    def test_merges_rows_into_project_and_sets_query_date(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        project = write_project(tmp_path, queryDate=None)
        out = tmp_path / "out.json"
        code = import_molit.main(
            ["--csv", str(SAMPLES / "molit-apt-sale.csv"), "--project", str(project), "--out", str(out), "--date", "2026-12-29"]
        )
        assert code == 0
        assert f"저장: {out} (reportedRows 10건)" in capsys.readouterr().out
        saved = json.loads(out.read_text(encoding="utf-8"))
        assert len(saved["comparison"]["reportedRows"]) == 10
        assert saved["comparison"]["queryDate"] == "2026-12-29"
        assert saved["comparison"]["reportedRows"][0]["verifiedAt"] == "2026-12-29"
        # --out 을 주었으므로 원본 프로젝트는 바뀌지 않는다
        assert json.loads(project.read_text(encoding="utf-8"))["comparison"].get("reportedRows", []) == []

    def test_second_import_of_same_file_is_skipped_and_overwrites_project_by_default(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        project = write_project(tmp_path)
        args = ["--csv", str(SAMPLES / "molit-apt-sale.csv"), "--project", str(project), "--date", "2026-12-29"]
        assert import_molit.main(args) == 0
        capsys.readouterr()
        assert import_molit.main(args) == 0
        out = capsys.readouterr().out
        assert "이미 가져온 파일(같은 내용)이라 건너뛰었습니다." in out
        assert "(reportedRows 10건)" in out
        assert len(json.loads(project.read_text(encoding="utf-8"))["comparison"]["reportedRows"]) == 10

    def test_asking_kind_fills_asking_rows(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        project = write_project(tmp_path)
        assert import_molit.main(["--csv", str(SAMPLES / "asking.csv"), "--kind", "asking", "--project", str(project)]) == 0
        assert "(askingRows 4건)" in capsys.readouterr().out
        saved = json.loads(project.read_text(encoding="utf-8"))["comparison"]
        assert [r["rowId"] for r in saved["askingRows"]] == ["A-1", "A-2", "A-3", "A-4"]
        assert saved["reportedRows"] == []

    def test_invalid_project_exits_with_code_1(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        project = tmp_path / "project.json"
        project.write_text(json.dumps({"listing": {}}), encoding="utf-8")
        assert import_molit.main(["--csv", str(SAMPLES / "molit-apt-sale.csv"), "--project", str(project)]) == 1
        assert capsys.readouterr().err.strip()

    def test_runs_as_module(self) -> None:
        r = subprocess.run(
            [sys.executable, "-m", "realestate.cli.import_molit", "--csv", str(SAMPLES / "molit-apt-rent.csv"), "--date", "2026-12-29"],
            capture_output=True,
            cwd=ROOT,
            check=False,
        )
        assert r.returncode == 0
        assert "읽은 행 6건, 읽을 수 없는 행 0건" in r.stdout.decode("utf-8")
