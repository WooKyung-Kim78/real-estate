"""앱 아이콘(.ico, .icns)을 그린다. public/favicon.svg 는 Pillow 로 읽을 수 없어 같은 모양(검은 바탕 + 흰 집 + 주황 삼각형)을 직접 그린다.

사용법: python packaging/make_icon.py [출력 경로(기본 build/app.ico)] [출력 경로2 ...] [--icns 출력.icns]
  확장자가 .icns 인 경로는 macOS 아이콘(1024px 원본)으로, 그 밖에는 Windows .ico 로 쓴다.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def draw_icon(size: int = 1024) -> Image.Image:
    """64x64 좌표계의 favicon.svg 를 size 로 확대해 그린다 (저장할 때 Pillow 가 각 크기로 줄인다)."""
    k = size / 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=14 * k, fill="#18181b")
    w = round(5 * k)

    def line(points: list[tuple[float, float]]) -> None:
        pts = [(x * k, y * k) for x, y in points]
        d.line(pts, fill="#ffffff", width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):  # 둥근 끝
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill="#ffffff")

    line([(12, 31), (32, 13), (52, 31)])  # 지붕
    line([(18, 29), (18, 50), (46, 50), (46, 29)])  # 벽
    d.polygon([(28 * k, 33.5 * k), (28 * k, 44.5 * k), (38 * k, 39 * k)], fill="#f97316")
    return img


def save_ico(out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    draw_icon().save(out, format="ICO", sizes=SIZES)


def save_icns(out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    draw_icon(1024).save(out, format="ICNS")


def main(argv: list[str] | None = None) -> int:
    """경로를 여러 개 줄 수 있다: 확장자가 .icns 이면 macOS 아이콘, 그 밖에는 Windows .ico 로 쓴다. --icns 경로 는 .icns 를 추가로 쓴다."""
    args = list(sys.argv[1:] if argv is None else argv)
    icns_paths: list[Path] = []
    paths: list[Path] = []
    i = 0
    while i < len(args):
        if args[i] == "--icns":
            if i + 1 >= len(args):
                print("--icns 뒤에 출력 경로가 필요합니다", file=sys.stderr)
                return 1
            icns_paths.append(Path(args[i + 1]))
            i += 2
            continue
        paths.append(Path(args[i]))
        i += 1
    if not paths and not icns_paths:
        paths.append(Path("build") / "app.ico")
    for out in paths:
        if out.suffix.lower() == ".icns":
            icns_paths.append(out)
        else:
            save_ico(out)
            print(f"아이콘을 만들었습니다: {out}")
    for out in icns_paths:
        save_icns(out)
        print(f"아이콘을 만들었습니다: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
