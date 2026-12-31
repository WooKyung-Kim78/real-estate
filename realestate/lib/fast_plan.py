"""빠른 렌더(정지 화면 + 합성 방식)에 필요한 순수 계산.

프레임마다 브라우저로 그리지 않고,
 - 글씨·카드는 장면당 몇 장의 투명 PNG(정지 화면)로 그리고
 - 사진의 확대·이동, 장면 전환(크로스페이드), 소리 섞기는 이미지 처리·FFmpeg 가 처리한다.
미리보기 화면과 같은 모양이 나오도록 아래 식은 CSS(object-fit: cover + transform)와 같은 계산을 한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TypeGuard

from .jsutil import js_number, js_round
from .motion import PhotoMotion, motion_at
from .schema import Project
from .storyboard import FPS, NARRATION_DELAY, IntroScene, PhotoScene, Storyboard, TimedScene

# 장면 전환: 다음 장면이 앞 장면 위로 이 프레임 수 동안 나타난다
OVERLAP = 12
# 마지막 장면의 페이드 아웃 프레임 수
LAST_FADE_OUT = 8
# 사진 원본을 작업 해상도로 줄일 때의 여유 배율. 모션의 최대 확대(1.2)보다 커야 항상 축소만 한다
BASE_HEADROOM = 1.25
# 행 등장 애니메이션을 그리는 프레임 간격 (정지 화면을 몇 프레임마다 새로 그릴지)
ANIM_STEP = 2
# 배경색
BG_RGB = {"r": 11, "g": 18, "b": 32}


def is_photo_scene(s: TimedScene) -> TypeGuard[IntroScene | PhotoScene]:
    return s.type == "intro" or s.type == "photo"


def scene_total(sb: Storyboard, i: int) -> int:
    """장면이 화면에 나오는 프레임 수 (마지막이 아니면 다음 장면과 겹치는 만큼 더 길다)"""
    return sb.scenes[i].duration + (0 if i == len(sb.scenes) - 1 else OVERLAP)


def row_count(s: TimedScene) -> int:
    """행이 순서대로 나타나는 정보 카드. 이 장면만 시간에 따라 정지 화면이 바뀐다"""
    return len(s.rows) if s.type in ("conditions", "details", "office") else 0


def overlay_frames(s: TimedScene) -> list[int]:
    """장면 안에서 그려야 하는 정지 화면의 프레임(장면 시작 기준). 첫 번째는 항상 0 이다."""
    n = row_count(s)
    if not n:
        return [0]
    end = 20 + 6 * (n - 1)  # 마지막 행의 페이드가 끝나는 프레임
    return [*range(0, end, ANIM_STEP), end]


@dataclass(frozen=True)
class StillRef:
    scene: int
    # 장면 시작 기준 프레임
    f: int


def overlay_manifest(sb: Storyboard) -> list[StillRef]:
    """그려야 할 정지 화면 목록. 번호 k 가 곧 정지 화면 컴포지션의 프레임 번호이고, 마지막 다음 번호(k = 목록 길이)는 워터마크다."""
    return [StillRef(scene, f) for scene, s in enumerate(sb.scenes) for f in overlay_frames(s)]


def overlay_index_at(frames: list[int], f: int) -> int:
    """장면 프레임 f 에서 쓸 정지 화면 번호(overlay_frames 의 인덱스). f 이하 중 가장 가까운 것을 쓴다."""
    idx = 0
    for i, v in enumerate(frames):
        if v <= f:
            idx = i
    return idx


@dataclass(frozen=True)
class Layer:
    scene: int
    # 장면 시작 기준 프레임
    f: int
    alpha: float


def _clamp01(v: float) -> float:
    return min(1, max(0, v))


def _ramp(f: float, a: float, b: float) -> float:
    return _clamp01((f - a) / (b - a))


def layers_at(sb: Storyboard, g: int) -> list[Layer]:
    """전체 프레임 g 에서 겹쳐 그릴 장면들(아래→위 순서)과 투명도."""
    out: list[Layer] = []
    for i, s in enumerate(sb.scenes):
        total = scene_total(sb, i)
        f = g - s.from_
        if f < 0 or f >= total:
            continue
        last = i == len(sb.scenes) - 1
        fade_in = 1 if i == 0 else _ramp(f, 0, OVERLAP)
        fade_out = 1 - _ramp(f, total - LAST_FADE_OUT, total) if last else 1
        out.append(Layer(i, f, fade_in * fade_out))
    return out


@dataclass(frozen=True)
class PhotoGeometry:
    # 작업 해상도(원본 × b)에서 출력으로의 배율
    r: float
    # 작업 해상도 (0,0) 이 출력 화면에서 놓이는 위치(px)
    ox: float
    oy: float


@dataclass(frozen=True)
class BaseSize:
    c: float
    b: float
    width: int
    height: int


def base_size(iw: float, ih: float, W: float, H: float) -> BaseSize:
    """작업 해상도로 줄인 사진의 크기. cover 배율 c 에 여유를 곱한 크기다."""
    c = max(W / iw, H / ih)
    b = c * BASE_HEADROOM
    return BaseSize(c, b, max(1, js_round(iw * b)), max(1, js_round(ih * b)))


def photo_geometry(motion: PhotoMotion, p: float, iw: float, ih: float, W: float, H: float) -> PhotoGeometry:
    """CSS 와 같은 계산: object-fit: cover + object-position(posX%, posY%) → transform: translate(tx%, ty%) scale(s) (중심 기준).
      out = s * (left + c*x - W/2) + W/2 + tx*W/100   (y 도 같은 식)
    작업 해상도 좌표 X_b = x*b 로 바꾸면 out = r * X_b + o 꼴이 된다.
    """
    m = motion_at(motion, p)
    c = base_size(iw, ih, W, H).c
    dw = iw * c
    dh = ih * c
    left = ((W - dw) * m.posX) / 100
    top = ((H - dh) * m.posY) / 100
    return PhotoGeometry(
        r=m.scale / BASE_HEADROOM,
        ox=m.scale * (left - W / 2) + W / 2 + (m.tx * W) / 100,
        oy=m.scale * (top - H / 2) + H / 2 + (m.ty * H) / 100,
    )


@dataclass(frozen=True)
class CropWindow:
    left: int
    top: int
    width: int
    height: int
    # 정수 창을 잘라낸 뒤 남는 소수 이동량(출력 px, 0 이하). affine 변환의 입력 이동은 이 값을 r 로 나눈 값이다.
    dx: float
    dy: float


def crop_window(g: PhotoGeometry, W: float, H: float, bw: int, bh: int) -> CropWindow:
    """출력 W×H 를 만들기 위해 작업 해상도 이미지(bw×bh)에서 잘라낼 정수 창. 소수 이동은 affine 으로 처리해 움직임이 부드럽다."""

    def axis(o: float, size: float, full: int) -> tuple[int, int, float]:
        start = min(max(0, math.floor(-o / g.r)), max(0, full - 1))
        end = min(full, math.ceil((size - o) / g.r) + 2)
        return start, max(1, end - start), o + g.r * start

    xs, xl, xd = axis(g.ox, W, bw)
    ys, yl, yd = axis(g.oy, H, bh)
    return CropWindow(xs, ys, xl, yl, xd, yd)


# ---------------------------------------------------------------- 소리


@dataclass(frozen=True)
class AudioMusic:
    file: str
    volume: float


@dataclass(frozen=True)
class AudioClip:
    src: str
    startSec: float


@dataclass(frozen=True)
class AudioPlan:
    seconds: float
    music: AudioMusic | None
    clips: list[AudioClip]


def audio_plan(project: Project, sb: Storyboard) -> AudioPlan:
    """음악·음성 배치: 음성이 있으면 음악은 0.6배, 음성은 장면 시작 NARRATION_DELAY 프레임 뒤."""
    music = project.audio.music
    under_narration = any(s.narration for s in sb.scenes)
    return AudioPlan(
        seconds=sb.totalFrames / FPS,
        music=AudioMusic(music.id, music.volume * 0.6 if under_narration else music.volume) if music.id and music.volume > 0 else None,
        clips=[AudioClip(s.narration.src, (s.from_ + NARRATION_DELAY) / FPS) for s in sb.scenes if s.narration],
    )


def _num(v: float) -> str:
    return js_number(js_round(v * 1000) / 1000)


@dataclass(frozen=True)
class AudioFilter:
    graph: str
    musicInput: bool


def build_audio_filter(plan: AudioPlan, *, loudnorm: bool) -> AudioFilter | None:
    """음악(반복·페이드 인 1초·페이드 아웃 1.5초) + 음성 클립(지연)을 섞는 FFmpeg 필터 그래프.
    입력 번호: 음악, 음성 클립 순서대로 [1:a], [2:a] … (0 번은 영상). 소리가 없으면 None.
    afade·sidechaincompress 대신 volume 식과 adelay/amix 만 쓴다.
    """
    if not plan.music and not plan.clips:
        return None
    T = _num(plan.seconds)
    parts: list[str] = []
    labels: list[str] = []
    input_no = 1
    if plan.music:
        v = _num(plan.music.volume)
        parts.append(
            f"[{input_no}:a]atrim=duration={T},aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume='{v}*min(1,t/1)*min(1,max(0,({T}-t)/1.5))':eval=frame[m]"
        )
        labels.append("[m]")
        input_no += 1
    for i, c in enumerate(plan.clips):
        ms = max(0, js_round(c.startSec * 1000))
        parts.append(f"[{input_no}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={ms}:all=1[n{i}]")
        labels.append(f"[n{i}]")
        input_no += 1
    mix = f"{labels[0]}anull" if len(labels) == 1 else f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0"
    tail = f"atrim=duration={T}" + (",loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000" if loudnorm else "")
    parts.append(f"{mix},{tail}[aout]")
    return AudioFilter(";".join(parts), bool(plan.music))
