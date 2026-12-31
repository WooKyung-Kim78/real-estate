"""편집 화면의 ‘YouTube Shorts 게시’ 영역 (YoutubePublishSection.tsx). 서버가 판단한 게시 가능 여부·사유를 그대로 보여 준다."""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

from typing import Any

from nicegui import background_tasks, ui

from realestate.server.youtube import YoutubeFileContext
from realestate.ui import theme
from realestate.ui.components import alert, badge, button, dialog_frame, format_date_time, set_busy, skeleton
from realestate.ui.pages._widgets import labeled, link, section
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.session import error_message, toast

POLL_SEC = 2.0
STATUS_BADGE = {
    "uploading": ("업로드 중", "info"),
    "uploaded": ("업로드됨(비공개)", "success"),
    "failed": ("실패", "danger"),
    "removed": ("삭제됨", "muted"),
}


def _file_ctx(state: EditorState) -> YoutubeFileContext:
    files, uid = state.ctx.files, state.user.id
    return YoutubeFileContext(
        deleted=state.workflow_status == "deleted",
        file_exists=lambda f: files.has_out(uid, f),
        file_path=lambda f: files.out_dir(uid) / f,
    )


def build_youtube_section(state: EditorState) -> None:
    ctx, uid, pid = state.ctx, state.user.id, state.id
    s: dict[str, Any] = {"data": None, "error": "", "refreshing": False, "busy": None, "remove_target": None}

    async def load(silent: bool = False) -> None:
        if not silent:
            s["refreshing"] = True
            view.refresh()
        try:
            project = await state.saved_project()
            if project is None:
                raise RuntimeError("매물을 찾을 수 없습니다")
            s["data"] = ctx.youtube.project_state(uid, pid, project, _file_ctx(state))
            s["error"] = ""
        except Exception as e:  # noqa: BLE001
            if not silent:
                s["error"] = error_message(e)
        finally:
            s["refreshing"] = False
        view.refresh()

    def reload_soon() -> None:
        background_tasks.create(load(True))

    state.ui["yt_reload"] = reload_soon

    with section(
        "YouTube Shorts 게시",
        "승인·검증을 마친 게시용 MP4 를 내 YouTube 채널에 비공개로 올립니다. 공개 전환은 YouTube Studio 에서 직접 합니다. "
        "이 앱은 YouTube 정책 준수나 광고의 적법성을 보증하지 않으며, 최종 책임은 담당 개업공인중개사에게 있습니다.",
        mark="youtube-section",
    ):
        poll = ui.timer(POLL_SEC, lambda: load(True), active=False)

        @ui.refreshable
        def view() -> None:
            data = s["data"]
            if s["error"]:
                with alert("destructive", "YouTube 게시 상태를 불러오지 못했습니다"):
                    ui.label(s["error"]).classes("text-sm")
                    button("다시 시도", variant="outline", small=True, on_click=lambda: load())
            if data is None and not s["error"]:
                with ui.column().classes("w-full gap-3").props('aria-busy="true" aria-label="YouTube 게시 상태를 불러오는 중"'):
                    skeleton("h-10 w-full")
                    skeleton("h-20 w-full")
            if data is None:
                return
            uploads = data["uploads"]
            has_uploading = any(u["status"] == "uploading" for u in uploads)
            poll.active = has_uploading
            publishable = data["publishable"]
            status = data["status"]
            channel = (status.get("channel") or {}).get("title") or "(연결된 채널)"
            s["channel"] = channel
            s["file"] = publishable.get("file")

            if data.get("attention"):
                with alert("destructive", "게시된 영상 확인이 필요합니다"):
                    ui.label(data["attention"]).classes("text-sm")
            with ui.row().classes("w-full items-center gap-2 text-sm"):
                ui.label("연결된 채널:").classes(theme.MUTED)
                if status["connected"]:
                    ui.label(channel).classes("font-semibold")
                else:
                    badge("미연결", "muted")
                ui.space()
                refresh_btn = button(
                    "상태 새로고침", variant="ghost", icon="refresh", small=True, on_click=lambda: load(), marker="yt-refresh"
                )
                set_busy(refresh_btn, s["refreshing"])
            if publishable["ok"]:
                cp = data["copy"]
                with ui.expansion("업로드할 제목·설명 보기").classes("w-full rounded-md border border-[#e0e3e7]"):
                    with ui.column().classes("w-full gap-3"):
                        with labeled(f"제목 ({len(cp['title'])}자)"):
                            ui.input(value=cp["title"]).props("outlined dense readonly").classes("w-full")
                        with labeled(
                            "설명",
                            hint=f"{cp['descriptionBytes']:,} / {cp['descriptionMaxBytes']:,} 바이트 · 승인된 같은 데이터로 서버가 만들며 여기서 고칠 수 없습니다.",
                        ):
                            ui.textarea(value=cp["description"]).props("outlined dense readonly rows=10").classes("w-full")
                up = button("비공개로 YouTube에 업로드", icon="upload", on_click=open_upload, marker="yt-upload")
                up.set_enabled(not has_uploading)
            else:
                with alert("warning", "지금은 업로드할 수 없습니다"):
                    for b in publishable["blockers"]:
                        with ui.column().classes("gap-0.5"):
                            with ui.row().classes("items-center gap-1.5"):
                                ui.label(b["message"]).classes("text-sm")
                                ui.label(b["code"]).classes("text-[10px] font-mono")
                            if b["code"] == "NOT_CONNECTED":
                                link("설정에서 YouTube 채널 연결하기", "/settings")
                            if b["code"] in ("NO_RENDER", "STALE_RENDER"):
                                ui.label("위의 ‘게시용 MP4 내보내기’를 먼저 실행한 뒤 ‘상태 새로고침’을 누르세요.").classes("text-xs")
            if uploads:
                ui.label("업로드 기록").classes("text-sm font-semibold")
                for u in uploads:
                    _upload_row(u)

        def _upload_row(u: dict[str, Any]) -> None:
            label, tone = STATUS_BADGE[u["status"]]
            busy = s["busy"]
            with ui.column().classes("w-full gap-2 rounded-lg border border-[#e0e3e7] p-3"):
                with ui.row().classes("w-full items-center gap-2"):
                    badge(label, tone, icon="sync" if u["status"] == "uploading" else None)
                    ui.label(u["title"]).classes("min-w-0 flex-1 font-medium break-words")
                ui.label(f"{format_date_time(u['createdAt'])} · {u['file']}").classes("text-xs " + theme.MUTED)
                if u.get("stale") and u["status"] != "removed":
                    alert("warning", message="게시 후 매물 정보가 바뀌었습니다. 기존 영상을 수정·삭제할지 담당자가 확인하세요.")
                if u["status"] == "failed" and u.get("error"):
                    alert("destructive", message=u["error"])
                with ui.row().classes("items-center gap-2"):
                    if u.get("watchUrl") and u["status"] != "removed":
                        link("YouTube 에서 보기", u["watchUrl"], new_tab=True)
                    if u["status"] == "uploaded":
                        pb = button(
                            "비공개로 되돌리기",
                            variant="outline",
                            icon="visibility_off",
                            small=True,
                            on_click=lambda _=None, x=u: make_private(x),
                        )
                        rb = button(
                            "영상 삭제",
                            variant="destructive",
                            icon="delete",
                            small=True,
                            on_click=lambda _=None, x=u: open_remove(x),
                            marker="yt-remove",
                        )
                        if busy is not None:
                            pb.disable()
                            rb.disable()

        async def make_private(u: dict[str, Any]) -> None:
            s["busy"] = {"id": u["id"], "action": "private"}
            view.refresh()
            try:
                project = await state.saved_project()
                await ctx.youtube.make_private(uid, pid, u["id"], project)
                toast("영상을 비공개로 되돌렸습니다", "success")
            except Exception as e:  # noqa: BLE001
                toast(f"비공개로 되돌리지 못했습니다: {error_message(e)}", "error")
            finally:
                s["busy"] = None
            await load(True)

        view()
        background_tasks.create(load())

    # ---------- 업로드 확인창 ----------
    with dialog_frame("비공개로 YouTube에 업로드할까요?", width="max-w-lg", persistent=True) as up_dialog:
        up_desc = ui.label().classes(theme.MUTED + " text-sm leading-relaxed")
        ack = ui.checkbox("확인했습니다").props("dense").classes("text-sm")
        up_err_box = ui.column().classes("w-full")
        with up_err_box, alert("destructive"):
            up_err_label = ui.label().classes("text-sm")
        up_err_box.set_visibility(False)
        with ui.row().classes("w-full justify-end gap-2"):
            up_cancel = button("취소", variant="outline", on_click=up_dialog.close)
            up_go = button("비공개로 업로드", icon="upload", marker="yt-upload-confirm")
        up_go.set_enabled(False)
        ack.on_value_change(lambda e: up_go.set_enabled(bool(e.value) and not s.get("uploading")))

    def open_upload() -> None:
        ack.value = False
        up_err_box.set_visibility(False)
        up_desc.text = (
            f"담당 개업공인중개사가 최종 확인한 이 게시용 영상({s.get('file') or '파일명 없음'})을 내 채널 {s.get('channel', '(연결된 채널)')} 에 비공개로 업로드합니다. "
            "공개 전환 전에 영상·제목·설명을 YouTube Studio 에서 다시 확인하세요."
        )
        up_dialog.open()

    async def start_upload() -> None:
        s["uploading"] = True
        set_busy(up_go, True)
        up_go.disable()
        up_cancel.disable()
        up_err_box.set_visibility(False)
        try:
            project = await state.saved_project()
            ctx.youtube.start_upload(uid, pid, project, _file_ctx(state))
            toast("비공개 업로드를 시작했습니다", "success")
            up_dialog.close()
        except Exception as e:  # noqa: BLE001
            up_err_label.text = error_message(e)
            up_err_box.set_visibility(True)
        finally:
            s["uploading"] = False
            set_busy(up_go, False)
            up_cancel.enable()
            up_go.set_enabled(bool(ack.value))
        await load(True)

    up_go.on_click(start_upload)

    # ---------- 삭제 확인창 ----------
    with dialog_frame("YouTube 영상을 삭제할까요?", width="max-w-md", persistent=True) as rm_dialog:
        rm_desc = ui.label().classes(theme.MUTED + " text-sm leading-relaxed")
        rm_err_box = ui.column().classes("w-full")
        with rm_err_box, alert("destructive"):
            rm_err = ui.label().classes("text-sm")
        rm_err_box.set_visibility(False)
        with ui.row().classes("w-full justify-end gap-2"):
            rm_cancel = button("취소", variant="outline", on_click=rm_dialog.close)
            rm_go = button("영상 삭제", variant="destructive", icon="delete", marker="yt-remove-confirm")

    def open_remove(u: dict[str, Any]) -> None:
        s["remove_target"] = u
        rm_err_box.set_visibility(False)
        rm_desc.text = f"‘{u['title']}’ 영상을 YouTube 에서 삭제합니다. 삭제하면 되돌릴 수 없습니다."
        rm_dialog.open()

    async def remove() -> None:
        u = s["remove_target"]
        if not u:
            return
        s["busy"] = {"id": u["id"], "action": "remove"}
        set_busy(rm_go, True)
        rm_cancel.disable()
        rm_err_box.set_visibility(False)
        try:
            project = await state.saved_project()
            await ctx.youtube.remove(uid, pid, u["id"], project)
            toast("YouTube 에서 영상을 삭제했습니다", "success")
            rm_dialog.close()
        except Exception as e:  # noqa: BLE001
            rm_err.text = error_message(e)
            rm_err_box.set_visibility(True)
        finally:
            s["busy"] = None
            set_busy(rm_go, False)
            rm_cancel.enable()
        await load(True)

    rm_go.on_click(remove)
