"""설치판 패키징 보조 스크립트 시험 (PyInstaller·Inno Setup 자체는 packaging/build.ps1 로 실제 빌드해 확인한다)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


def test_make_icon_writes_multi_size_ico(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("make_icon", ROOT / "packaging" / "make_icon.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path / "nested" / "app.ico"
    assert mod.main([str(out)]) == 0
    with Image.open(out) as ico:
        assert {(s, s) for s in (16, 32, 48, 256)} <= set(ico.info["sizes"])
        ico.size = (256, 256)
        px = ico.convert("RGBA").getpixel((128, 20))
    assert px[3] == 255  # 둥근 사각형 안쪽은 불투명하다
