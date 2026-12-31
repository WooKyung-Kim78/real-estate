"""사진 장면 모션(켄 번스 효과). 사진마다 확대·축소·좌우·상하·대각 이동 중 하나를 랜덤으로 고른다.

같은 프레임은 항상 같은 화면이어야 하므로 무작위 대신 photoId 기반의 고정된 난수를 쓴다 (미리보기와 MP4 렌더 결과가 같다).
인접한 사진은 같은 모션을 반복하지 않는다.

화면을 항상 꽉 채우도록(object-fit: cover) 배율이 이동 허용량보다 크게 유지된다:
  scale(p) >= 1 + 2 * max(|tx|, |ty|) / 100   (tx, ty 는 화면 크기 대비 %)
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

MotionKind = Literal["zoomIn", "zoomOut", "panLeft", "panRight", "panUp", "panDown", "driftDown", "driftUp"]

MOTION_KINDS: list[MotionKind] = ["zoomIn", "zoomOut", "panLeft", "panRight", "panUp", "panDown", "driftDown", "driftUp"]

Pair = tuple[float, float]

_MASK = 0xFFFFFFFF


@dataclass(frozen=True)
class PhotoMotion:
    kind: MotionKind
    scale: Pair
    # object-position 퍼센트 (0=왼쪽/위, 100=오른쪽/아래). 사진이 화면보다 클 때 보이는 영역을 옮긴다
    posX: Pair
    posY: Pair
    # 화면 크기 대비 % 이동 (배율 여유 안에서만)
    tx: Pair
    ty: Pair


@dataclass(frozen=True)
class MotionState:
    scale: float
    posX: float
    posY: float
    tx: float
    ty: float


def _imul(a: int, b: int) -> int:
    """Math.imul 을 부호 없는 32비트로 (뒤따르는 xor·덧셈·시프트 결과는 부호 처리와 무관하게 같다)"""
    return ((a & _MASK) * (b & _MASK)) & _MASK


def hash_string(s: str) -> int:
    h = 2166136261
    data = s.encode("utf-16-le", errors="surrogatepass")
    for i in range(0, len(data), 2):
        h ^= data[i] | (data[i + 1] << 8)
        h = _imul(h, 16777619)
    return h & _MASK


def mulberry32(seed: int) -> Callable[[], float]:
    state = [seed & _MASK]

    def rnd() -> float:
        state[0] = (state[0] + 0x6D2B79F5) & _MASK
        t = state[0]
        t = _imul(t ^ (t >> 15), t | 1)
        t ^= (t + _imul(t ^ (t >> 7), t | 61)) & _MASK
        return ((t ^ (t >> 14)) & _MASK) / 4294967296

    return rnd


_T = 3  # 이동 % (배율 1.08 이상이면 화면 밖이 드러나지 않는다)


def motion_for(kind: MotionKind, rnd: Callable[[], float]) -> PhotoMotion:
    fx = 40 + rnd() * 20  # 확대·축소의 초점(사진 중심 부근에서 약간 랜덤)
    fy = 40 + rnd() * 20
    hi = 1.14 + rnd() * 0.06  # 1.14~1.20
    t = _T
    if kind == "zoomIn":
        return PhotoMotion(kind, (1.02, hi), (fx, fx), (fy, fy), (0, 0), (0, 0))
    if kind == "zoomOut":
        return PhotoMotion(kind, (hi, 1.02), (fx, fx), (fy, fy), (0, 0), (0, 0))
    if kind == "panRight":  # 시점이 오른쪽으로: 내용은 왼쪽으로 흐른다
        return PhotoMotion(kind, (1.08, 1.14), (15, 85), (fy, fy), (t, -t), (0, 0))
    if kind == "panLeft":
        return PhotoMotion(kind, (1.08, 1.14), (85, 15), (fy, fy), (-t, t), (0, 0))
    if kind == "panDown":
        return PhotoMotion(kind, (1.08, 1.14), (fx, fx), (15, 85), (0, 0), (t, -t))
    if kind == "panUp":
        return PhotoMotion(kind, (1.08, 1.14), (fx, fx), (85, 15), (0, 0), (-t, t))
    if kind == "driftDown":  # 대각선 이동 + 확대
        return PhotoMotion(kind, (1.08, 1.18), (30, 70), (25, 75), (t, -t), (t, -t))
    return PhotoMotion(kind, (1.18, 1.08), (70, 30), (75, 25), (-t, t), (-t, t))


def motion_sequence(photo_ids: list[str]) -> list[PhotoMotion]:
    """사진 ID 순서대로 모션을 정한다. 같은 사진 구성이면 항상 같은 결과이며 인접 모션은 반복되지 않는다."""
    out: list[PhotoMotion] = []
    prev: MotionKind | None = None
    for i, pid in enumerate(photo_ids):
        rnd = mulberry32(hash_string(f"{pid}#{i}"))
        candidates = [k for k in MOTION_KINDS if k != prev]
        kind = candidates[math.floor(rnd() * len(candidates))]
        out.append(motion_for(kind, rnd))
        prev = kind
    return out


def _ease(p: float) -> float:
    """easeInOutSine"""
    return 0.5 - 0.5 * math.cos(math.pi * min(1, max(0, p)))


def _lerp(a: Pair, p: float) -> float:
    return a[0] + (a[1] - a[0]) * _ease(p)


def motion_at(m: PhotoMotion, p: float) -> MotionState:
    return MotionState(_lerp(m.scale, p), _lerp(m.posX, p), _lerp(m.posY, p), _lerp(m.tx, p), _lerp(m.ty, p))
