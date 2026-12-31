"""두 MP4 의 같은 시각 프레임을 뽑아 평균 절대 차이(MAD, 0~255)와 PSNR 을 비교한다. 렌더 결과를 바꿨을 때 화질이 달라졌는지 확인하는 개발용 도구.

사용법:
  python tools/compare_videos.py a.mp4 b.mp4 [--times 1,2.5,4,6,9,12,18,24,26,30,35,40,45,49]

FFmpeg 는 imageio-ffmpeg 가 가진 실행 파일(렌더러와 같은 것)을 쓴다. 영상 길이를 넘는 시각은 건너뛴다.
"""

from __future__ import annotations

import argparse
import io
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from realestate.cli._args import use_utf8_streams
from realestate.render.fast_render import find_ffmpeg

DEFAULT_TIMES = "1,2.5,4,6,9,12,18,24,26,30,35,40,45,49"


def grab(ffmpeg: str, video: Path, t: float) -> np.ndarray | None:
    """t 초 지점의 프레임 한 장을 RGB 배열로 돌려준다. 그 시각에 프레임이 없으면 None."""
    res = subprocess.run(
        [ffmpeg, "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout:
        return None
    return np.asarray(Image.open(io.BytesIO(res.stdout)).convert("RGB"), dtype=np.int16)


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()
    p = argparse.ArgumentParser(description="두 영상의 같은 시각 프레임 차이(MAD·PSNR)")
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p.add_argument("--times", default=DEFAULT_TIMES, help="비교할 시각(초), 쉼표로 구분")
    args = p.parse_args(argv)
    for f in (args.a, args.b):
        if not f.is_file():
            print(f"파일이 없습니다: {f}", file=sys.stderr)
            return 1
    try:
        times = [float(s) for s in args.times.split(",") if s.strip()]
    except ValueError:
        print("--times 는 숫자를 쉼표로 이어 쓰세요 (예: 1,2.5,4)", file=sys.stderr)
        return 2

    ffmpeg = find_ffmpeg()
    worst = 0.0
    compared = 0
    for t in times:
        fa, fb = grab(ffmpeg, args.a, t), grab(ffmpeg, args.b, t)
        if fa is None or fb is None:
            print(f"t={t:<5g} 건너뜀 (프레임 없음)")
            continue
        if fa.shape != fb.shape:
            print(f"t={t:<5g} 건너뜀 (화면 크기가 다름: {fa.shape[1]}x{fa.shape[0]} / {fb.shape[1]}x{fb.shape[0]})")
            continue
        d = fa - fb
        mad = float(np.abs(d).mean())
        mse = float((d.astype(np.float64) ** 2).mean())
        psnr = math.inf if mse == 0 else 10 * math.log10(255 * 255 / mse)
        worst = max(worst, mad)
        compared += 1
        print(f"t={t:<5g} MAD={mad:.2f} PSNR={psnr:.1f}dB")
    if not compared:
        print("비교한 프레임이 없습니다", file=sys.stderr)
        return 1
    print(f"worst MAD={worst:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
