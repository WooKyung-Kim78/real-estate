"""영상 배경 음악 생성기. 저작권 문제가 없도록 코드로 직접 합성한 짧은 반복(루프) 곡을 public/music 에 만든다.

사용: python -m realestate.cli.make_music [--out <폴더>]
전문 작곡 음원이 아니라 단순한 코드 진행의 합성음이다. 더 좋은 음악을 쓰려면 사용 권한이 확인된 mp3/wav 를 public/music 에 넣으면 목록에 나타난다.
"""

from __future__ import annotations

import sys
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from ..lib.jsutil import js_round
from ..paths import asset_dir
from ._args import get_arg, use_utf8_streams

SR = 32000


def _midi(n: int) -> float:
    return 440 * 2 ** ((n - 69) / 12)


@dataclass
class Chord:
    # MIDI 번호
    root: int
    minor: bool


@dataclass
class Spec:
    file: str
    bpm: int
    # 2마디마다 한 코드
    chords: list[Chord]
    pattern: list[int]
    padGain: float
    decay: float


def synth(spec: Spec) -> NDArray[np.float32]:
    beat = 60 / spec.bpm
    bar = beat * 4
    loop_sec = len(spec.chords) * 2 * bar
    n = js_round(loop_sec * SR)
    # JavaScript 의 Float32Array 와 같이 32비트 누적 (더할 때는 64비트로 계산한 뒤 32비트로 저장)
    dry = np.zeros(n + SR * 4, dtype=np.float32)

    def add(start: float, f: float, dur: float, gain: float, decay: float, harmonics: tuple[float, ...] = (1, 0.45, 0.2, 0.1)) -> None:
        s0 = js_round(start * SR)
        count = min(js_round((dur + 1.5) * SR), len(dry) - s0)
        if count <= 0:
            return
        t = np.arange(count) / SR
        att = np.minimum(1, t / 0.006)
        v = np.zeros(count)
        for h, a in enumerate(harmonics):
            v += a * np.sin(2 * np.pi * f * (h + 1) * t) * np.exp(-t * decay * (1 + h * 0.5))
        dry[s0 : s0 + count] += v * att * gain

    def pad(start: float, freqs: list[float], dur: float, gain: float) -> None:
        s0 = js_round(start * SR)
        count = min(js_round((dur + 1.2) * SR), len(dry) - s0)
        if count <= 0:
            return
        t = np.arange(count) / SR
        env = np.minimum(1, t / 0.9) * np.minimum(1, np.maximum(0, (dur + 1.2 - t) / 1.2))
        v = np.zeros(count)
        for f in freqs:
            v += np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 2 * t)
        dry[s0 : s0 + count] += v / len(freqs) * env * gain

    for ci, c in enumerate(spec.chords):
        t0 = ci * 2 * bar
        tones = [0, 3 if c.minor else 4, 7, 12]
        for b in range(2):
            tb = t0 + b * bar
            add(tb, _midi(c.root - 12), beat * 3.5, 0.24, 1.1, (1, 0.3))  # 베이스
            for k, idx in enumerate(spec.pattern):
                add(tb + k * (bar / len(spec.pattern)), _midi(c.root + tones[idx]), beat, 0.16, spec.decay)
        pad(t0, [_midi(c.root), _midi(c.root + tones[1]), _midi(c.root + 7)], 2 * bar, spec.padGain)

    # 끝의 여운을 처음에 이어 붙여 끊김 없는 반복으로 만든다
    loop = np.zeros(n, dtype=np.float32)
    for start in range(0, len(dry), n):
        chunk = dry[start : start + n]
        loop[: len(chunk)] += chunk

    # 순환 지연으로 가벼운 울림(리버브)
    wet = np.zeros(n)
    for d, g in ((0.047, 0.24), (0.073, 0.18), (0.113, 0.13), (0.167, 0.09)):
        wet += g * np.roll(loop, js_round(d * SR)).astype(np.float64)
    out = (loop.astype(np.float64) + wet).astype(np.float32)
    peak = float(np.max(np.abs(out)))
    k = 0.8 / (peak or 1)
    return (out.astype(np.float64) * k).astype(np.float32)


def wav_bytes(samples: NDArray[np.float32]) -> bytes:
    # Math.round 는 .5 를 위로 올린다 (np.round 는 짝수로 반올림)
    scaled = np.floor(samples.astype(np.float64) * 32767 + 0.5)
    pcm = np.clip(scaled, -32768, 32767).astype("<i2")
    return pcm.tobytes()


def write_wav(path: Path, samples: NDArray[np.float32]) -> int:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(wav_bytes(samples))
    return path.stat().st_size


C4 = 60
SPECS = [
    # 밝은 장조, 빠른 아르페지오 (C - G - Am - F)
    Spec(
        "bright-morning.wav",
        104,
        [Chord(C4, False), Chord(C4 + 7, False), Chord(C4 + 9, True), Chord(C4 + 5, False)],
        [0, 1, 2, 3, 2, 1, 2, 3],
        0.06,
        3.2,
    ),
    # 차분한 느린 곡 (Am - F - C - G)
    Spec(
        "calm-evening.wav", 72, [Chord(C4 + 9, True), Chord(C4 + 5, False), Chord(C4, False), Chord(C4 + 7, False)], [0, 2, 1, 3], 0.1, 2.0
    ),
]


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)
    out = get_arg(args, "out")
    out_dir = Path(out) if out else asset_dir() / "music"
    out_dir.mkdir(parents=True, exist_ok=True)
    for s in SPECS:
        size = write_wav(out_dir / s.file, synth(s))
        print(f"{s.file}: {size / 1024 / 1024:.2f}MB, {(size - 44) / (SR * 2):.1f}초")
    return 0


if __name__ == "__main__":
    sys.exit(main())
