"""경로 규칙.

- ASSET_DIR(public/): 프로그램에 포함된 읽기 전용 자료 (글꼴·배경 음악·샘플 사진)
- DATA_DIR(data/):    사용자 데이터 (DB·프로젝트·업로드 사진·생성한 음성). 환경 변수 REALESTATE_DATA_DIR 로 바꾼다.
  설치판에서는 운영체제별 사용자 데이터 폴더(default_user_data_dir)를 쓴다: Windows %APPDATA%\\real-estate,
  macOS ~/Library/Application Support/real-estate, Linux $XDG_DATA_HOME(기본 ~/.local/share)/real-estate.

프로젝트 JSON 의 사진 경로(src)는 예전과 같이 'local-media/abc.jpg', 'sample-media/room-1.png' 처럼 public/ 기준 상대 경로다.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
# PyInstaller 로 묶었을 때는 압축이 풀린 임시 폴더(sys._MEIPASS)가 기준이다
ROOT = Path(getattr(sys, "_MEIPASS", PACKAGE_DIR.parent)).resolve()
# 묶은 실행 파일이 이 첫 인자로 받으면 `python -m 모듈 인자…` 처럼 realestate.cli.* 모듈을 실행한다 (렌더 하위 프로세스용)
RUN_MODULE_FLAG = "--run-module"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def is_installed() -> bool:
    """설치판(묶은 실행 파일 또는 REALESTATE_INSTALLED=1)이면 사용자 데이터를 운영체제별 사용자 데이터 폴더(default_user_data_dir)에 둔다."""
    return is_frozen() or os.environ.get("REALESTATE_INSTALLED") == "1"


def default_user_data_dir(platform: str | None = None, environ: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """설치판의 사용자 데이터 폴더. Windows: %APPDATA%\\real-estate, macOS: ~/Library/Application Support/real-estate,
    그 밖(Linux): $XDG_DATA_HOME 또는 ~/.local/share 아래 real-estate."""
    plat = platform or sys.platform
    env = os.environ if environ is None else environ
    h = home or Path.home()
    if plat == "win32":
        return Path(env.get("APPDATA") or str(h / "AppData" / "Roaming")) / "real-estate"
    if plat == "darwin":
        return h / "Library" / "Application Support" / "real-estate"
    return Path(env.get("XDG_DATA_HOME") or str(h / ".local" / "share")) / "real-estate"


def log_dir(platform: str | None = None, data: Path | None = None, home: Path | None = None) -> Path:
    """터미널 없이 실행될 때(Finder 더블클릭 등) 로그를 쓰는 폴더. macOS: ~/Library/Logs/real-estate, 그 밖: 데이터 폴더."""
    if (platform or sys.platform) == "darwin":
        return (home or Path.home()) / "Library" / "Logs" / "real-estate"
    return data if data is not None else data_dir()


def asset_dir() -> Path:
    return Path(os.environ.get("REALESTATE_ASSET_DIR") or ROOT / "public").resolve()


def data_dir() -> Path:
    return Path(os.environ.get("REALESTATE_DATA_DIR") or (default_user_data_dir() if is_installed() else ROOT / "data")).resolve()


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
