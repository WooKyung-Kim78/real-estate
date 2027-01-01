"""영상 글씨체 목록. 글꼴 파일은 public/fonts 에 둔다 (저장소에는 올리지 않음, README 참고).

파일이 없으면 시스템 한글 폰트(Windows 맑은 고딕, macOS 애플 SD 산돌고딕 Neo 등)로 대체한다. 외부 웹폰트는 내려받지 않는다.
.ttc(글꼴 모음)는 굵기별 면(face) 번호가 다르므로 Pillow 로 면 이름을 읽어 보통·굵은 면을 고른다 (ttc_face_index).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

FontId = Literal["binggrae", "system"]
FONT_IDS: tuple[FontId, ...] = ("binggrae", "system")
DEFAULT_FONT: FontId = "binggrae"

# 시스템 대체 글꼴 후보 (Pillow 에서 파일 경로로 연다). Windows → macOS → Linux 순. '~' 는 사용자 폴더로 바꿔 찾는다
SYSTEM_FONT_CANDIDATES: dict[int, list[str]] = {
    400: [
        "C:/Windows/Fonts/malgun.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "/Library/Fonts/NanumGothic.ttf",
        "~/Library/Fonts/NanumGothic.ttf",
        "/System/Library/Fonts/Supplemental/NanumGothic.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    ],
    700: [
        "C:/Windows/Fonts/malgunbd.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/Library/Fonts/NanumGothicBold.ttf",
        "~/Library/Fonts/NanumGothicBold.ttf",
        "/System/Library/Fonts/Supplemental/NanumGothic.ttc",
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    ],
}

# 글꼴에 없는 글자(㎡ 등)를 채우는 마지막 대체 글꼴
LAST_RESORT_FONTS: tuple[str, ...] = (
    "C:/Windows/Fonts/NotoSansKR-VF.ttf",
    "C:/Windows/Fonts/seguisym.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arialuni.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)

COLLECTION_SUFFIXES = (".ttc", ".otc")
MAX_COLLECTION_FACES = 64
# Pillow 로 면 번호를 열어 (패밀리, 스타일) 이름을 돌려주는 함수. 없는 번호이면 OSError (시험에서 가짜로 바꾼다)
FaceOpener = Callable[[str, int], tuple[str, str]]

_NOT_UPRIGHT = re.compile(r"italic|oblique", re.IGNORECASE)
_FAMILY_WEIGHT = re.compile(r"[\s_-](semi[\s_-]?bold|demi[\s_-]?bold|extra[\s_-]?bold|ultra[\s_-]?bold|bold|heavy|black|medium|light)$", re.IGNORECASE)
_KOREAN_FAMILY = re.compile(r"(^|[\s_-])KR($|[\s_-])|korean|hangul|gothic\s*neo|nanum", re.IGNORECASE)
_REGULAR_STYLES = {"regular", "normal", "book", "roman", ""}
_BOLD_RANK = {"bold": 0, "semibold": 3, "demibold": 3, "extrabold": 4, "ultrabold": 4, "heavy": 5, "black": 6}
_REGULAR_RANK = {**dict.fromkeys(_REGULAR_STYLES, 0), "medium": 2, "light": 4}


def _pillow_face_opener(path: str, index: int) -> tuple[str, str]:
    from PIL import ImageFont

    family, style = ImageFont.truetype(path, 10, index=index).getname()
    return str(family), str(style)


@dataclass(frozen=True)
class FontSpec:
    """Pillow 로 열 글꼴: 파일 경로와 (.ttc 일 때) 면 번호"""

    path: str
    index: int = 0


def collection_face_names(path: str, open_face: FaceOpener | None = None) -> list[tuple[str, str]]:
    """글꼴 모음 파일의 면마다 (패밀리, 스타일) 이름. 번호가 없어질 때(OSError)까지 읽는다."""
    opener = open_face or _pillow_face_opener
    names: list[tuple[str, str]] = []
    for i in range(MAX_COLLECTION_FACES):
        try:
            names.append(opener(path, i))
        except (OSError, ValueError):
            break
    return names


def _style_key(family: str, style: str) -> str:
    """스타일 이름(소문자, 공백·구분자 제거). 스타일이 Regular 인데 패밀리 이름이 ‘… Bold’ 처럼 굵기로 끝나면 그 굵기를 쓴다."""
    s = re.sub(r"[\s_-]", "", style).lower()
    if s in _REGULAR_STYLES:
        m = _FAMILY_WEIGHT.search(family)
        if m:
            return re.sub(r"[\s_-]", "", m[1]).lower()
    return s


def choose_face_index(names: Sequence[tuple[str, str]], bold: bool) -> int:
    """면 이름 목록에서 보통(bold=False)·굵은(bold=True) 면 번호를 고른다. 기울임은 피하고, 한글용 면(Noto CJK KR 등)을 우선하며,
    정확한 이름이 없으면 가까운 굵기(Medium·SemiBold 등)를, 그마저 없으면 0 번을 쓴다."""
    table = _BOLD_RANK if bold else _REGULAR_RANK
    best: tuple[int, int, int] | None = None
    for i, (family, style) in enumerate(names):
        if _NOT_UPRIGHT.search(style) or _NOT_UPRIGHT.search(family):
            continue
        rank = table.get(_style_key(family, style))
        if rank is None:
            continue
        key = (rank, 0 if _KOREAN_FAMILY.search(family) else 1, i)
        if best is None or key < best:
            best = key
    return best[2] if best else 0


def ttc_face_index(path: str, bold: bool, open_face: FaceOpener | None = None) -> int:
    """.ttc/.otc 파일에서 보통·굵은 면 번호를 읽어 고른다. 그 밖의 파일이거나 읽지 못하면 0."""
    if not path.lower().endswith(COLLECTION_SUFFIXES):
        return 0
    if open_face is None:
        return _cached_face_index(path, bold)
    return choose_face_index(collection_face_names(path, open_face), bold)


@lru_cache(maxsize=32)
def _cached_face_index(path: str, bold: bool) -> int:
    return choose_face_index(collection_face_names(path), bold)


def _existing(paths: Sequence[str | Path], exists: Callable[[str], bool], home: Path | None) -> list[str]:
    out: list[str] = []
    for p in paths:
        s = str(p)
        if s.startswith("~"):
            s = str((home or Path.home()) / s[2:])
        if exists(s):
            out.append(s)
    return out


def pick_system_font(
    bold: bool,
    *,
    exists: Callable[[str], bool] = os.path.isfile,
    open_face: FaceOpener | None = None,
    home: Path | None = None,
) -> FontSpec | None:
    """후보 목록에서 처음으로 있는 시스템 한글 글꼴 (.ttc 는 굵기에 맞는 면 번호 포함)"""
    found = _existing(SYSTEM_FONT_CANDIDATES[700 if bold else 400], exists, home)
    return FontSpec(found[0], ttc_face_index(found[0], bold, open_face)) if found else None


def last_resort_fonts(
    bold: bool, *, exists: Callable[[str], bool] = os.path.isfile, open_face: FaceOpener | None = None
) -> list[FontSpec]:
    return [FontSpec(p, ttc_face_index(p, bold, open_face)) for p in _existing(LAST_RESORT_FONTS, exists, None)]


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
    FontOption(id="system", label="시스템 고딕 (맑은 고딕 · 애플 SD 산돌고딕 Neo · Noto Sans KR)", family=None),
)


def font_option(font_id: str | None) -> FontOption:
    for o in FONT_OPTIONS:
        if o.id == font_id:
            return o
    return next(o for o in FONT_OPTIONS if o.id == DEFAULT_FONT)
