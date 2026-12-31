"""빠른 렌더: 브라우저를 쓰지 않고 한 프로세스에서 프레임을 합성해 FFmpeg 로 바로 보낸다.

 1) overlay.OverlayPainter 가 장면마다 글씨·카드를 투명 정지 화면(RGBA)으로 그린다 (카드 행 등장만 몇 프레임 간격으로, 필요할 때 한 번씩)
 2) 원본 사진을 작업 해상도로 한 번만 줄여 두고, 프레임마다 OpenCV 로 확대·이동(소수점 보간)한 뒤 글씨를 얹고 장면 전환(크로스페이드)을 섞는다
 3) 합성한 프레임(rgb24 원본 픽셀)을 FFmpeg 표준 입력으로 흘려 보내 음악·음성과 함께 H.264/AAC MP4 로 만든다. 프레임 파일은 만들지 않는다
게시 검증(plan_render)은 render_video.render_project 에서 먼저 통과해야 한다. 렌더 중 외부 API 는 호출하지 않는다.
"""

from __future__ import annotations

import io
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageCms, ImageOps

from ..lib.export_guard import ExportBlockedError, ExportMode, RenderPlan, plan_render
from ..lib.fast_plan import (
    BG_RGB,
    PhotoGeometry,
    audio_plan,
    base_size,
    build_audio_filter,
    is_photo_scene,
    layers_at,
    overlay_frames,
    overlay_index_at,
    photo_geometry,
    scene_total,
)
from ..lib.media import USER_MEDIA_FILE_RE, is_user_media, user_media_file
from ..lib.schema import Project
from ..lib.storyboard import FPS, HEIGHT, WIDTH, Storyboard
from ..paths import resolve_media
from .overlay import OverlayPainter
from .render_video import RenderOutput, assets_root, clip_file, sanitize_audio_for_render

W = WIDTH
H = HEIGHT
U8 = NDArray[np.uint8]
MAX_PHOTO_PIXELS = 200_000_000
# 장면 전환·정지 화면이 이 이상 투명하지 않으면 한 장면만 그린 것으로 본다
OPAQUE = 0.999
DEFAULT_MAX_ENCODE_THREADS = 8


@dataclass
class FastRenderOptions:
    root: str | Path | None = None
    on_progress: Callable[[float], None] | None = None
    now: datetime | None = None
    # 사용자가 올린 사진·음성(user-media) 폴더
    media_dir: str | Path | None = None
    # x264 CRF (낮을수록 고화질)
    crf: int = 18
    # x264 preset. 기본: 환경 변수 RENDER_PRESET, 없으면 medium
    preset: str | None = None
    # 동시에 만드는 프레임 수. 기본: 환경 변수 RENDER_FRAME_CONCURRENCY, 없으면 min(4, CPU 수 // 3)
    frame_concurrency: int | None = None
    # 음량을 -16 LUFS 로 맞춘다
    loudnorm: bool = True
    # 단계별 소요 시간 등 진단 메시지
    log: Callable[[str], None] | None = None
    # 사진 이동 보간. bicubic(선명) 또는 bilinear(CPU 를 덜 쓰지만 약간 부드러움). 기본: 환경 변수 RENDER_INTERPOLATOR, 없으면 bicubic
    interpolator: Literal["bicubic", "bilinear"] | None = None
    # x264/FFmpeg 스레드 수. 기본: 환경 변수 RENDER_ENCODE_THREADS, 없으면 자동(CPU 수). 작은 서버에서는 메모리를 줄이려고 낮춘다
    encode_threads: int | None = None


def find_ffmpeg() -> str:
    env = os.environ.get("FFMPEG_BIN")
    if env:
        return env
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


# ---------------------------------------------------------------- 사진


@dataclass
class PhotoBase:
    data: U8
    # 작업 해상도(원본 × 여유 배율) 크기
    bw: int
    bh: int
    # EXIF 회전을 반영한 원본 크기
    iw: int
    ih: int

    def __post_init__(self) -> None:
        # data 와 메모리를 나눠 쓰는 Pillow 이미지 (복사 없음)
        self.image = Image.fromarray(self.data)


