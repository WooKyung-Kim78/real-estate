"""편집 화면 ‘미리보기’ 탭 (PreviewTab.tsx). @remotion/player 대신 realestate.ui.preview 의 프레임 미리보기를 쓴다."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from nicegui import ui

from realestate.lib.compare.cards import build_comparison_cards
from realestate.lib.export_guard import ExportMode, plan_render
from realestate.lib.fonts import FONT_OPTIONS
from realestate.lib.storyboard import FPS
from realestate.lib.youtube import generate_youtube_copy
from realestate.ui.components import button
from realestate.ui.pages._widgets import Binder, labeled, note, section, warn_text
from realestate.ui.pages.editor_audio import build_audio_section
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.preview import FramePlayer, PreviewEngine
from realestate.ui.scroll import run_keeping_scroll


def build_preview_tab(state: EditorState, rerender: Callable[[], None]) -> None:
    del rerender
    ctx, user = state.ctx, state.user
    ps: dict[str, Any] = state.ui.setdefault("preview", {"mode": "review"})
    engine: PreviewEngine = state.ui.get("preview_engine") or PreviewEngine(ctx.files.media_dir(user.id), ctx.cfg.root)
    state.ui["preview_engine"] = engine

    def mode() -> ExportMode:
        return ps["mode"]

    with ui.element("div").classes("flex w-full flex-col gap-6 lg:flex-row lg:items-start my-2"):
        with ui.column().classes("w-full max-w-[360px] shrink-0 gap-3"):
            player = FramePlayer(engine, lambda: state.project, mode)

            @ui.refreshable
            def info() -> None:
                plan = plan_render(state.project, mode(), datetime.now(UTC))
                frames = max(FPS, plan.storyboard.totalFrames)
                if mode() == "publish" and not plan.allowed:
                    warn_text(f"게시용 조건을 충족하지 못해 워터마크(‘{plan.watermark}’)가 표시됩니다.")
                note(f"{frames / FPS:.1f}초 · {len(plan.storyboard.scenes)}개 장면").mark("preview-info")
                for w in plan.storyboard.warnings:
                    warn_text(w)
                for o in build_comparison_cards(state.project).omitted:
                    if o.reason != "NOT_SELECTED":
                        warn_text(f"{'실거래' if o.id == 'REPORTED' else '호가'} 카드 생략: {o.message}")

            def font_changed() -> None:
                run_keeping_scroll(lambda: (player.refresh_plan(), info.refresh()))

            Binder(state).select("영상 글씨체", "videoFont", [(o.id, o.label) for o in FONT_OPTIONS], refresh=False).on_value_change(
                lambda _: font_changed()
            )
            note("글씨체는 영상(미리보기·MP4)에 적용됩니다. 글꼴 파일이 없으면 시스템 고딕으로 대체됩니다.")

            @ui.refreshable
            def mode_buttons() -> None:
                with ui.row().classes("w-full gap-2"):
                    for m, label in (("review", "검토용 미리보기"), ("publish", "게시용 미리보기")):
                        b = button(
                            label,
                            variant="default" if mode() == m else "outline",
                            on_click=lambda _=None, m=m: set_mode(m),
                            marker=f"preview-mode-{m}",
                        )
                        b.props(f'aria-pressed="{"true" if mode() == m else "false"}"')

            def set_mode(m: ExportMode) -> None:
                if ps["mode"] == m:
                    return
                ps["mode"] = m
                run_keeping_scroll(lambda: (mode_buttons.refresh(), player.refresh_plan(), info.refresh()))

            mode_buttons()
            player.build()
            info()

        with ui.column().classes("min-w-0 flex-1 gap-0"):
            build_audio_section(state)
            _youtube_copy(state)


def _youtube_copy(state: EditorState) -> None:
    now = datetime.now(UTC)
    copy = generate_youtube_copy(state.project)
    publishable = plan_render(state.project, "publish", now).allowed
    with section(
        "YouTube 제목·설명란 초안",
        "승인된 같은 데이터로 생성되었습니다." if publishable else "승인·검증 전 초안입니다. 게시용으로 사용하지 마세요.",
    ):
        with labeled(f"제목 ({len(copy.title)}/100)"):
            ui.input(value=copy.title).props("outlined dense readonly").classes("w-full").mark("yt-title")
        with labeled("설명란"):
            ui.textarea(value=copy.description).props("outlined dense readonly rows=22").classes("w-full").mark("yt-description")
        for w in copy.warnings:
            warn_text(w)

        def copy_text() -> None:
            ui.run_javascript(f"navigator.clipboard.writeText({json.dumps(copy.title + chr(10) + chr(10) + copy.description)})")
            state.notify("복사했습니다")

        b = button("복사 (승인된 경우만)", on_click=copy_text, marker="yt-copy")
        b.set_enabled(publishable)
