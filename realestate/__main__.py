"""`python -m realestate` 로 서버를 시작한다. 가져오기를 가볍게 두려고 서버 모듈은 실행할 때 불러온다."""

from __future__ import annotations


def main() -> None:
    from realestate.server.main import run

    run()


if __name__ == "__main__":
    main()