def resolve_photo_file(src: str, root: str | Path | None, media_dir: str | Path | None) -> Path:
    if is_user_media(src):
        name = user_media_file(src)
        if not media_dir:
            raise ValueError("업로드한 사진(user-media)을 쓰려면 media_dir 가 필요합니다")
        if not USER_MEDIA_FILE_RE.match(name):
            raise ValueError(f"허용되지 않는 사진 파일명입니다: {name}")
        return Path(media_dir) / name
    if root:
        base = (Path(root) / "public").resolve()
        f = (base / src).resolve()
        if not f.is_relative_to(base):
            raise ValueError(f"허용되지 않는 사진 경로입니다: {src}")
        if f.is_file():
            return f
    found = resolve_media(src)
    if found is None:
        raise FileNotFoundError(f"사진 파일을 찾을 수 없습니다: {src}")
    return found


_SRGB = None


def _to_srgb(im: Image.Image, icc: bytes) -> Image.Image:
    """내장 색상 프로필(예: Display P3)이 있으면 sRGB 로 바꾼다. 실패하면 그대로 쓴다."""
    global _SRGB
    try:
        src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        if "srgb" in ImageCms.getProfileDescription(src).lower():
            return im
        _SRGB = _SRGB or ImageCms.createProfile("sRGB")
        out = ImageCms.profileToProfile(im, src, _SRGB, outputMode="RGB")
        return out or im
    except Exception:  # noqa: BLE001 - 프로필이 깨진 사진도 원색 그대로 쓴다
        return im


def load_photo(file: Path) -> PhotoBase:
    """사진을 EXIF 회전을 반영해 열고, 검은 바탕에 투명도를 합친 뒤, 작업 해상도로 한 번만 줄인다 (Lanczos)."""
    with Image.open(file) as im:
        w, h = im.size
        if w * h > MAX_PHOTO_PIXELS:
            raise ValueError(f"사진이 너무 큽니다: {file.name}")
        swap = (im.getexif().get(0x0112, 1) or 1) >= 5
        iw, ih = (h, w) if swap else (w, h)
        size = base_size(iw, ih, W, H)
        # JPEG 은 디코딩 단계에서 작업 해상도 이상으로 미리 줄인다 (메모리·시간 절약, 그 밖의 형식은 무시된다)
        im.draft("RGB", (size.height, size.width) if swap else (size.width, size.height))
        icc = im.info.get("icc_profile")
        pic = ImageOps.exif_transpose(im)
        if pic.mode in ("RGBA", "LA", "PA") or (pic.mode == "P" and "transparency" in pic.info):
            rgba = pic.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (0, 0, 0))
            flat.paste(rgba, mask=rgba.getchannel("A"))
            pic = flat
        else:
            pic = pic.convert("RGB")
        if pic.size != (size.width, size.height):
            pic = pic.resize((size.width, size.height), Image.Resampling.LANCZOS)
        if icc:
            pic = _to_srgb(pic, icc)
        data = np.ascontiguousarray(np.asarray(pic.convert("RGB")))
    return PhotoBase(data, data.shape[1], data.shape[0], iw, ih)


# ---------------------------------------------------------------- 프레임 합성


@dataclass
class Overlay:
    # 불투명한 카드 장면은 rgb 만, 사진 장면은 곱셈용 pm(미리 곱한 색)·inv(255 - 알파) 를 쓴다
    rgb: U8 | None = None
    pm: U8 | None = None
    inv: U8 | None = None


