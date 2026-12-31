"""외부 의존성 없는 CSV 파서 (따옴표·쉼표·CRLF 지원) 와 바이트 디코딩"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .jsutil import js_trim


def decode_csv_bytes(data: bytes) -> tuple[str, Literal["utf-8", "euc-kr"]]:
    """(text, encoding). UTF-8 로 읽히지 않으면 CP949(EUC-KR)로 읽는다."""
    try:
        # 디코더가 BOM 을 한 번 제거하고, 남은 BOM 이 있으면 한 번 더 제거한다
        body = data[3:] if data.startswith(b"\xef\xbb\xbf") else data
        text = body.decode("utf-8")
        return text.removeprefix("\ufeff"), "utf-8"
    except UnicodeDecodeError:
        # 국토교통부 실거래가 CSV 는 CP949(EUC-KR) 로 내려받는 경우가 많다
        return data.decode("cp949", errors="replace"), "euc-kr"


@dataclass
class CsvLine:
    # 파일 내 1-기준 줄 번호
    lineNumber: int
    cells: list[str]
    raw: str


def parse_csv(text: str) -> list[CsvLine]:
    lines: list[CsvLine] = []
    cells: list[str] = []
    cur = ""
    in_quotes = False
    line_number = 1
    start_line = 1
    raw_start = 0

    def flush(end_idx: int) -> None:
        nonlocal cells, cur
        cells.append(cur)
        raw = text[raw_start:end_idx]
        if not (len(cells) == 1 and js_trim(cells[0]) == ""):
            lines.append(CsvLine(start_line, cells, raw))
        cells = []
        cur = ""

    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    cur += '"'
                    i += 1
                else:
                    in_quotes = False
            else:
                if ch == "\n":
                    line_number += 1
                cur += ch
        elif ch == '"':
            in_quotes = True
        elif ch == ",":
            cells.append(cur)
            cur = ""
        elif ch == "\n" or ch == "\r":
            if ch == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            flush(i)
            line_number += 1
            start_line = line_number
            raw_start = i + 1
        else:
            cur += ch
        i += 1
    if cur != "" or cells:
        flush(n)
    return lines


@dataclass
class ImportRowError:
    """TypeScript 의 ImportError (Python 내장 이름과 겹쳐 바꿨다)"""

    lineNumber: int
    reason: str
    raw: str


def _to_number(n: int) -> int | float:
    return n if abs(n) <= 2**53 else float(n)


def parse_integer_amount(v: str | None) -> int | float | None:
    """ "125,000" → 125000. 비어 있거나 숫자가 아니면 None (0 으로 바꾸지 않음)"""
    if v is None:
        return None
    s = js_trim(v).replace(",", "")
    if not re.fullmatch(r"-?[0-9]+", s):
        return None
    return _to_number(int(s))


def parse_decimal(v: str | None) -> int | float | None:
    if v is None:
        return None
    s = js_trim(v).replace(",", "")
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", s):
        return None
    f = float(s)
    return int(f) if f.is_integer() and abs(f) <= 2**53 else f
