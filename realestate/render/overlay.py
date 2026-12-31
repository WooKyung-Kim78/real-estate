"""영상 글씨·카드 정지 화면(투명 RGBA 1080x1920)을 Pillow 로 그린다.

예전에는 Chrome(Remotion)이 같은 그림을 그렸다 (src/remotion/ListingVideo.tsx). 레이아웃·색·글자 크기·그림자는 그 CSS 를 그대로 따르고,
브라우저가 해 주던 줄 바꿈(한글은 음절·단어 단위), 줄 높이(line-height), 가운데 정렬은 아래 작은 조판기가 흉내 낸다.
사진은 그리지 않는다 (fast_render 가 사진 위에 이 정지 화면을 얹는다). 사진 장면의 위·아래 어두운 그라데이션은 여기에 포함된다.
"""

from __future__ import annotations

import math
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageFont

from ..lib.fonts import FONT_OPTIONS, SYSTEM_FONT_CANDIDATES, font_option
from ..lib.property import property_short_label
from ..lib.schema import Project
from ..lib.storyboard import HEIGHT, WIDTH, TimedScene
from ..paths import asset_dir

W = WIDTH
H = HEIGHT
# 글씨를 이 배수로 크게 그린 뒤 평균을 내어 줄인다 (힌팅 없이 면적 비율로 안티앨리어싱 하는 브라우저 글씨와 비슷해진다)
TEXT_SS = 4
SHAPE_SS = 4
# ????(Skia)? ??? ?????? ????? ?? ? ???. ?? ??? ?? ??? ? ??? ?? ??? (1 ?? ???? ??)
TEXT_COVERAGE_GAMMA = 0.8

RGBA = tuple[int, int, int, float]
Wrap = Literal["normal", "keep-all", "words", "nowrap"]
Align = Literal["left", "center"]
U8 = NDArray[np.uint8]
F32 = NDArray[np.float32]
Painter = Callable[["Canvas", float], None]

WHITE: RGBA = (255, 255, 255, 1.0)
BG = (11, 18, 32)
PANEL = (22, 33, 58)
MUTED: RGBA = (169, 182, 208, 1.0)
ACCENT: RGBA = (255, 209, 102, 1.0)
WARN: RGBA = (255, 138, 138, 1.0)

# 쇼츠 하단·우측 UI 와 겹치지 않는 안전 영역
SAFE_LEFT = 64
SAFE_RIGHT = 130
SAFE_TOP = 280
BOTTOM_FOOTER = 600
BOTTOM_CAPTION = 760
BOTTOM_CARD = 560

