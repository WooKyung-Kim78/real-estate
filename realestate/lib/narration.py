"""아나운서 음성 낭독문.

화면에 나오는 사실(거래 조건·매물 상세·승인된 비교 카드·사진 자막·중개사무소)만 읽고, 새로운 문구(우위·확정 표현 등)를 만들지 않는다.
장면마다 한 문단이며, 문장이 바뀌면 해시가 달라져 이전에 만든 음성 클립은 쓰이지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .hash import hash_of
from .jsutil import js_number_text, js_regex, js_trim
from .property import property_short_label
from .schema import Project

if TYPE_CHECKING:
    from .storyboard import Scene

_DATE = js_regex(r"(\d{4})-(\d{2})-(\d{2})")
_THOUSANDS = js_regex(r"(\d),(?=\d{3})")
_TILDE = js_regex(r"\s*~\s*")
_DOT = js_regex(r"\s*[·•]\s*")
_SLASH = js_regex(r"\s*/\s*")
_NEWLINES = js_regex(r"\n+")
_QUOTES = js_regex(r"[“”\"’‘]")
_SPACES = js_regex(r"\s+")
_DOUBLE_PERIOD = js_regex(r"\.\s*\.")
_TRAILING = js_regex(r"[.,\s]+\Z")
_PAREN = js_regex(r"\s*\([^)]*\)")
_ROOMS = js_regex(r"^\s*(\S+)\s*/\s*(\S+)\s*\Z")


def speakable(s: str) -> str:
    """음성 합성기가 읽기 좋게 기호·단위를 풀어 쓴다"""
    s = _DATE.sub(lambda m: f"{m[1]}년 {js_number_text(m[2])}월 {js_number_text(m[3])}일", s)
    s = s.replace("㎡", "제곱미터").replace("±", "플러스 마이너스 ")
    s = _THOUSANDS.sub(r"\1", s)
    s = _TILDE.sub(" 에서 ", s)
    s = _DOT.sub(", ", s)
    s = _SLASH.sub(", ", s)
    s = _NEWLINES.sub(". ", s)
    s = _QUOTES.sub("", s)
    s = _SPACES.sub(" ", s)
    s = _DOUBLE_PERIOD.sub(".", s)
    return js_trim(s)


def _sentence(s: str) -> str:
    t = _TRAILING.sub("", speakable(s), count=1)
    return f"{t}." if t else ""


def _first_line(v: str) -> str:
    return v.split("\n")[0]


def _no_paren(s: str) -> str:
    """낭독에서는 괄호 보충 설명을 뺀다 (화면에는 그대로 나온다). 예: ‘월 150000원 (정액)’ → ‘월 150000원’"""
    return _PAREN.sub("", s)


# 화면 카드에 이미 크게 보이는 긴 항목은 읽지 않는다 (소재지는 인트로에서 읽고, 사용승인일 등은 화면으로 확인)
_SKIP_LABELS = {"소재지", "사용승인일", "거래 형태"}


def scene_narration_text(scene: Scene, project: Project) -> str:
    """장면 하나의 낭독문. 읽을 내용이 없으면 빈 문자열.

    합성음은 문장 사이 쉼이 길어 영상이 늘어지므로, 장면마다 한두 문장으로 짧게 잇는다.
    """
    t = scene.type
    if t == "intro":
        return _sentence(f"{property_short_label(project.listing.propertyType)} {scene.headline} {scene.subline}")
    if t == "photo":
        label = "" if scene.photo.spaceLabel == "기타 실내" else scene.photo.spaceLabel
        return _sentence(" ".join(x for x in (label, scene.photo.caption) if x)) or _sentence("실내")
    if t in ("conditions", "details"):
        rows = [
            _ROOMS.sub(r"방 \1, 욕실 \2", v, count=1) if k == "방 / 욕실" else f"{k} {_no_paren(_first_line(v))}"
            for k, v in scene.rows
            if k not in _SKIP_LABELS
        ]
        return _sentence(", ".join(rows))
    if t == "compare":
        c = scene.card
        groups = [f"{g.label} {f'{g.lead} ' if g.lead else ''}{g.rangeText}, {g.countText}" for g in c.groups]
        return " ".join(
            [_sentence(c.title), _sentence(f"{c.subjectLabel} {c.subjectValue}"), *[_sentence(g) for g in groups], _sentence(c.disclaimer)]
        ).strip()
    o = project.office
    phone = speakable(o.phone).replace("-", ", ")
    return _sentence(f"문의는 {o.name}{f', 전화 {phone}' if phone else ''}, 개업공인중개사 {o.brokerName}")


def narration_hash(text: str, voice: str) -> str:
    """낭독문 + 목소리로 만든 클립 식별자"""
    return hash_of({"text": text, "voice": voice})


@dataclass(frozen=True)
class SceneClip:
    src: str
    seconds: float


def find_clip(project: Project, text: str) -> SceneClip | None:
    """현재 목소리·낭독문과 일치하는 저장된 클립 (문장이나 목소리가 바뀌었으면 None)"""
    n = project.audio.narration
    if not n.enabled or not n.voice or not text:
        return None
    h = narration_hash(text, n.voice)
    c = next((x for x in n.clips if x.textHash == h), None)
    return SceneClip(c.src, c.seconds) if c else None
