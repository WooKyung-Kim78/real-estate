"""PyInstaller 진입점: 설치판 실행 파일이 시작하는 곳 (realestate.__main__.main 과 같다)."""

import multiprocessing
import sys

from realestate.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