def _make_overlay(px: U8, opaque: bool) -> Overlay:
    if opaque:
        return Overlay(rgb=np.ascontiguousarray(px[..., :3]))
    a = px[..., 3:4]
    pm = ((px[..., :3].astype(np.uint16) * a + 127) // 255).astype(np.uint8)
    inv = np.ascontiguousarray(np.broadcast_to(255 - a, (H, W, 3)))
    return Overlay(pm=pm, inv=inv)


def photo_matrix(g: PhotoGeometry) -> NDArray[np.float64]:
    """작업 해상도 사진 → 출력 화면의 아핀 변환 (cv2.warpAffine 의 정방향 행렬).
    fast_plan.photo_geometry 의 연속 좌표식 out = r * X + o 를 화소 중심 좌표(인덱스)로 옮긴 것이다.
    """
    return np.array([[g.r, 0.0, g.ox + 0.5 * (g.r - 1.0)], [0.0, g.r, g.oy + 0.5 * (g.r - 1.0)]], np.float64)


def warp_photo(pb: PhotoBase, g: PhotoGeometry, dst: U8, interpolator: Literal["bicubic", "bilinear"] = "bicubic") -> None:
    """?? ??? ??? g ?? ?????? dst(H?W?3)? ??? (??? ???? ??, ?? ????? ?? ???).
    bicubic ? ???? bilinear ? CPU ? ?? ? ??? ?? ????.
    """
    flags = cv2.INTER_LINEAR if interpolator == "bilinear" else cv2.INTER_CUBIC
    cv2.warpAffine(pb.data, photo_matrix(g), (W, H), dst=dst, flags=flags, borderMode=cv2.BORDER_REPLICATE)


class FrameComposer:
    """전체 프레임 번호 g 의 최종 화면(H×W×3 rgb24)을 만든다. 여러 스레드에서 동시에 compose() 를 불러도 된다."""

    def __init__(
        self,
        project: Project,
        plan: RenderPlan,
        *,
        root: str | Path | None = None,
        media_dir: str | Path | None = None,
        interpolator: Literal["bicubic", "bilinear"] = "bicubic",
    ) -> None:
        self.project = project
        self.sb: Storyboard = plan.storyboard
        self.root = root
        self.media_dir = media_dir
        self.interpolator = interpolator
        self.frame_lists = [overlay_frames(s) for s in self.sb.scenes]
        self.painter = OverlayPainter(project, self.sb.scenes, plan.watermark, assets=assets_root(root))
        self.bg = np.empty((H, W, 3), np.uint8)
        self.bg[:] = (BG_RGB["r"], BG_RGB["g"], BG_RGB["b"])
        self._photos: dict[int, PhotoBase] = {}
        self._photo_lock = threading.Lock()
        self._overlays: OrderedDict[tuple[int, int], Overlay] = OrderedDict()
        self._overlay_lock = threading.Lock()
        self._local = threading.local()
        self.timing = {"photo": 0.0, "overlay": 0.0}

    # -- 캐시
    def _photo(self, i: int) -> PhotoBase:
        with self._photo_lock:
            pb = self._photos.get(i)
            if pb is None:
                s = self.sb.scenes[i]
                if not is_photo_scene(s):
                    raise ValueError("사진 장면이 아닙니다")
                t = time.perf_counter()
                pb = self._photos[i] = load_photo(resolve_photo_file(s.photo.src, self.root, self.media_dir))
                self.timing["photo"] += time.perf_counter() - t
            return pb

    def _overlay(self, i: int, idx: int) -> Overlay:
        key = (i, idx)
        with self._overlay_lock:
            ov = self._overlays.get(key)
            if ov is None:
                t = time.perf_counter()
                px = self.painter.still(i, self.frame_lists[i][idx])
                ov = _make_overlay(px, self.painter.is_opaque(i))
                self._overlays[key] = ov
                while len(self._overlays) > 4:
                    self._overlays.popitem(last=False)
                self.timing["overlay"] += time.perf_counter() - t
            else:
                self._overlays.move_to_end(key)
            return ov

    def release_before(self, g: int) -> None:
        """지나간 장면의 사진을 메모리에서 내린다"""
        with self._photo_lock:
            for i in [i for i, s in enumerate(self.sb.scenes) if i in self._photos and s.from_ + scene_total(self.sb, i) < g]:
                del self._photos[i]

    # -- 장면 한 장
    def _scratch(self) -> U8:
        buf = getattr(self._local, "scratch", None)
        if buf is None:
            buf = self._local.scratch = np.empty((H, W, 3), np.uint8)
        return buf

    def _scene_frame(self, i: int, f: int, dst: U8) -> None:
        s = self.sb.scenes[i]
        ov = self._overlay(i, overlay_index_at(self.frame_lists[i], f))
        if not is_photo_scene(s):
            assert ov.rgb is not None
            np.copyto(dst, ov.rgb)
            return
        assert ov.pm is not None and ov.inv is not None
        pb = self._photo(i)
        total = scene_total(self.sb, i)
        g = photo_geometry(s.motion, f / max(1, total - 1), pb.iw, pb.ih, W, H)
        warp_photo(pb, g, dst, self.interpolator)
        cv2.multiply(dst, ov.inv, dst=dst, scale=1 / 255)
        cv2.add(dst, ov.pm, dst=dst)

    def static_key(self, g: int) -> tuple[int, int] | None:
        """움직임 없는 카드가 계속 나오는 동안 같은 화면을 다시 쓰기 위한 열쇠"""
        layers = layers_at(self.sb, g)
        if len(layers) == 1 and layers[0].alpha >= OPAQUE and not is_photo_scene(self.sb.scenes[layers[0].scene]):
            return layers[0].scene, overlay_index_at(self.frame_lists[layers[0].scene], layers[0].f)
        return None

    def compose(self, g: int, out: U8 | None = None) -> U8:
        """전체 프레임 g 를 out(없으면 새 배열)에 합성한다"""
        out = out if out is not None else np.empty((H, W, 3), np.uint8)
        have = False
        for layer in layers_at(self.sb, g):
            if layer.alpha >= OPAQUE:
                self._scene_frame(layer.scene, layer.f, out)
            else:
                scratch = self._scratch()
                self._scene_frame(layer.scene, layer.f, scratch)
                cv2.addWeighted(out if have else self.bg, 1.0 - layer.alpha, scratch, layer.alpha, 0.0, dst=out)
            have = True
        if not have:
            np.copyto(out, self.bg)
        return out


# ---------------------------------------------------------------- FFmpeg


def build_ffmpeg_args(project: Project, plan: RenderPlan, out_file: str, opts: FastRenderOptions) -> list[str]:
    sb = plan.storyboard
    audio = audio_plan(project, sb)
    flt = build_audio_filter(audio, loudnorm=opts.loudnorm)
    inputs: list[str] = []
    if audio.music:
        inputs += ["-stream_loop", "-1", "-i", str(assets_root(opts.root) / "music" / audio.music.file)]
    for c in audio.clips:
        p = clip_file(c.src, opts.media_dir, opts.root)
        if p is None:
            raise FileNotFoundError(f"음성 클립 파일을 찾을 수 없습니다: {c.src}")
        inputs += ["-i", str(p)]
    threads = opts.encode_threads if opts.encode_threads is not None else int(os.environ.get("RENDER_ENCODE_THREADS") or 0)
    if not threads:
        # x264 ? ??? ????? ??? ??? ?? ?? ???? ???? ???? ?? ??. 8 ?? ??? ?? ??? ??
        threads = min(os.cpu_count() or 1, DEFAULT_MAX_ENCODE_THREADS)
    return [
        "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-framerate", str(FPS), "-i", "-",
        *inputs,
        *(["-filter_complex", flt.graph] if flt else []),
        "-map", "0:v", *(["-map", "[aout]"] if flt else []),
        "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v", "libx264", "-preset", opts.preset or os.environ.get("RENDER_PRESET") or "medium", "-crf", str(opts.crf),
        "-profile:v", "high", "-r", str(FPS),
        *(["-threads", str(threads)] if threads else []),
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        *(["-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if flt else []),
        "-t", str(sb.totalFrames / FPS),
        "-movflags", "+faststart",
        out_file,
    ]  # fmt: skip


class _Slot:
    """프레임 버퍼 한 개. 같은 화면을 여러 번 보낼 때는 refs 로 센다."""

    def __init__(self, buf: U8) -> None:
        self.buf = buf
        self.refs = 0


def _frame_concurrency(opts: FastRenderOptions) -> int:
    if opts.frame_concurrency:
        return max(1, opts.frame_concurrency)
    env = int(os.environ.get("RENDER_FRAME_CONCURRENCY") or 0)
    return max(1, env or min(4, (os.cpu_count() or 2) // 3))


def render_project_fast(
    raw_project: Project, mode: ExportMode, out_file: str | Path, opts: FastRenderOptions | None = None
) -> RenderOutput:
    """(TypeScript renderProjectFast 와 같은 진입점) 소리 점검 → 게시 검증 → 렌더"""
    opts = opts or FastRenderOptions()
    project, _ = sanitize_audio_for_render(raw_project, opts.root, opts.media_dir)
    plan = plan_render(project, mode, opts.now or datetime.now(UTC))
    if not plan.allowed:
        raise ExportBlockedError(plan)
    return render_planned(project, plan, str(out_file), opts)


def render_planned(project: Project, plan: RenderPlan, out_file: str, opts: FastRenderOptions) -> RenderOutput:
    sb = plan.storyboard
    total = sb.totalFrames
    Path(out_file).parent.mkdir(parents=True, exist_ok=True)
    last_pct = -1

    def progress(p: float) -> None:
        nonlocal last_pct
        p = min(1.0, max(0.0, p))
        pct = int(p * 1000)
        if opts.on_progress and (pct != last_pct or p >= 1.0):
            last_pct = pct
            opts.on_progress(p)

    progress(0)
    interp = opts.interpolator or ("bilinear" if os.environ.get("RENDER_INTERPOLATOR") == "bilinear" else "bicubic")
    composer = FrameComposer(project, plan, root=opts.root, media_dir=opts.media_dir, interpolator=interp)
    args = build_ffmpeg_args(project, plan, out_file, opts)
    k = _frame_concurrency(opts)
    depth = k + 1
    started = time.perf_counter()

    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        ff = subprocess.Popen(
            [find_ffmpeg(), *args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags
        )
    except OSError as e:
        raise RuntimeError(f"FFmpeg 를 실행하지 못했습니다: {e}") from e
    assert ff.stdin is not None and ff.stderr is not None
    err_tail = deque(maxlen=64)

    def drain() -> None:
        assert ff.stderr is not None
        for line in iter(ff.stderr.readline, b""):
            err_tail.append(line.decode("utf-8", "replace").rstrip())

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()

    pool: queue.SimpleQueue[_Slot] = queue.SimpleQueue()
    for _ in range(depth + 2):
        pool.put(_Slot(np.empty((H, W, 3), np.uint8)))

    def release(slot: _Slot) -> None:
        slot.refs -= 1
        if slot.refs == 0:
            pool.put(slot)

    # cv2 가 프레임 안에서 스레드를 또 만들면 동시 프레임끼리 CPU 를 다투므로, 동시에 여러 장을 만들 때는 1 개로 줄인다
    prev_threads = cv2.getNumThreads()
    if k > 1:
        cv2.setNumThreads(1)
    ex = ThreadPoolExecutor(max_workers=k, thread_name_prefix="frame")
    write_time = finish_time = 0.0
    pending: deque[tuple[Future[None], _Slot]] = deque()
    last: tuple[tuple[int, int] | None, Future[None], _Slot] | None = None
    ok = False
    try:
        nxt = 0
        written = 0
        while written < total:
            while nxt < total and len(pending) < depth:
                if nxt % 15 == 0:
                    composer.release_before(nxt - depth)
                key = composer.static_key(nxt)
                if key is not None and last is not None and last[0] == key:
                    fut, slot = last[1], last[2]
                    slot.refs += 1
                else:
                    slot = pool.get()
                    slot.refs = 1
                    fut = ex.submit(_compose_into, composer, nxt, slot.buf)
                    if last is not None:
                        release(last[2])
                    slot.refs += 1  # 마지막으로 만든 화면은 다음 프레임이 같은 화면일 때를 위해 붙잡아 둔다
                    last = (key, fut, slot)
                pending.append((fut, slot))
                nxt += 1
            fut, slot = pending.popleft()
            fut.result()
            t = time.perf_counter()
            try:
                ff.stdin.write(slot.buf.reshape(-1).data)
            except (BrokenPipeError, OSError):
                ff.wait()
                raise RuntimeError(f"FFmpeg 가 실패했습니다 (코드 {ff.returncode}): {chr(10).join(err_tail).strip()}") from None
            write_time += time.perf_counter() - t
            release(slot)
            written += 1
            progress(written / total)
        t_close = time.perf_counter()
        try:
            ff.stdin.close()
        except OSError:
            pass
        code = ff.wait()
        finish_time = time.perf_counter() - t_close
        reader.join(timeout=5)
        if code != 0:
            raise RuntimeError(f"FFmpeg 가 실패했습니다 (코드 {code}): {chr(10).join(err_tail).strip()}")
        ok = True
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
        cv2.setNumThreads(prev_threads)
        if not ok:
            if ff.poll() is None:
                ff.kill()
                ff.wait()
            Path(out_file).unlink(missing_ok=True)
    if opts.log:
        opts.log(
            f"프레임 합성·인코딩 {total}프레임 {time.perf_counter() - started:.1f}초 "
            f"(동시 {k}장, 단계별 s: 사진 읽기={composer.timing['photo']:.1f} 정지 화면={composer.timing['overlay']:.1f} FFmpeg 로 보내기={write_time:.1f} FFmpeg 마무리={finish_time:.1f})"
        )
    progress(1)
    return RenderOutput(plan, out_file)


def _compose_into(composer: FrameComposer, g: int, buf: U8) -> None:
    composer.compose(g, buf)


def probe_video(file: str | Path) -> dict[str, object]:
    """MP4 를 ffmpeg -i 의 출력(stderr)으로 읽어 크기·길이·소리 유무를 돌려준다 (ffprobe 가 없어도 된다)"""
    r = subprocess.run(
        [find_ffmpeg(), "-hide_banner", "-i", str(file)], check=False, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    text = r.stderr
    dur = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    size = re.search(r"Video: .*?, (\d{2,5})x(\d{2,5})", text)
    return {
        "duration": int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3]) if dur else None,
        "width": int(size[1]) if size else None,
        "height": int(size[2]) if size else None,
        "has_audio": bool(re.search(r"Stream #\d+:\d+.*: Audio:", text)),
        "has_video": bool(size),
    }
