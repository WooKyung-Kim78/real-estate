"""국토교통부 실거래가 CSV / 호가 CSV 가져오기.

사용법:
  python -m realestate.cli.import_molit --csv samples/molit-apt-sale.csv                       (요약만 출력)
  python -m realestate.cli.import_molit --csv <file> --project <project.json> [--out <project.json>] [--kind reported|asking] [--date YYYY-MM-DD]
읽을 수 없는 행은 줄 번호와 사유를 출력하며, 누락 값은 0원으로 바꾸지 않는다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ..lib.compare.asking import AskingCsvInput, parse_asking_csv
from ..lib.compare.molit import CsvProviderInput, ImportResult, merge_imported_rows, parse_molit_csv
from ..lib.format import today_kst
from ..lib.schema import parse_project
from ._args import get_arg, use_utf8_streams

USAGE = "사용법: python -m realestate.cli.import_molit --csv <file.csv> [--project <project.json>] [--out <project.json>] [--kind reported|asking] [--date YYYY-MM-DD]"


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)
    csv_path = get_arg(args, "csv")
    if not csv_path:
        print(USAGE, file=sys.stderr)
        return 1
    kind = get_arg(args, "kind") or "reported"
    date = get_arg(args, "date") or today_kst()
    try:
        data = Path(csv_path).read_bytes()
    except OSError as e:
        print(f"파일을 읽을 수 없습니다: {e}", file=sys.stderr)
        return 1
    file_name = Path(csv_path).name
    result: ImportResult = (
        parse_asking_csv(AskingCsvInput(fileName=file_name, bytes=data))
        if kind == "asking"
        else parse_molit_csv(CsvProviderInput(fileName=file_name, bytes=data, verifiedAt=date))
    )

    detected = f", {'매매' if result.detected == 'SALE' else '전월세'}" if result.detected else ""
    print(f"파일: {csv_path} ({result.encoding}{detected})")
    for e in result.fileErrors:
        print(f"파일 오류: {e}", file=sys.stderr)
    print(f"읽은 행 {len(result.rows)}건, 읽을 수 없는 행 {len(result.errors)}건")
    for e in result.errors:
        print(f"  줄 {e.lineNumber}: {e.reason}")
    if result.fileErrors:
        return 2

    project_file = get_arg(args, "project")
    if project_file:
        project, errors = parse_project(json.loads(Path(project_file).read_text(encoding="utf-8")))
        if project is None:
            print("\n".join(errors), file=sys.stderr)
            return 1
        key = "askingRows" if kind == "asking" else "reportedRows"
        merged = merge_imported_rows(getattr(project.comparison, key), result)
        if merged.skipped:
            print("이미 가져온 파일(같은 내용)이라 건너뛰었습니다.")
        setattr(project.comparison, key, merged.rows)
        if project.comparison.queryDate is None:
            project.comparison.queryDate = date
        # 비교 자료가 바뀌므로 기존 승인은 무효이다 (validate 가 다시 차단한다)
        out = get_arg(args, "out") or project_file
        Path(out).write_text(json.dumps(project.to_json_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"저장: {out} ({key} {len(merged.rows)}건)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
