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


def _load_make_icon():
    spec = importlib.util.spec_from_file_location("make_icon", ROOT / "packaging" / "make_icon.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_make_icon_writes_icns(tmp_path: Path) -> None:
    out = tmp_path / "nested" / "app.icns"
    assert _load_make_icon().main([str(out)]) == 0
    assert out.read_bytes()[:4] == b"icns"
    with Image.open(out) as icns:
        assert icns.format == "ICNS"
        assert icns.size == (1024, 1024)
        assert (512, 512, 2) in icns.info["sizes"]


def test_make_icon_writes_both_formats(tmp_path: Path) -> None:
    mod = _load_make_icon()
    ico, icns = tmp_path / "a.ico", tmp_path / "b" / "a.icns"
    assert mod.main([str(ico), "--icns", str(icns)]) == 0
    assert ico.read_bytes()[:4] == b"\x00\x00\x01\x00"
    assert icns.read_bytes()[:4] == b"icns"
    assert mod.main(["--icns"]) == 1
