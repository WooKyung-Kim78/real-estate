"""`python -m realestate` 또는 설치된 RealEstateShorts.exe 로 프로그램을 시작한다.

숨은 첫 인자 `--run-module realestate.cli.render <인자…>` 는 묶은 실행 파일(PyInstaller)에서 `python -m 모듈` 대신 쓴다
(렌더 하위 프로세스가 같은 실행 파일을 다시 실행한다). realestate.cli.* 모듈만 실행한다.
"""

from __future__ import annotations

import sys

from realestate.paths import RUN_MODULE_FLAG


def run_module(name: str, args: list[str]) -> int:
    import importlib
    import runpy

    if not name.startswith("realestate.cli.") or name.endswith("."):
        print(f"실행할 수 없는 모듈입니다: {name}", file=sys.stderr)
        return 2
    mod = importlib.import_module(name)
    main = getattr(mod, "main", None)
    if callable(main):
        code = main(args)
        return code if isinstance(code, int) else 0
    sys.argv = [name, *args]
    runpy.run_module(name, run_name="__main__", alter_sys=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == RUN_MODULE_FLAG:
        if len(args) < 2:
            print(f"사용법: {RUN_MODULE_FLAG} realestate.cli.<모듈> [인자…]", file=sys.stderr)
            return 2
        return run_module(args[1], args[2:])
    from realestate.launcher import main as launch

    return launch(args)


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    sys.exit(main())
