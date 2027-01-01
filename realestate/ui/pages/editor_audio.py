"""미리보기 탭의 ‘영상 소리 (배경 음악 · 아나운서 음성)’ (AudioSection.tsx)"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from nicegui import background_tasks, ui

from realestate.lib.ai.types import CaptionError
from realestate.lib.jsutil import to_iso_string
from realestate.lib.schema import Project
from realestate.server.app import _MUSIC_LABELS, _MUSIC_RE
from realestate.ui import theme
from realestate.ui.components import alert, badge, button, dialog_frame, format_date_time, set_busy
from realestate.ui.pages._widgets import labeled, note, section
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.scroll import refresh_keeping_scroll
from realestate.ui.session import error_message, toast

NONE_ID = "__none__"


def _list_tracks(state: EditorState) -> list[dict[str, str]]:
    d = state.ctx.assets_dir / "music"
    files = sorted(f.name for f in d.iterdir() if _MUSIC_RE.match(f.name)) if d.is_dir() else []
    return [{"id": i, "label": _MUSIC_LABELS.get(i, i)} for i in files]


def build_audio_section(state: EditorState) -> None:
    ctx, user = state.ctx, state.user
    s: dict[str, Any] = state.ui.setdefault(
        "audio", {"loaded": False, "tracks": None, "voices": None, "consent": False, "load_error": "", "busy": False, "error": ""}
    )
    # 음성 목록은 Windows·macOS 음성 조회가 느리므로 한 번만 읽는다 (loaded)

    async def load() -> None:
        try:
            s["tracks"] = _list_tracks(state)
            store = ctx.ai_for(user).store
            c = store.load_tts_consent()
            s["consent"] = bool(c and c.get("provider") == "openai")
            s["voices"] = await ctx.narration.voices(ctx.vault.has(user.id, "openai"))
            s["load_error"] = ""
        except Exception as e:  # noqa: BLE001
            s["load_error"] = error_message(e)
        s["loaded"] = True
        view.refresh()

    def voice_info() -> Any:
        voices = s["voices"] or []
        return next((v for v in voices if v.id == state.project.audio.narration.voice), None)

    async def make() -> None:
        voice = voice_info()
        if voice is None:
            return
        s["busy"], s["error"] = True, ""
        view.refresh()
        try:
            if await state.save() is None:
                return
            project: Project | None = await state.saved_project()
            if project is None:
                return
            try:
                narration, scenes = await ctx.narration.generate(
                    user.id, project, voice.id, ctx.files, openai_key=ctx.vault.get(user.id, "openai"), openai_consent=s["consent"]
                )
            except CaptionError as e:
                if e.code == "TEXT_CONSENT_REQUIRED":
                    s["consent"] = False
                    open_consent()
                    return
                raise
            state.update("audio.narration", narration.model_dump(mode="json"))
            await state.save()
            toast(f"장면 {scenes}개의 아나운서 음성을 만들었습니다", "success")
        except Exception as e:  # noqa: BLE001
            s["error"] = error_message(e)
        finally:
            s["busy"] = False
            view.refresh()

    def on_make() -> None:
        voice = voice_info()
        if voice is not None and voice.provider == "openai" and not s["consent"]:
            open_consent()
        else:
            background_tasks.create(make())

    with section(
        "영상 소리 (배경 음악 · 아나운서 음성)",
        "MP4 에는 AAC 소리가 포함됩니다. 배경 음악과 아나운서 음성은 선택 사항입니다.",
        mark="audio-section",
    ):

        @ui.refreshable
        def view() -> None:
            audio = state.project.audio
            narration = audio.narration
            voice = voice_info()
            if s["load_error"]:
                alert("destructive", message=f"음악·음성 목록을 불러오지 못했습니다: {s['load_error']}")
            music_id = audio.music.id

            with ui.column().classes("w-full gap-3"):
                ui.label("배경 음악").classes("font-semibold")
                tracks = s["tracks"] or []
                opts = {NONE_ID: "없음 (배경 음악 없이)", **{t["id"]: t["label"] for t in tracks}}
                if music_id and music_id not in opts:
                    opts[music_id] = f"{music_id} (서버 목록에 없음)" if s["tracks"] is not None else music_id
                with labeled("음악 선택"):
                    sel = (
                        ui.select(opts, value=music_id or NONE_ID)
                        .props('outlined dense options-dense aria-label="음악 선택"')
                        .classes("w-full")
                        .mark("audio.music.id")
                    )

                    def music_changed(e: Any) -> None:
                        state.update("audio.music.id", None if e.value == NONE_ID else e.value)
                        slider.set_enabled(e.value != NONE_ID)

                    sel.on_value_change(music_changed)
                pct = round(audio.music.volume * 100)
                with ui.column().classes("w-full gap-1.5"):
                    with ui.row().classes("w-full justify-between text-sm font-medium"):
                        ui.label("음악 볼륨")
                        vol_label = ui.label(f"{pct}%").classes("tabular-nums")
                    slider = (
                        ui.slider(min=0, max=100, step=1, value=pct)
                        .props('aria-label="음악 볼륨"')
                        .classes("w-full")
                        .mark("audio.music.volume")
                    )
                    slider.set_enabled(bool(music_id))

                    def vol_changed(e: Any) -> None:
                        vol_label.text = f"{int(e.value)}%"
                        state.update("audio.music.volume", int(e.value) / 100)

                    slider.on_value_change(vol_changed)
                    ui.label("기본값은 18% 입니다. 아나운서 음성보다 작게 두는 것을 권장합니다.").classes(theme.HINT)
                note(
                    "내장 음악은 코드로 직접 합성한 단순한 곡입니다. 더 좋은 음악을 쓰려면 사용 권한이 확인된 mp3/wav 를 서버의 public/music 폴더에 넣으세요."
                )

            with ui.column().classes("w-full gap-3 mt-4"):
                ui.label("아나운서 음성").classes("font-semibold")
                voices = s["voices"]
                vopts = {
                    v.id: f"{v.label}{' · OpenAI' if v.provider == 'openai' else ' · 이 Mac' if v.provider == 'say' else ' · 이 PC'}{'' if v.available else ' (사용 불가)'}"
                    for v in (voices or [])
                }
                with labeled("목소리"):
                    vsel = ui.select(vopts, value=narration.voice if narration.voice in vopts else None, with_input=False)
                    vsel.props(
                        f'outlined dense options-dense aria-label="목소리" label="{"목소리를 선택하세요" if voices is not None else "불러오는 중…"}"'
                    ).classes("w-full").mark("audio.narration.voice")
                    vsel.set_enabled(voices is not None and not s["busy"])

                    @ui.refreshable
                    def voice_note() -> None:
                        cur_voice = state.project.audio.narration.voice
                        v = voice_info()
                        if v and v.note:
                            ui.label(v.note).classes("text-xs " + (theme.MUTED if v.available else "text-[#de2024]"))
                        if cur_voice and voices is not None and v is None:
                            ui.label(f"저장된 목소리({cur_voice})를 지금은 쓸 수 없습니다. 다른 목소리를 고르세요.").classes(
                                "text-xs text-[#de2024]"
                            )

                    def voice_changed(e: Any) -> None:
                        state.update("audio.narration.voice", e.value or "")
                        refresh_keeping_scroll(voice_note)
                        v = voice_info()
                        mk.set_enabled(v is not None and v.available and not s["busy"])

                    vsel.on_value_change(voice_changed)
                    voice_note()
                with ui.row().classes("items-center gap-3"):
                    mk = button("음성 만드는 중…" if s["busy"] else "음성 만들기", icon="volume_up", on_click=on_make, marker="audio-make")
                    mk.set_enabled(voice is not None and voice.available and not s["busy"])
                    set_busy(mk, s["busy"])
                    if s["busy"]:
                        ui.label("장면별로 합성하는 중입니다. 수십 초 걸릴 수 있습니다.").classes("text-xs " + theme.MUTED).props(
                            'role="status"'
                        )
                if s["error"]:
                    alert("destructive", message=s["error"])
                with ui.row().classes("items-center gap-3"):
                    sw = ui.switch("음성 사용", value=narration.enabled).props("dense").mark("audio.narration.enabled")
                    sw.on_value_change(lambda e: state.update("audio.narration.enabled", bool(e.value)))
                    if narration.clips:
                        badge("음성 준비됨", "success")
                    else:
                        badge("음성 없음", "muted")
                if narration.clips:
                    ui.label(f"장면 {len(narration.clips)}개 음성 준비됨 · {format_date_time(narration.generatedAt)}").classes("text-sm")
                else:
                    ui.label("아직 만든 음성이 없습니다. 목소리를 고르고 ‘음성 만들기’를 누르세요.").classes("text-sm " + theme.MUTED)
                note(
                    "낭독문은 화면에 나오는 사실만 읽습니다. 음성은 미리 만들어 저장하며 미리보기·MP4 렌더 중에는 음성 합성을 호출하지 않습니다. "
                    "문장이나 목소리가 바뀌면 해당 장면은 소리 없이 나오니 다시 만드세요."
                )

        view()
        if not s["loaded"]:
            background_tasks.create(load())

    with dialog_frame(
        "낭독문을 OpenAI 로 전송합니다", "OpenAI 목소리를 쓰려면 처음 한 번 확인이 필요합니다.", width="max-w-lg", persistent=True
    ) as dlg:
        with ui.element("ul").classes("list-disc space-y-1.5 pl-5 text-sm leading-relaxed"):
            for t in (
                "전송처: api.openai.com",
                "전송 내용: 장면별 낭독문(주소·금액·중개사무소명·연락처 포함). 사진은 보내지 않습니다.",
                "음성은 만들어 저장해 두고, 미리보기·MP4 렌더 중에는 다시 전송하지 않습니다.",
            ):
                with ui.element("li"):
                    ui.label(t)
        ack = (
            ui.checkbox("낭독문(주소·금액·연락처 포함)을 OpenAI 에 보내는 것에 동의합니다")
            .props("dense")
            .classes("text-sm")
            .mark("tts-consent-check")
        )
        with ui.row().classes("w-full justify-end gap-2"):
            cancel = button("취소", variant="outline", on_click=dlg.close)
            go = button("동의하고 음성 만들기", marker="tts-consent-ok")
        go.set_enabled(False)
        ack.on_value_change(lambda e: go.set_enabled(bool(e.value)))

    def open_consent() -> None:
        ack.value = False
        dlg.open()

    async def consent_and_make() -> None:
        set_busy(go, True)
        go.disable()
        cancel.disable()
        try:
            ctx.ai_for(user).store.save_tts_consent({"provider": "openai", "acknowledgedAt": to_iso_string(datetime.now(UTC))})
            s["consent"] = True
            dlg.close()
        except Exception as e:  # noqa: BLE001
            s["error"] = error_message(e)
            dlg.close()
            view.refresh()
            return
        finally:
            set_busy(go, False)
            cancel.enable()
        await make()

    go.on_click(consent_and_make)
