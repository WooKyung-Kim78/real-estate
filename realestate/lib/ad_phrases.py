"""자동 생성·사용자 입력 문구 검사. 우위·확정 표현, 중개보조원 표시, 미확인 사실 문구를 걸러낸다."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .jsutil import js_regex

ClaimKind = Literal["IMMEDIATE_MOVE_IN", "WALK_TIME", "OPTIONS"]


@dataclass(frozen=True)
class PhraseHit:
    code: Literal["SUPERIORITY_CLAIM", "ASSISTANT_INFO", "UNVERIFIED_CLAIM"]
    match: str
    claim: ClaimKind | None = None


_SUPERIORITY = js_regex(
    r"(주변\s*)?최저가|최저\s*가격|시세\s*(보다|대비|이하)\s*(많이\s*)?(저렴|싸|낮)|저렴한\s*(가격|매물)|급매(물)?(\s*확정)?|급처분?|초급|확정\s*(수익|급매)|저평가|무조건|반드시|100\s*%|역대급|최고의?\s*(가격|조건|매물)|전국\s*1위|가장\s*(싼|저렴)"
)
_ASSISTANT = js_regex(r"중개\s*보조원|보조원|실장|팀장|부장|상담\s*실장|직원\s*(연락|전화)")
_UNVERIFIED: list[tuple[re.Pattern[str], ClaimKind]] = [
    (js_regex(r"즉시\s*입주|바로\s*입주|공실"), "IMMEDIATE_MOVE_IN"),
    (js_regex(r"도보\s*\d+\s*분|역\s*도보|초?역세권|역\s*인접"), "WALK_TIME"),
    (js_regex(r"풀\s*옵션|옵션\s*(포함|완비)|빌트인\s*가전"), "OPTIONS"),
]


def scan_ad_text(text: str, verified: Sequence[str] | None = None) -> list[PhraseHit]:
    verified = verified or []
    hits: list[PhraseHit] = []
    hits.extend(PhraseHit("SUPERIORITY_CLAIM", m[0]) for m in _SUPERIORITY.finditer(text))
    hits.extend(PhraseHit("ASSISTANT_INFO", m[0]) for m in _ASSISTANT.finditer(text))
    for pattern, claim in _UNVERIFIED:
        for m in pattern.finditer(text):
            if claim not in verified:
                hits.append(PhraseHit("UNVERIFIED_CLAIM", m[0], claim))
    return hits
