"""영상 글씨체 목록. 글꼴 파일은 public/fonts 에 둔다 (저장소에는 올리지 않음, README 참고).

파일이 없으면 시스템 한글 폰트(맑은 고딕 등)로 대체한다. 외부 웹폰트는 내려받지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FontId = Literal["binggrae", "system"]
FONT_IDS: tuple[FontId, ...] = ("binggrae", "system")
DEFAULT_FONT: FontId = "binggrae"

# 시스템 대체 글꼴 후보 (Pillow 에서 파일 경로로 연다). Windows → macOS → Linux 순
SYSTEM_FONT_CANDIDATES: dict[int, list[str]] = {
    400: [
        "C:/Windows/Fonts/malgun.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    ],
    700: [
        "C:/Windows/Fonts/malgunbd.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    ],
}


@dataclass(frozen=True)
class FontFile:
    file: str  # public/ 기준 경로
    weight: int


@dataclass(frozen=True)
class FontOption:
    id: FontId
    label: str
    family: str | None
    files: tuple[FontFile, ...] = field(default_factory=tuple)


FONT_OPTIONS: tuple[FontOption, ...] = (
    FontOption(
        id="binggrae",
        label="빙그레 삼양체",
        family="BinggraeSamanco",
        files=(FontFile("fonts/BinggraeSamanco.ttf", 400), FontFile("fonts/BinggraeSamanco-Bold.ttf", 700)),
    ),
    FontOption(id="system", label="시스템 고딕 (맑은 고딕 · Noto Sans KR)", family=None),
)


def font_option(font_id: str | None) -> FontOption:
    for o in FONT_OPTIONS:
        if o.id == font_id:
            return o
    return next(o for o in FONT_OPTIONS if o.id == DEFAULT_FONT)
