"""CLI 공통 도우미 (`--이름 값` 형태의 인자 읽기, 파이프 출력 인코딩)"""

from __future__ import annotations

import sys


def get_arg(argv: list[str], name: str) -> str | None:
    flag = f"--{name}"
    if flag not in argv:
        return None
    i = argv.index(flag)
    return argv[i + 1] if i + 1 < len(argv) else None


def use_utf8_streams() -> None:
    # 파이프로 연결된 출력도 한글이 깨지지 않도록 UTF-8 로 고정한다
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")
