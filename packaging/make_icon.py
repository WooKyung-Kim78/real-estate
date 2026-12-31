"""앱 아이콘(.ico)을 그린다. public/favicon.svg 는 Pillow 로 읽을 수 없어 같은 모양(검은 바탕 + 흰 집 + 주황 삼각형)을 직접 그린다.

사용법: python packaging/make_icon.py [출력 경로(기본 build/app.ico)]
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


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    out = Path(args[0]) if args else Path("build") / "app.ico"
    out.parent.mkdir(parents=True, exist_ok=True)
    draw_icon().save(out, format="ICO", sizes=SIZES)
    print(f"아이콘을 만들었습니다: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
