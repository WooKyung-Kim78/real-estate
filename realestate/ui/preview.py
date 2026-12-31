"""미리보기: 화면용 정지 프레임을 렌더러(오버레이·프레임 합성)로 직접 만든다. React 판의 @remotion/player 를 대신한다.

- render_frame(project, mode, frame, scale, ...) → JPEG 바이트. MP4 렌더와 같은 FrameComposer 로 합성하므로 결과 모양이 같다.
- PreviewEngine 은 (매물 내용, 모드) 가 같은 동안 계획·합성기(사진·오버레이 캐시)를 재사용한다. 매물이 바뀌면 새로 만든다.
- frame_player(...) 는 슬라이더·장면 이동·재생/일시정지(프레임 건너뛰기) 위젯이다.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from nicegui import ui

from realestate.lib.export_guard import ExportMode, RenderPlan, plan_render
from realestate.lib.schema import Project
from realestate.lib.storyboard import FPS, HEIGHT, WIDTH
from realestate.ui import theme

SCENE_LABEL = {"intro": "소개", "photo": "사진", "conditions": "조건", "details": "상세", "compare": "비교", "office": "중개사무소"}
# 화면 미리보기 기본 크기 (540x960)
DEFAULT_SCALE = 0.5


class PreviewError(Exception):
    """프레임을 만들지 못함 (사진 파일 없음 등). 메시지는 화면에 그대로 보인다."""


def project_key(project: Project, mode: ExportMode) -> str:
    raw = json.dumps(project.to_json_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(f"{mode}|{raw}".encode()).hexdigest()


@dataclass
class _Entry:
    key: str
    plan: RenderPlan
    composer: object | None = None


class PreviewEngine:
    """프레임 합성기 캐시. 여러 스레드에서 써도 된다."""

    def __init__(self, media_dir: str | Path | None, root: str | Path | None = None, *, max_entries: int = 2) -> None:
        self.media_dir = media_dir
        self.root = root
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, _Entry] = OrderedDict()

    def plan(self, project: Project, mode: ExportMode, now: datetime | None = None) -> RenderPlan:
        return self._entry(project, mode, now).plan

    def _entry(self, project: Project, mode: ExportMode, now: datetime | None = None) -> _Entry:
        key = project_key(project, mode)
        with self._lock:
            e = self._entries.get(key)
            if e is None:
                e = self._entries[key] = _Entry(key, plan_render(project, mode, now or datetime.now(UTC)))
                while len(self._entries) > self.max_entries:
                    self._entries.popitem(last=False)
            else:
                self._entries.move_to_end(key)
        return e

    def _composer(self, project: Project, entry: _Entry) -> object:
        with self._lock:
            if entry.composer is None:
                # 무거운 모듈(numpy·OpenCV·Pillow)은 미리보기를 처음 볼 때 불러온다
                from realestate.render.fast_render import FrameComposer

                entry.composer = FrameComposer(project, entry.plan, root=self.root, media_dir=self.media_dir)
            return entry.composer

    def render(self, project: Project, mode: ExportMode, frame: int, scale: float = DEFAULT_SCALE, quality: int = 82) -> bytes:
        import cv2
        from PIL import Image

        entry = self._entry(project, mode)
        total = max(FPS, entry.plan.storyboard.totalFrames)
        g = min(max(0, int(frame)), total - 1)
        composer = self._composer(project, entry)
        try:
            rgb = composer.compose(g)  # type: ignore[attr-defined]
        except (FileNotFoundError, ValueError, OSError) as e:
            raise PreviewError(f"미리보기를 만들 수 없습니다: {e}") from e
        w, h = max(1, round(WIDTH * scale)), max(1, round(HEIGHT * scale))
        small = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA) if (w, h) != (WIDTH, HEIGHT) else rgb
        buf = io.BytesIO()
        Image.fromarray(small).save(buf, "JPEG", quality=quality)
        return buf.getvalue()


_DEFAULTS: dict[tuple[str, str], PreviewEngine] = {}


def render_frame(
    project: Project,
    mode: ExportMode,
    frame: int,
    scale: float = DEFAULT_SCALE,
    *,
    media_dir: str | Path | None = None,
    root: str | Path | None = None,
    engine: PreviewEngine | None = None,
) -> bytes:
    """project 의 frame 번째 프레임을 scale 배(1080x1920 기준) JPEG 으로 돌려준다."""
    if engine is None:
        k = (str(media_dir or ""), str(root or ""))
        engine = _DEFAULTS.get(k) or _DEFAULTS.setdefault(k, PreviewEngine(media_dir, root))
    return engine.render(project, mode, frame, scale)


def data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


class FramePlayer:
    """슬라이더 + 장면 이동 + 재생/일시정지. 재생은 실제 시간 속도로 프레임을 건너뛰며 보여 준다(느린 PC 에서는 더 듬는다)."""

    STEP_SEC = 0.2

    def __init__(self, engine: PreviewEngine, get_project: Callable[[], Project], get_mode: Callable[[], ExportMode]) -> None:
        self.engine = engine
        self.get_project = get_project
        self.get_mode = get_mode
        self.frame = 0
        self.total = FPS
        self.playing = False
        self._want: int | None = None
        self._busy = False
        self._image: ui.image | None = None
        self._slider: ui.slider | None = None
        self._time: ui.label | None = None
        self._error: ui.label | None = None
        self._play_btn: ui.button | None = None
        self._scene_row: ui.row | None = None
        self._timer: ui.timer | None = None
        self.plan: RenderPlan | None = None
        self.last_jpeg: bytes | None = None

    # ---------- 만들기 ----------
    def build(self) -> None:
        self._image = (
            ui.image().props(f"ratio={WIDTH / HEIGHT:.5f} fit=contain").classes("w-full rounded-xl bg-black").mark("preview-image")
        )
        self._error = ui.label().classes("text-sm text-[#b07100]")
        self._error.set_visibility(False)
        self._slider = (
            ui.slider(min=0, max=self.total - 1, value=0, step=1).classes("w-full").props('aria-label="프레임 위치"').mark("preview-slider")
        )
        self._slider.on_value_change(lambda e: self.seek(int(e.value), from_slider=True))
        with ui.row().classes("w-full items-center gap-2"):
            self._play_btn = (
                ui.button(icon="play_arrow", on_click=self.toggle)
                .props('round dense unelevated color=primary aria-label="재생"')
                .mark("preview-play")
            )
            ui.button(icon="skip_previous", on_click=lambda: self.jump_scene(-1)).props('round dense flat aria-label="이전 장면"')
            ui.button(icon="skip_next", on_click=lambda: self.jump_scene(1)).props('round dense flat aria-label="다음 장면"')
            self._time = ui.label().classes(f"text-xs tabular-nums {theme.MUTED}")
        self._scene_row = ui.row().classes("w-full gap-1")
        self._timer = ui.timer(self.STEP_SEC, self._tick, active=False)
        self.refresh_plan()

    def refresh_plan(self) -> None:
        """매물이 바뀌었을 때: 계획을 다시 읽고 현재 프레임을 다시 그린다"""
        self.plan = self.engine.plan(self.get_project(), self.get_mode())
        self.total = max(FPS, self.plan.storyboard.totalFrames)
        self.frame = min(self.frame, self.total - 1)
        if self._slider is not None:
            self._slider.props(f"max={self.total - 1}")
            self._slider.value = self.frame
        if self._scene_row is not None:
            self._scene_row.clear()
            with self._scene_row:
                for i, s in enumerate(self.plan.storyboard.scenes):
                    ui.button(f"{i + 1}. {SCENE_LABEL.get(s.type, s.type)}", on_click=lambda _=None, f=s.from_: self.seek(f)).props(
                        "flat dense no-caps size=sm"
                    ).classes("re-btn-outline text-xs")
        self._update_time()
        self.seek(self.frame)

    def _update_time(self) -> None:
        if self._time is not None:
            self._time.text = f"{self.frame / FPS:.1f}초 / {self.total / FPS:.1f}초"

    # ---------- 이동 ----------
    def seek(self, frame: int, *, from_slider: bool = False) -> None:
        self.frame = min(max(0, frame), self.total - 1)
        if self._slider is not None and not from_slider and self._slider.value != self.frame:
            self._slider.value = self.frame
            return  # 슬라이더 변경 이벤트가 다시 seek 를 부른다
        self._update_time()
        self._want = self.frame
        if not self._busy:
            asyncio.get_running_loop().create_task(self._draw_loop())

    def jump_scene(self, d: int) -> None:
        if self.plan is None:
            return
        starts = [s.from_ for s in self.plan.storyboard.scenes]
        if d > 0:
            nxt = next((s for s in starts if s > self.frame), starts[0] if starts else 0)
        else:
            prev = [s for s in starts if s < self.frame - FPS // 2]
            nxt = prev[-1] if prev else 0
        self.seek(nxt)

    def toggle(self) -> None:
        self.playing = not self.playing
        if self._play_btn is not None:
            self._play_btn.props(f'icon={"pause" if self.playing else "play_arrow"} aria-label="{"일시정지" if self.playing else "재생"}"')
        if self._timer is not None:
            self._timer.active = self.playing

    def pause(self) -> None:
        if self.playing:
            self.toggle()

    def _tick(self) -> None:
        if self._busy:
            return
        step = round(self.STEP_SEC * FPS)
        nxt = self.frame + step
        if nxt >= self.total:
            self.pause()
            nxt = self.total - 1
        self.seek(nxt)

    async def _draw_loop(self) -> None:
        self._busy = True
        try:
            while self._want is not None:
                g, self._want = self._want, None
                try:
                    jpeg = await asyncio.to_thread(self.engine.render, self.get_project(), self.get_mode(), g, DEFAULT_SCALE)
                except Exception as e:  # noqa: BLE001 - 어떤 실패든 화면에 알리고 재생을 멈춘다
                    self.pause()
                    if self._error is not None:
                        self._error.text = str(e) or type(e).__name__
                        self._error.set_visibility(True)
                    return
                self.last_jpeg = jpeg
                if self._error is not None:
                    self._error.set_visibility(False)
                if self._image is not None:
                    self._image.set_source(data_url(jpeg))
        finally:
            self._busy = False
