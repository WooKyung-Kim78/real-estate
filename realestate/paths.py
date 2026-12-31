"""경로 규칙.

- ASSET_DIR(public/): 프로그램에 포함된 읽기 전용 자료 (글꼴·배경 음악·샘플 사진)
- DATA_DIR(data/):    사용자 데이터 (DB·프로젝트·업로드 사진·생성한 음성). 환경 변수 REALESTATE_DATA_DIR 로 바꾼다.
  설치판에서는 %APPDATA%\\real-estate 를 쓰도록 realestate.__main__ 이 이 환경 변수를 지정한다.

프로젝트 JSON 의 사진 경로(src)는 예전과 같이 'local-media/abc.jpg', 'sample-media/room-1.png' 처럼 public/ 기준 상대 경로다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
# PyInstaller 로 묶었을 때는 압축이 풀린 임시 폴더(sys._MEIPASS)가 기준이다
ROOT = Path(getattr(sys, "_MEIPASS", PACKAGE_DIR.parent)).resolve()


def asset_dir() -> Path:
    return Path(os.environ.get("REALESTATE_ASSET_DIR") or ROOT / "public").resolve()


def data_dir() -> Path:
    return Path(os.environ.get("REALESTATE_DATA_DIR") or ROOT / "data").resolve()


def local_media_dir() -> Path:
    return data_dir() / "local-media"


def resolve_media(src: str) -> Path | None:
    """프로젝트의 사진·음악 상대 경로를 실제 파일 경로로 바꾼다. 폴더 밖으로 나가는 경로나 없는 파일은 None."""
    rel = src.replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return None
    candidates: list[Path] = []
    if rel.startswith("local-media/"):
        candidates.append(data_dir() / rel)
    candidates.append(asset_dir() / rel)
    for c in candidates:
        c = c.resolve()
        base = data_dir() if c.is_relative_to(data_dir()) else asset_dir()
        if c.is_relative_to(base) and c.is_file():
            return c
    return None