# 글꼴에 없는 글자(㎡ 등)를 채우는 마지막 대체 글꼴
_LAST_RESORT_FONTS = (
    "C:/Windows/Fonts/NotoSansKR-VF.ttf",
    "C:/Windows/Fonts/seguisym.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arialuni.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
_METRIC_SIZE = 1000
_PIL_LOCK = threading.RLock()


# ---------------------------------------------------------------- 글꼴


class Face:
    """글꼴 파일 하나. 글자 폭·세로 치수는 1000px 크기에서 한 번 재서 em 단위로 쓴다 (힌팅 때문에 줄어드는 정수 폭을 피한다)."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._metric = ImageFont.truetype(path, _METRIC_SIZE)
        asc, desc = self._metric.getmetrics()
        self.ascent = asc / _METRIC_SIZE
        self.descent = desc / _METRIC_SIZE
        self._adv: dict[str, float] = {}
        self._has: dict[str, bool] = {}
        self._sizes: dict[int, ImageFont.FreeTypeFont] = {}
        self._notdef: tuple[tuple[int, int], bytes] | None = None

    def advance(self, ch: str) -> float:
        v = self._adv.get(ch)
        if v is None:
            v = self._adv[ch] = self._metric.getlength(ch) / _METRIC_SIZE
        return v

    def covers(self, ch: str) -> bool:
        """글꼴에 이 글자의 모양이 있는가 (없으면 .notdef 네모가 그려진다)"""
        v = self._has.get(ch)
        if v is None:
            if ch.isspace():
                v = True
            else:
                if self._notdef is None:
                    m = self._metric.getmask("\U0010fffe")
                    self._notdef = (m.size, bytes(m))
                m = self._metric.getmask(ch)
                v = (m.size, bytes(m)) != self._notdef
            self._has[ch] = v
        return v

    def pil(self, size: int) -> ImageFont.FreeTypeFont:
        f = self._sizes.get(size)
        if f is None:
            f = self._sizes[size] = ImageFont.truetype(self.path, size)
        return f


@lru_cache(maxsize=64)
def _face(path: str) -> Face:
    return Face(path)


def _first_existing(paths: Sequence[str | Path]) -> str | None:
    for p in paths:
        if os.path.isfile(p):
            return str(p)
    return None


@lru_cache(maxsize=32)
def font_faces(font_id: str, bold: bool, assets: str) -> tuple[Face, ...]:
    """CSS font-family 순서와 같다: 선택한 글꼴 파일 → 시스템 한글 폰트 → 마지막 대체.
    글꼴이 400·700 두 굵기뿐이라 600 이상은 굵은 글꼴, 그 밖에는 보통 글꼴을 쓴다.
    """
    paths: list[str] = []
    opt = font_option(font_id)
    for ff in opt.files:
        if (ff.weight >= 600) == bold:
            p = _first_existing([Path(assets) / ff.file])
            if p:
                paths.append(p)
    sys_path = _first_existing(SYSTEM_FONT_CANDIDATES[700 if bold else 400])
    if sys_path:
        paths.append(sys_path)
    paths.extend(p for p in _LAST_RESORT_FONTS if os.path.isfile(p))
    if not paths:
        raise RuntimeError("영상에 쓸 한글 글꼴을 찾지 못했습니다 (public/fonts 또는 시스템 글꼴)")
    seen: list[str] = []
    for p in paths:
        if p not in seen:
            seen.append(p)
    return tuple(_face(p) for p in seen)


def available_fonts(assets: str | Path | None = None) -> list[str]:
    """(진단용) 실제로 열리는 글꼴 파일 경로 목록"""
    a = str(assets or asset_dir())
    return [f.path for o in FONT_OPTIONS for f in font_faces(o.id, False, a)]


# ---------------------------------------------------------------- 조판


@dataclass(frozen=True)
class Shadow:
    dx: float
    dy: float
    blur: float
    color: RGBA


@dataclass(frozen=True)
class TextStyle:
    size: float
    bold: bool = False
    color: RGBA = WHITE
    # 글자 크기의 배수. None 이면 글꼴의 기본 줄 높이(normal)
    line_height: float | None = None
    wrap: Wrap = "normal"
    shadows: tuple[Shadow, ...] = ()


@dataclass(frozen=True)
class Line:
    # (글자, 글꼴 번호, 줄 시작 기준 x)
    glyphs: tuple[tuple[str, int, float], ...]
    width: float


@dataclass(frozen=True)
class Block:
    lines: tuple[Line, ...]
    line_h: float
    # 줄 상단에서 baseline 까지
    baseline: float
    size: float
    faces: tuple[Face, ...]

    @property
    def height(self) -> float:
        return self.line_h * len(self.lines)

    @property
    def max_width(self) -> float:
        return max((ln.width for ln in self.lines), default=0.0)


_OPEN = set("([{<“‘「『《〈（［｛")
_NO_BREAK_BEFORE = set(")]}>,.!?:;%、。，．！？：；）］｝」』》〉”’·…~‰")


def _is_wide(ch: str) -> bool:
    o = ord(ch)
    return (
        0x1100 <= o <= 0x11FF
        or 0x2E80 <= o <= 0x303F
        or 0x3040 <= o <= 0x33FF
        or 0x3400 <= o <= 0x4DBF
        or 0x4E00 <= o <= 0x9FFF
        or 0xA960 <= o <= 0xA97F
        or 0xAC00 <= o <= 0xD7FF
        or 0xF900 <= o <= 0xFAFF
        or 0xFF00 <= o <= 0xFFEF
    )


def _break_allowed(a: str, b: str, wrap: Wrap, before: str = "") -> bool:
    """공백이 아닌 두 글자 a|b 사이에서 줄을 바꿀 수 있는가 (브라우저의 UAX #14 규칙을 간추린 것). before 는 a 앞의 글자"""
    if wrap == "words" or wrap == "nowrap":
        return False
    if a == "-":
        # Blink: 숫자 앞의 '-' 는 음수 부호일 수 있어 막지만, 'ABCD-1234'·'2026-12' 처럼 영숫자 뒤의 하이픈은 끊을 수 있다
        return before.isalnum() if b.isdigit() else b not in "-/"
    if a == "/" and not b.isdigit() and b != "/":
        return True
    if wrap == "keep-all":
        return False
    if b in _NO_BREAK_BEFORE or a in _OPEN:
        return False
    return _is_wide(a) or _is_wide(b)


def _chunks(text: str, wrap: Wrap) -> list[tuple[str, bool]]:
    """줄을 바꿀 수 있는 가장 작은 덩어리와 ‘뒤에 공백이 있는가’"""
    words = text.split()
    out: list[tuple[str, bool]] = []
    for wi, word in enumerate(words):
        start = 0
        for i in range(1, len(word)):
            if _break_allowed(word[i - 1], word[i], wrap, word[i - 2] if i >= 2 else ""):
                out.append((word[start:i], False))
                start = i
        out.append((word[start:], wi < len(words) - 1))
    return out


def _pick(faces: tuple[Face, ...], ch: str) -> int:
    for i, f in enumerate(faces):
        if f.covers(ch):
            return i
    return 0


def _glyph_width(faces: tuple[Face, ...], ch: str, size: float) -> tuple[int, float]:
    i = _pick(faces, ch)
    return i, faces[i].advance(ch) * size


def _run(faces: tuple[Face, ...], s: str, size: float) -> tuple[list[tuple[str, int, float]], float]:
    out: list[tuple[str, int, float]] = []
    x = 0.0
    for ch in s:
        i, w = _glyph_width(faces, ch, size)
        out.append((ch, i, x))
        x += w
    return out, x


def line_metrics(faces: tuple[Face, ...], size: float, line_height: float | None) -> tuple[float, float]:
    """(줄 높이, 줄 상단→baseline). 브라우저처럼 ascent·descent 를 각각 반올림하고, 위쪽 여백은 내림한다."""
    asc = round(faces[0].ascent * size)
    desc = round(faces[0].descent * size)
    if line_height is None:
        return float(asc + desc), float(asc)
    lh = line_height * size
    return lh, asc + math.floor((lh - (asc + desc)) / 2)


@lru_cache(maxsize=1024)
def _measure(
    text: str,
    size: float,
    bold: bool,
    line_height: float | None,
    wrap: Wrap,
    width: float | None,
    font_id: str,
    assets: str,
    strut: float | None,
) -> Block:
    faces = font_faces(font_id, bold, assets)
    # 줄 높이·baseline 은 줄을 감싼 블록의 글자 크기(strut)를 따른다 (본문 38px 안의 34px 글씨 등)
    line_h, base = line_metrics(faces, strut or size, line_height)
    space_w = faces[0].advance(" ") * size
    if wrap == "nowrap" or width is None:
        glyphs, w = _run(faces, " ".join(text.split()), size)
        return Block((Line(tuple(glyphs), w),), line_h, base, size, faces)
    lines: list[Line] = []
    cur: list[tuple[str, int, float]] = []
    cur_w = 0.0
    pending = 0.0
    for chunk, space_after in _chunks(text, wrap):
        glyphs, w = _run(faces, chunk, size)
        if cur and cur_w + pending + w > width + 0.01:
            lines.append(Line(tuple(cur), cur_w))
            cur, cur_w, pending = [], 0.0, 0.0
        x0 = cur_w + pending
        cur.extend((ch, fi, x0 + gx) for ch, fi, gx in glyphs)
        cur_w = x0 + w
        pending = space_w if space_after else 0.0
    lines.append(Line(tuple(cur), cur_w))
    return Block(tuple(lines), line_h, base, size, faces)


def layout_text(
    text: str,
    size: float,
    *,
    bold: bool = False,
    line_height: float | None = None,
    wrap: Wrap = "normal",
    width: float | None = None,
    font_id: str = "binggrae",
    assets: str | Path | None = None,
) -> Block:
    """글씨 한 덩어리를 줄 바꿈·줄 높이까지 조판한다 (그리지는 않는다). 렌더와 같은 조판기라 줄 수·폭을 미리 알아볼 때 쓴다."""
    return _measure(text, size, bold, line_height, wrap, width, font_id, str(assets or asset_dir()), None)


# ---------------------------------------------------------------- 그리기 바탕


def _rgb(c: RGBA) -> tuple[int, int, int]:
    return c[0], c[1], c[2]


class Canvas:
    """straight-alpha RGBA(uint8) 한 장. 도형·글씨를 ‘over’ 로 합성한다."""

    def __init__(self, px: U8 | None = None) -> None:
        self.px: U8 = px if px is not None else np.zeros((H, W, 4), np.uint8)
        self.h, self.w = self.px.shape[:2]

    def fill_opaque(self, rgb: U8) -> None:
        self.px[..., :3] = rgb
        self.px[..., 3] = 255

    def over(self, x: int, y: int, a: F32, rgb: tuple[int, int, int] | F32, opacity: float = 1.0) -> None:
        """a: (h, w) 0..1 ????, rgb: ?? ?? (h, w, 3) ?. ?? ?? ????, ??? ???? ???? ????."""
        h, w = a.shape
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        sa = a[y0 - y : y1 - y, x0 - x : x1 - x] * np.float32(opacity)
        rows = np.flatnonzero(sa.any(axis=1))
        if rows.size == 0:
            return
        cols = np.flatnonzero(sa.any(axis=0))
        r0, r1, c0, c1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
        sa = sa[r0:r1, c0:c1]
        src = np.asarray(rgb, np.float32) if not isinstance(rgb, np.ndarray) else rgb[y0 - y + r0 : y0 - y + r1, x0 - x + c0 : x0 - x + c1]
        dst = self.px[y0 + r0 : y0 + r1, x0 + c0 : x0 + c1]
        dalpha = dst[..., 3]
        if dalpha.min() == 255:
            d = dst[..., :3].astype(np.float32)
            dst[..., :3] = np.rint(d + (src - d) * sa[..., None]).astype(np.uint8)
        elif dalpha.max() == 0:
            dst[..., :3] = np.rint(src).astype(np.uint8)
            dst[..., 3] = np.rint(sa * 255.0).astype(np.uint8)
        else:
            da = dalpha.astype(np.float32) / 255.0
            oa = sa + da * (1.0 - sa)
            num = src * sa[..., None] + dst[..., :3].astype(np.float32) * (da * (1.0 - sa))[..., None]
            dst[..., :3] = np.clip(np.rint(num / np.maximum(oa, 1e-6)[..., None]), 0, 255).astype(np.uint8)
            dst[..., 3] = np.clip(np.rint(oa * 255.0), 0, 255).astype(np.uint8)

    def rect(self, x0: float, y0: float, x1: float, y1: float, color: RGBA, radius: float = 0, opacity: float = 1.0) -> None:
        """브라우저처럼 가장자리를 정수 픽셀에 맞춘 (둥근) 사각형"""
        ix0, iy0, ix1, iy1 = round(x0), round(y0), round(x1), round(y1)
        w, h = ix1 - ix0, iy1 - iy0
        if w <= 0 or h <= 0:
            return
        if radius <= 0:
            a = np.full((h, w), color[3], np.float32)
        else:
            a = _round_rect_mask(w, h, radius)
            a *= np.float32(color[3])
        self.over(ix0, iy0, a, _rgb(color), opacity)

    def text(
        self,
        block: Block,
        x: float,
        y: float,
        color: RGBA,
        *,
        box_w: float = 0.0,
        align: Align = "left",
        shadows: tuple[Shadow, ...] = (),
        opacity: float = 1.0,
    ) -> None:
        """block 을 (x, y) 에 놓는다. 가운데 정렬이면 폭 box_w 안에서 각 줄을 가운데에 둔다."""
        shadow_m = max((math.ceil(s.blur * 1.5) + abs(s.dx) + abs(s.dy) for s in shadows), default=0)
        got = text_mask(block, x, y, box_w, align, math.ceil(shadow_m))
        if got is None:
            return
        left, top, mask = got
        for s in reversed(shadows):
            sm = cv2.GaussianBlur(mask, (0, 0), sigmaX=s.blur / 2) if s.blur > 0 else mask
            self.over(left + round(s.dx), top + round(s.dy), sm * np.float32(s.color[3]), _rgb(s.color), opacity)
        self.over(left, top, np.power(mask, TEXT_COVERAGE_GAMMA) * np.float32(color[3]), _rgb(color), opacity)


def text_mask(block: Block, x: float, y: float, box_w: float, align: Align, pad: int) -> tuple[int, int, F32] | None:
    """글씨의 안티앨리어싱 된 불투명도 (0..1). (왼쪽, 위쪽, 배열) 을 돌려준다. pad 는 그림자 번짐을 위한 여유 픽셀."""
    if not any(ln.glyphs for ln in block.lines):
        return None
    size = block.size
    starts = [x + ((box_w - ln.width) / 2 if align == "center" else 0.0) for ln in block.lines]
    m = math.ceil(size * 0.3) + pad + 2
    left = math.floor(min(starts)) - m
    right = math.ceil(max(s + ln.width for s, ln in zip(starts, block.lines, strict=True))) + m
    top = math.floor(y) - m
    bottom = math.ceil(y + block.height) + m
    w, h = right - left, bottom - top
    img = Image.new("L", (w * TEXT_SS, h * TEXT_SS), 0)
    draw = ImageDraw.Draw(img)
    fonts = [f.pil(round(size * TEXT_SS)) for f in block.faces]
    with _PIL_LOCK:
        for li, ln in enumerate(block.lines):
            # 브라우저처럼 baseline 은 정수 픽셀, 가로는 소수 위치
            base = math.floor(y + li * block.line_h + block.baseline + 0.5)
            for ch, fi, gx in ln.glyphs:
                if ch != " ":
                    draw.text(((starts[li] + gx - left) * TEXT_SS, (base - top) * TEXT_SS), ch, font=fonts[fi], fill=255, anchor="ls")
    return left, top, cv2.resize(np.asarray(img), (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0


def _round_rect_mask(w: int, h: int, radius: float) -> F32:
    r = min(radius, w / 2, h / 2)
    img = Image.new("L", (w * SHAPE_SS, h * SHAPE_SS), 0)
    ImageDraw.Draw(img).rounded_rectangle((0, 0, w * SHAPE_SS - 1, h * SHAPE_SS - 1), radius=r * SHAPE_SS, fill=255)
    return cv2.resize(np.asarray(img), (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0


# ---------------------------------------------------------------- 장면별 그림


def _clamp01(v: float) -> float:
    return min(1.0, max(0.0, v))


def _ramp(f: float, a: float, b: float) -> float:
    return _clamp01((f - a) / (b - a))


class OverlayPainter:
    """프로젝트 하나의 정지 화면을 그린다. still(장면 번호, 장면 시작 기준 프레임) 은 (1920, 1080, 4) straight-alpha RGBA 를 돌려준다.
    워터마크가 있으면 정지 화면마다 맨 위에 합쳐 둔다 (‘over’ 합성은 결합법칙이 성립해 프레임마다 따로 얹은 것과 같다).
    """

    def __init__(
        self, project: Project, scenes: Sequence[TimedScene], watermark: str | None = None, assets: str | Path | None = None
    ) -> None:
        self.project = project
        self.scenes = scenes
        self.watermark = watermark
        self.assets = str(Path(assets) if assets else asset_dir())
        self.font_id = font_option(project.videoFont).id
        self._wm: list[tuple[int, int, F32, tuple[int, int, int], float]] | None = None

    # -- 조판 도우미
    def _block(self, text: str, st: TextStyle, width: float | None, strut: float | None = None) -> Block:
        return _measure(text, st.size, st.bold, st.line_height, st.wrap, width, self.font_id, self.assets, strut)

    def is_opaque(self, scene_index: int) -> bool:
        return self.scenes[scene_index].type not in ("intro", "photo")

    def still(self, scene_index: int, f: int) -> U8:
        s = self.scenes[scene_index]
        c = Canvas()
        if s.type == "intro":
            c.px[:] = _photo_gradient_layer()
            self._intro(c, s)
        elif s.type == "photo":
            c.px[:] = _photo_gradient_layer()
            self._photo(c, s)
        else:
            c.fill_opaque(_card_background())
            if s.type == "conditions" or s.type == "details":
                title = "거래 조건" if s.type == "conditions" else "매물 상세"
                self._card(c, title, f"{s.part}/{s.parts}" if s.parts > 1 else None, self._rows(s.rows, f))
            elif s.type == "compare":
                self._card(c, s.card.title, None, self._compare(s.card))
            else:
                self._card(c, "중개사무소 · 문의", None, self._rows(s.rows, f))
        self._draw_watermark(c)
        return c.px

    # -- 사진 장면
    def _chip(
        self,
        c: Canvas,
        text: str,
        size: float,
        x: float,
        y: float,
        *,
        bg: RGBA = (11, 18, 32, 0.82),
        color: RGBA = WHITE,
        right: float | None = None,
    ) -> float:
        """안쪽 여백 14px 30px, 모서리 18px 의 알약 모양. right 를 주면 그 x 에 오른쪽 끝을 맞춘다. 높이를 돌려준다."""
        st = TextStyle(size, True, color, 1.2, "nowrap")
        blk = self._block(text, st, None)
        w = blk.max_width + 60
        x0 = x if right is None else right - w
        h = blk.height + 28
        c.rect(x0, y, x0 + w, y + h, bg, 18)
        c.text(blk, x0 + 30, y + 14, color)
        return h

    def _footer(self, c: Canvas) -> None:
        o = self.project.office
        shadows = (Shadow(0, 2, 14, (0, 0, 0, 0.95)), Shadow(0, 0, 4, (0, 0, 0, 0.9)))
        width = W - SAFE_LEFT - SAFE_RIGHT
        name_st = TextStyle(38, True, WHITE, 1.35, "normal", shadows)
        sub_st = TextStyle(34, True, (214, 222, 239, 1.0), 1.35, "normal", shadows)
        name = self._block(o.name, name_st, width)
        sub = self._block(f"등록번호 {o.registrationNumber} · 개업공인중개사 {o.brokerName}", sub_st, width, strut=38)
        name_lines = name.lines if o.name.strip() else ()
        total = (len(name_lines) + len(sub.lines)) * name.line_h
        top = H - BOTTOM_FOOTER - 18 - total
        if name_lines:
            c.text(name, SAFE_LEFT, top, WHITE, shadows=shadows)
        c.text(sub, SAFE_LEFT, top + len(name_lines) * name.line_h, sub_st.color, shadows=shadows)

    def _intro(self, c: Canvas, s: TimedScene) -> None:
        assert s.type == "intro"
        width = W - SAFE_LEFT - SAFE_RIGHT
        y = 300.0
        y += self._chip(c, property_short_label(self.project.listing.propertyType), 44, SAFE_LEFT, y, bg=ACCENT, color=(26, 26, 26, 1.0))
        shadow = (Shadow(0, 4, 24, (0, 0, 0, 0.9)),)
        y += 24
        head = self._block(s.headline, TextStyle(92, True, WHITE, 1.15, "normal", shadow), width)
        c.text(head, SAFE_LEFT, y, WHITE, shadows=shadow)
        y += head.height + 14
        sub = self._block(s.subline, TextStyle(64, True, WHITE, None, "normal", shadow), width)
        c.text(sub, SAFE_LEFT, y, WHITE, shadows=shadow)
        self._footer(c)

    def _photo(self, c: Canvas, s: TimedScene) -> None:
        assert s.type == "photo"
        self._chip(c, s.photo.spaceLabel, 60, SAFE_LEFT, SAFE_TOP)
        self._chip(c, f"{s.index} / {s.total}", 40, 0, SAFE_TOP + 8, right=W - (SAFE_RIGHT - 40))
        if s.photo.caption:
            # 배지 배경 없이 글씨만, 가운데 정렬
            shadows = (Shadow(0, 3, 16, (0, 0, 0, 0.95)), Shadow(0, 0, 6, (0, 0, 0, 0.9)))
            st = TextStyle(62, True, WHITE, 1.35, "keep-all", shadows)
            width = W - 280
            blk = self._block(s.photo.caption, st, width)
            c.text(blk, 140, H - BOTTOM_CAPTION - blk.height, WHITE, box_w=width, align="center", shadows=shadows)
        self._footer(c)

    # -- 카드: 제목 줄 + 본문을 안전 영역 안에서 세로 가운데에 놓는다. 본문은 (높이, 그리기 함수) 로 먼저 조판한다
    def _card(self, c: Canvas, title: str, sub: str | None, body: tuple[float, Painter]) -> None:
        width = W - SAFE_LEFT - SAFE_RIGHT
        area_h = H - SAFE_TOP - BOTTOM_CARD
        sub_blk = self._block(sub, TextStyle(40, False, MUTED), None) if sub else None
        title_w = width - (sub_blk.max_width + 24 if sub_blk else 0)
        t_blk = self._block(title, TextStyle(68, True, ACCENT), max(1.0, title_w))
        body_h, paint = body
        top = SAFE_TOP + (area_h - (t_blk.height + 44 + body_h)) / 2
        c.text(t_blk, SAFE_LEFT, top, ACCENT)
        if sub_blk:
            # 두 글씨의 baseline 을 맞춘다 (flex align-items: baseline)
            c.text(sub_blk, SAFE_LEFT + t_blk.max_width + 24, top + t_blk.baseline - sub_blk.baseline, MUTED)
        paint(c, top + t_blk.height + 44)

    def _rows(self, rows: Sequence[tuple[str, str]], f: int) -> tuple[float, Painter]:
        """라벨 + 값 행. 행은 번호 순서대로 10프레임에 걸쳐 나타난다 (불투명도)."""
        width = W - SAFE_LEFT - SAFE_RIGHT
        laid = []
        total = 0.0
        for i, (label, value) in enumerate(rows):
            opacity = _ramp(f, 10 + i * 6, 20 + i * 6)
            main, *rest = value.split("\n")
            lab = self._block(label, TextStyle(38, True, MUTED), width)
            val = self._block(main, TextStyle(60, True, WARN if label == "표시 사항" else WHITE, 1.25, "words"), width)
            subs = [self._block(r, TextStyle(38, False, MUTED, 1.4, "keep-all"), width) for r in rest]
            h = lab.height + val.height + sum(6 + b.height for b in subs) + 26 + 2
            laid.append((opacity, lab, val, subs, h, WARN if label == "표시 사항" else WHITE))
            total += h + 34

        def paint(c: Canvas, y0: float) -> None:
            y = y0
            for opacity, lab, val, subs, h, vcolor in laid:
                if opacity > 0:
                    c.text(lab, SAFE_LEFT, y, MUTED, opacity=opacity)
                    c.text(val, SAFE_LEFT, y + lab.height, vcolor, opacity=opacity)
                    yy = y + lab.height + val.height
                    for b in subs:
                        yy += 6
                        c.text(b, SAFE_LEFT, yy, MUTED, opacity=opacity)
                        yy += b.height
                    by = y + h - 2
                    c.rect(SAFE_LEFT, by, SAFE_LEFT + width, by + 2, (255, 255, 255, 0.12), opacity=opacity)
                y += h + 34

        return total, paint

    def _compare(self, card) -> tuple[float, Painter]:
        width = W - SAFE_LEFT - SAFE_RIGHT
        inner = width - 68
        small = TextStyle(36, False, MUTED, 1.4, "keep-all")
        items: list[tuple[str, float, float, Callable[[Canvas, float], None]]] = []  # (종류, 위 여백, 높이, 그리기)
        total = 0.0

        def box(color: RGBA, parts: list[tuple[float, Block, RGBA]], top_margin: float) -> None:
            nonlocal total
            h = 52 + sum(m + b.height for m, b, _ in parts)
            total += top_margin + h

            def paint(c: Canvas, y: float) -> None:
                c.rect(SAFE_LEFT, y, SAFE_LEFT + width, y + h, color, 24)
                yy = y + 26
                for m, b, col in parts:
                    yy += m
                    c.text(b, SAFE_LEFT + 34, yy, col)
                    yy += b.height

            items.append(("box", top_margin, h, paint))

        box(
            (255, 255, 255, 0.08),
            [
                (0, self._block(card.subjectLabel, TextStyle(40, True, ACCENT), inner), ACCENT),
                (0, self._block(card.subjectValue, TextStyle(68, True, WHITE, 1.2), inner), WHITE),
            ],
            0,
        )
        kind_label = "유사 매물 호가" if card.kind == "ASKING" else "신고 실거래"
        for g in card.groups:
            parts: list[tuple[float, Block, RGBA]] = [
                (0, self._block(f"{kind_label} · {g.label} · {g.countText}", TextStyle(40, True, ACCENT), inner), ACCENT)
            ]
            if g.lead:
                parts.append((4, self._block(g.lead, TextStyle(38, False, MUTED), inner), MUTED))
            parts.append((0, self._block(g.rangeText, TextStyle(50, True, WHITE, 1.3, "keep-all"), inner), WHITE))
            if g.note:
                parts.append((10, self._block(g.note, small, inner), MUTED))
            box((255, 209, 102, 0.12), parts, 26)
        notes = [f"비교 범위: {card.scopeText}", f"비교 기간: {card.periodText}", card.queryDateText, card.sourceText, card.disclaimer]
        blocks = [self._block(t, small, width) for t in notes]
        # 바깥 여백 22px 과 첫 줄의 위 여백 10px 은 겹쳐서 22px 만 남는다
        total += 22 + sum(b.height for b in blocks) + 10 * (len(blocks) - 1)

        def paint_all(c: Canvas, y0: float) -> None:
            y = y0
            for _, margin, h, paint in items:
                y += margin
                paint(c, y)
                y += h
            y += 22
            for k, b in enumerate(blocks):
                if k:
                    y += 10
                c.text(b, SAFE_LEFT, y, MUTED)
                y += b.height

        return total, paint_all

    # -- 워터마크
    def _watermark_sprites(self) -> list[tuple[int, int, F32, tuple[int, int, int], float]]:
        text = self.watermark or ""
        sprites: list[tuple[int, int, F32, tuple[int, int, int], float]] = []
        # 위쪽 띠: 안쪽 여백 20px, 글씨 52px
        band = self._block(text, TextStyle(52, True, WHITE, None, "nowrap"), None)
        band_h = band.height + 40
        bh = round(band_h)
        sprites.append((0, 0, np.full((bh, W), 0.92, np.float32), (200, 30, 30), 1.0))
        got = text_mask(band, (W - band.max_width) / 2, 20, 0, "left", 0)
        if got:
            left, top, mask = got
            sprites.append((left, top, mask, (255, 255, 255), 1.0))
        # 대각선 큰 글씨: 화면 가운데 약간 아래에서 -18도 (반시계 방향) 회전
        big = self._block(text, TextStyle(100, True, (255, 60, 60, 0.55), None, "nowrap"), None)
        cy = 0.46 * H + big.height / 2
        got = text_mask(big, (W - big.max_width) / 2, 0.46 * H, 0, "left", 24)
        if got:
            left, top, mask = got
            shadow = cv2.GaussianBlur(mask, (0, 0), sigmaX=6)
            for m, rgb, alpha in ((shadow, (0, 0, 0), 0.6), (mask, (255, 60, 60), 0.55)):
                x, y, rot = _rotate_mask(m, left, top, (W / 2, cy), 18.0)
                sprites.append((x, y, rot * np.float32(alpha), rgb, 1.0))
        return sprites

    def _draw_watermark(self, c: Canvas) -> None:
        if not self.watermark:
            return
        if self._wm is None:
            self._wm = self._watermark_sprites()
        for x, y, a, rgb, opacity in self._wm:
            c.over(x, y, a, rgb, opacity)


def _rotate_mask(mask: F32, left: int, top: int, center: tuple[float, float], angle: float) -> tuple[int, int, F32]:
    """전체 화면 좌표계에서 center 를 기준으로 angle 도(반시계) 회전한 마스크와 그 왼쪽 위 위치"""
    h, w = mask.shape
    r = cv2.getRotationMatrix2D(center, angle, 1.0)
    corners = np.array([[left, top], [left + w, top], [left, top + h], [left + w, top + h]], np.float64)
    moved = corners @ r[:, :2].T + r[:, 2]
    x0, y0 = math.floor(moved[:, 0].min()), math.floor(moved[:, 1].min())
    x1, y1 = math.ceil(moved[:, 0].max()), math.ceil(moved[:, 1].max())
    m = r.copy()
    m[:, 2] = r[:, :2] @ np.array([left, top]) + r[:, 2] - np.array([x0, y0])
    out = cv2.warpAffine(mask, m, (x1 - x0, y1 - y0), flags=cv2.INTER_CUBIC, borderValue=0)
    return x0, y0, np.clip(out, 0, 1)


@lru_cache(maxsize=1)
def _card_background() -> U8:
    t = ((np.arange(H, dtype=np.float32) + 0.5) / H)[:, None]
    col = np.array(BG, np.float32) + (np.array(PANEL, np.float32) - np.array(BG, np.float32)) * t
    return np.ascontiguousarray(np.broadcast_to(np.rint(col).astype(np.uint8)[:, None, :], (H, W, 3)))


@lru_cache(maxsize=1)
def _photo_gradient_layer() -> U8:
    """?? ??? ?(?? 55% ? 0)???(0 ? ?? 78%) ??? ????? (??? ???? ??)"""

    def ramp(h: int, a0: float, a1: float) -> NDArray[np.float32]:
        return a0 + (a1 - a0) * (np.arange(h, dtype=np.float32) + 0.5) / h

    alpha = np.zeros(H, np.float32)
    alpha[:520] = ramp(520, 0.55, 0.0)
    alpha[H - 980 :] = ramp(980, 0.0, 0.78)
    layer = np.zeros((H, W, 4), np.uint8)
    layer[..., 3] = np.rint(alpha * 255.0).astype(np.uint8)[:, None]
    return layer
