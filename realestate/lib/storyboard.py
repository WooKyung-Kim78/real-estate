from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, TypeVar

from .facts import FactRow, condition_rows, detail_rows, office_rows, region_text
from .format import DEAL_LABEL, format_area
from .jsutil import js_to_fixed
from .motion import PhotoMotion, motion_sequence
from .narration import SceneClip, find_clip, scene_narration_text
from .property import area_short
from .schema import Photo, Project

if TYPE_CHECKING:
    from .compare.cards import ComparisonCard

T = TypeVar("T")

FPS = 30
WIDTH = 1080
HEIGHT = 1920
TARGET = 50 * FPS
MIN_TOTAL = 45 * FPS
MAX_TOTAL = 55 * FPS
INTRO = 3 * FPS
INFO = 5 * FPS
COMPARE = 7 * FPS
OFFICE = 5 * FPS
MAX_ROWS_PER_CARD = 5
# 장면이 시작된 뒤 음성이 나오기까지의 여유(프레임)
NARRATION_DELAY = 8


@dataclass(kw_only=True)
class _SceneTiming:
    # TypeScript 의 from (Python 예약어라 from_). 장면 시작 프레임이며 build_storyboard 가 채운다
    from_: int = 0
    duration: int = 0
    narration: SceneClip | None = None


@dataclass(kw_only=True)
class IntroScene(_SceneTiming):
    photo: Photo
    headline: str
    subline: str
    motion: PhotoMotion
    type: Literal["intro"] = field(default="intro", init=False)


@dataclass(kw_only=True)
class PhotoScene(_SceneTiming):
    photo: Photo
    index: int
    total: int
    motion: PhotoMotion
    type: Literal["photo"] = field(default="photo", init=False)


@dataclass(kw_only=True)
class ConditionsScene(_SceneTiming):
    rows: list[FactRow]
    part: int
    parts: int
    type: Literal["conditions"] = field(default="conditions", init=False)


@dataclass(kw_only=True)
class DetailsScene(_SceneTiming):
    rows: list[FactRow]
    part: int
    parts: int
    type: Literal["details"] = field(default="details", init=False)


@dataclass(kw_only=True)
class CompareScene(_SceneTiming):
    card: ComparisonCard
    type: Literal["compare"] = field(default="compare", init=False)


@dataclass(kw_only=True)
class OfficeScene(_SceneTiming):
    rows: list[FactRow]
    type: Literal["office"] = field(default="office", init=False)


Scene = IntroScene | PhotoScene | ConditionsScene | DetailsScene | CompareScene | OfficeScene
# 시간 정보(from_, duration, narration)가 채워진 장면. 같은 클래스를 쓰며 build_storyboard 이전에는 기본값(0, 0, None)이다
TimedScene = Scene


@dataclass
class Storyboard:
    scenes: list[TimedScene]
    totalFrames: int
    seconds: float
    warnings: list[str]


def _chunk(rows: list[T], n: int) -> list[list[T]]:
    parts = max(1, math.ceil(len(rows) / n))
    size = math.ceil(len(rows) / parts)
    return [rows[i * size : (i + 1) * size] for i in range(parts)]


# 정보 카드(overlay._rows)의 한 행 높이를 글자 수로 어림한다. 카드 본문은 안전 영역 안(제목 줄을 뺀 약 960px)에 들어가야 글씨를 줄이지 않고 읽힌다.
_CARD_TEXT_WIDTH = WIDTH - 64 - 130
_CARD_BODY_LIMIT = 1000


def _text_px(text: str, size: float) -> float:
    """기본 글꼴(빙그레) 기준 글자 폭 어림 (한글 약 0.7em, 숫자·영문 약 0.5em)"""
    w = 0.0
    for ch in text:
        if ch == " ":
            w += 0.27
        elif ch in ",.·:/()-":
            w += 0.3
        elif ch.isascii():
            w += 0.5
        else:
            w += 0.72
    return w * size


def _est_lines(text: str, size: float) -> int:
    return max(1, math.ceil(_text_px(text, size) / (_CARD_TEXT_WIDTH * 0.95)))


def _row_cost(row: FactRow) -> int:
    _label, value = row
    main, *rest = value.split("\n")
    sub = sum(6 + _est_lines(r, 38) * 53 for r in rest)
    return 42 + _est_lines(main, 60) * 75 + sub + 28 + 34


def _split_rows(rows: list[FactRow], max_rows: int) -> list[list[FactRow]]:
    """정보 카드 나누기: 카드당 최대 max_rows 행으로 고르게 나누되, 줄이 길어 한 카드에 다 들어가지 않으면 카드 수를 늘린다."""
    parts = _chunk(rows, max_rows)
    n = len(parts)
    while n < len(rows) and any(sum(_row_cost(r) for r in part) - 34 > _CARD_BODY_LIMIT for part in parts):
        n += 1
        size = math.ceil(len(rows) / n)
        parts = [rows[i * size : (i + 1) * size] for i in range(math.ceil(len(rows) / size))]
    return parts


@dataclass
class _Entry:
    scene: Scene
    duration: int
    kind: Literal["fixed", "photo"]


def build_storyboard(project: Project, cards: list[ComparisonCard]) -> Storyboard:
    """영상 구성: 인트로 3초(대표 실사진) → 사용자 지정 순서의 실내 사진 → 거래조건 → 매물 상세
    → 비교 카드(승인된 카드만, 카드당 7초) → 중개사무소·문의.
    정보가 많으면 글씨를 줄이지 않고 카드를 나누거나 길이를 늘린다.
    """
    warnings: list[str] = []
    photos = sorted((p for p in project.photos if p.useInVideo), key=lambda p: p.order)
    listing = project.listing
    entries: list[_Entry] = []
    # 사진마다 랜덤(고정 시드) 모션. 같은 사진 구성이면 항상 같은 결과라 미리보기와 렌더가 일치한다
    motions = motion_sequence([p.photoId for p in photos])

    if photos:
        entries.append(
            _Entry(
                IntroScene(
                    photo=photos[0],
                    headline=region_text(listing) or "소재지 확인 불가",
                    subline=f"{DEAL_LABEL[listing.dealType]} · {area_short(listing.propertyType)} {format_area(listing.exclusiveAreaM2)}",
                    motion=motions[0],
                ),
                INTRO,
                "fixed",
            )
        )
    body = photos[1:] if len(photos) > 1 else []
    for i, photo in enumerate(body):
        entries.append(_Entry(PhotoScene(photo=photo, index=i + 1, total=len(body), motion=motions[i + 1]), 0, "photo"))

    cond = _split_rows(condition_rows(listing), MAX_ROWS_PER_CARD)
    for i, rows in enumerate(cond):
        entries.append(_Entry(ConditionsScene(rows=rows, part=i + 1, parts=len(cond)), INFO, "fixed"))
    det = _chunk(detail_rows(listing), MAX_ROWS_PER_CARD)
    for i, rows in enumerate(det):
        entries.append(_Entry(DetailsScene(rows=rows, part=i + 1, parts=len(det)), INFO, "fixed"))
    for card in cards:
        entries.append(_Entry(CompareScene(card=card), COMPARE, "fixed"))
    entries.append(_Entry(OfficeScene(rows=office_rows(project)), OFFICE, "fixed"))

    def fixed_total() -> int:
        return sum(e.duration for e in entries if e.kind == "fixed")

    photo_entries = [e for e in entries if e.kind == "photo"]
    if photo_entries:

        def fit(lo: int, hi: int) -> int:
            return max(lo, min(hi, math.floor((TARGET - fixed_total()) / len(photo_entries))))

        per = fit(75, 7 * FPS)  # 최소 2.5초
        if fixed_total() + per * len(photo_entries) > MAX_TOTAL:
            per = fit(2 * FPS, 7 * FPS)
        if fixed_total() + per * len(photo_entries) < MIN_TOTAL:
            per = fit(75, 9 * FPS)
        for e in photo_entries:
            e.duration = per

    # 아나운서 음성: 현재 문장·목소리와 일치하는 클립이 있는 장면은 음성이 끝날 때까지(앞뒤 여유 포함) 길이를 늘린다
    if project.audio.narration.enabled:
        missing = 0
        for e in entries:
            text = scene_narration_text(e.scene, project)
            clip = find_clip(project, text)
            if clip:
                e.scene.narration = clip
                e.duration = max(e.duration, math.ceil((clip.seconds + 0.5) * FPS) + NARRATION_DELAY)
            elif text:
                missing += 1
        if missing:
            warnings.append(
                f"아나운서 음성이 없거나 최신이 아닌 장면이 {missing}개 있습니다 (해당 장면은 음성 없이 나옵니다). 음성을 다시 만드세요."
            )
    # 아직 짧으면 정보 카드를 늘려 읽을 시간을 확보
    total = sum(e.duration for e in entries)
    if total < MIN_TOTAL:
        stretch = [e for e in entries if e.kind == "fixed" and e.scene.type != "intro"]
        each = min(3 * FPS, math.ceil((MIN_TOTAL - total) / max(1, len(stretch))))
        for e in stretch:
            e.duration += each
        total = sum(e.duration for e in entries)
    if total < MIN_TOTAL:
        warnings.append(f"영상 길이가 {js_to_fixed(total / FPS, 1)}초로 권장 범위(45~55초)보다 짧습니다. 사진을 더 추가하세요.")
    if total > MAX_TOTAL:
        warnings.append(f"영상 길이가 {js_to_fixed(total / FPS, 1)}초로 권장 범위(45~55초)보다 깁니다. 사진 수나 비교 카드를 줄이세요.")

    start = 0
    timed: list[TimedScene] = []
    for e in entries:
        e.scene.from_ = start
        e.scene.duration = e.duration
        timed.append(e.scene)
        start += e.duration
    return Storyboard(scenes=timed, totalFrames=start, seconds=start / FPS, warnings=warnings)
