"""편집 화면 ‘사진’ 탭 (PhotosTab.tsx): 업로드·순서·자막·확인·AI 자막 초안(사진 1장 = 요청 1건)

사진 목록은 작은 카드 격자다. 카드에는 공간 라벨·영상 사용·자막만 두고, 나머지(설명·권리·개인정보 확인 상태·AI 초안·가린 사본·교체·삭제)는
카드를 눌러 여는 오른쪽 상세 패널에 둔다. 사진을 AI 공급자로 보내기 전에는 사진마다 체크하는 대신, 분석을 누를 때마다 전송 동의 창을 거친다.
"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Callable
from typing import Any

from nicegui import events, ui

from realestate.lib.ai.batch import BatchItem, failed_ids, run_batch
from realestate.lib.ai.guard import (
    ai_privacy_eligibility,
    ai_send_eligibility,
    allow_photo_send,
    apply_all_drafts,
    apply_draft_label,
    apply_draft_result,
    apply_draft_to_caption,
    edit_draft,
    image_version_of,
    select_batch_targets,
)
from realestate.lib.ai.types import CAPTION_MAX_CHARS, ERROR_MESSAGE
from realestate.lib.issues import split_issues
from realestate.lib.media import photo_url
from realestate.lib.photo_attestation import is_photo_confirmed
from realestate.lib.schema import SPACE_LABELS, Photo, PhotoAi, PhotoPrivacy, PhotoRights
from realestate.server.http import HttpError
from realestate.server.projects import MAX_PHOTO_BYTES
from realestate.ui import theme
from realestate.ui.components import alert, badge, button, card, confirm, dialog_frame, photo_attestation, set_busy
from realestate.ui.pages._widgets import labeled, link, note, warn_text
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.scroll import refresh_keeping_scroll
from realestate.ui.session import error_message

MAX_PHOTOS = 10
_IMAGE_NAME = re.compile(r"\.(jpe?g|png)$", re.IGNORECASE)
APPLY_MESSAGE = {
    "NO_DRAFT": "적용할 초안이 없습니다.",
    "DRAFT_STALE": "초안을 만든 뒤 사진이 바뀌어 적용할 수 없습니다. 다시 생성하세요.",
    "REVIEW_REQUIRED": "확인이 필요한 초안입니다. 사진과 내용을 확인한 뒤 적용하세요.",
    "EXISTING_CAPTION": "이미 입력된 자막이 있습니다.",
    "INVALID_CAPTION": f"자막이 비었거나 {CAPTION_MAX_CHARS}자를 넘습니다.",
    "FORBIDDEN_PHRASE": "우위·확정 표현 또는 확인되지 않은 문구가 포함되어 적용할 수 없습니다.",
}
LABEL_MESSAGE = {
    "NO_DRAFT": "적용할 초안이 없습니다.",
    "DRAFT_STALE": "초안을 만든 뒤 사진이 바뀌어 적용할 수 없습니다. 다시 생성하세요.",
    "NO_LABEL": "AI 가 제안한 공간 라벨이 없습니다.",
    "EXISTING_LABEL": "이미 정한 공간 라벨이 있습니다.",
}
PRIVACY_HELP = "위의 ‘사진 확인’을 체크하거나, 개인정보가 보이는 사진은 가린 사본을 올려 검토하세요."


def _sorted(state: EditorState) -> list[Photo]:
    return sorted(state.project.photos, key=lambda p: p.order)


def build_photos_tab(state: EditorState, rerender: Callable[[], None]) -> None:
    del rerender  # 사진 탭은 격자·머리말·상세 패널만 따로 다시 그린다 (탭 전체를 다시 그리면 스크롤 위치를 잃는다)
    ctx, user = state.ctx, state.user
    ps: dict[str, Any] = state.ui.setdefault("photos", {})
    runs: dict[str, dict[str, str]] = ps.setdefault("runs", {})
    editing: dict[str, bool] = ps.setdefault("editing", {})
    notify = state.notify
    cards: dict[str, Callable[[], None]] = {}
    cur: dict[str, str | None] = {"detail": None, "view": None}

    def ai_settings() -> dict[str, Any] | None:
        try:
            return ctx.ai_for(user).service.public_settings()
        except Exception:  # noqa: BLE001 - 설정을 읽지 못해도 수동 편집은 계속한다
            return None

    ps["ai"] = ai_settings()

    def ai_ready() -> bool:
        a = ps.get("ai")
        return bool(a and a["enabled"])

    def photo_of(pid: str | None) -> Photo | None:
        return next((p for p in state.project.photos if p.photoId == pid), None)

    # ---------- 변경·다시 그리기 도우미 ----------
    def set_photos(nxt: list[Photo]) -> None:
        state.mutate(lambda p: p.model_copy(update={"photos": [x.model_copy(update={"order": i + 1}) for i, x in enumerate(nxt)]}))

    def patch(pid: str, fn: Callable[[Photo], Photo]) -> None:
        state.mutate(lambda p: p.model_copy(update={"photos": [fn(x) if x.photoId == pid else x for x in p.photos]}))

    def refresh_detail() -> None:
        if cur["detail"] and photo_of(cur["detail"]) is None:
            cur["detail"] = None
            drawer.close()
        detail_fields.refresh()
        detail_ai.refresh()
        detail_foot.refresh()

    def refresh_card(pid: str) -> None:
        cb = cards.get(pid)
        if cb:
            cb()
        if cur["detail"] == pid:
            detail_ai.refresh()

    def refresh_all() -> None:
        refresh_keeping_scroll(header_view, grid_view)
        refresh_detail()

    # ---------- 업로드·교체·순서·삭제 ----------
    async def upload(e: events.MultiUploadEventArguments) -> None:
        nxt = _sorted(state)
        for f in e.files:
            if len(nxt) >= MAX_PHOTOS:
                notify("사진은 최대 10장입니다.")
                break
            if not _IMAGE_NAME.search(f.name):
                notify(f"JPG/PNG 만 가능합니다: {f.name}")
                continue
            try:
                data = await f.read()
                if len(data) > MAX_PHOTO_BYTES:
                    raise HttpError(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다")
                r = await asyncio.to_thread(ctx.files.save_photo, user.id, data)
            except Exception as ex:  # noqa: BLE001
                notify(f"업로드 실패({f.name}): {error_message(ex)}. 프로젝트를 먼저 저장했는지 확인하세요.")
                continue
            if any(p.photoId == r["photoId"] for p in nxt):
                notify(f"이미 추가된 사진입니다: {f.name}")
                continue
            nxt.append(
                Photo(
                    photoId=r["photoId"], src=r["src"], order=len(nxt) + 1, width=r.get("width"), height=r.get("height"), sha256=r["sha256"]
                )
            )
        set_photos(nxt)
        ps["uploading"] = False
        refresh_all()

    async def read_one(e: events.UploadEventArguments, name_check: bool = True) -> dict[str, Any] | None:
        if name_check and not _IMAGE_NAME.search(e.file.name):
            notify("JPG/PNG 만 가능합니다.")
            return None
        data = await e.file.read()
        if len(data) > MAX_PHOTO_BYTES:
            raise HttpError(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다")
        return await asyncio.to_thread(ctx.files.save_photo, user.id, data)

    def picker(label: str, handler: Callable[[events.UploadEventArguments], Any], *, marker: str | None = None) -> None:
        """작은 ‘파일 고르기’ 버튼 (숨긴 업로더를 연다)"""

        async def wrapped(e: events.UploadEventArguments) -> None:
            try:
                await handler(e)
            finally:
                if not up.is_deleted:
                    up.reset()

        up = ui.upload(auto_upload=True, max_files=1, on_upload=wrapped).props('accept=".jpg,.jpeg,.png"').classes("hidden")
        button(label, variant="outline", small=True, on_click=lambda: up.run_method("pickFiles"), marker=marker)

    async def replace_image(photo: Photo, e: events.UploadEventArguments) -> None:
        try:
            r = await read_one(e)
            if r is None:
                return
            # 같은 photoId 를 유지한 채 이미지를 교체한다. 확인 상태와 AI 설정·초안은 초기화된다 (이미지 버전이 달라지므로).
            patch(
                photo.photoId,
                lambda x: x.model_copy(
                    update={
                        "src": r["src"],
                        "sha256": r["sha256"],
                        "width": r.get("width"),
                        "height": r.get("height"),
                        "isActualPhotoOfListing": False,
                        "rights": PhotoRights(),
                        "privacy": PhotoPrivacy(),
                        "ai": PhotoAi(captionSource=x.ai.captionSource),
                    }
                ),
            )
            notify("사진을 교체했습니다. 위의 ‘사진 확인’을 다시 체크하세요.")
            refresh_all()
        except Exception as ex:  # noqa: BLE001
            notify(f"교체 실패: {error_message(ex)}")

    async def upload_masked(photo: Photo, e: events.UploadEventArguments) -> None:
        try:
            r = await read_one(e, name_check=False)
            if r is None:
                return
            patch(
                photo.photoId,
                lambda x: x.model_copy(
                    update={
                        "ai": x.ai.model_copy(
                            update={"maskedSrc": r["src"], "maskedSha256": r["sha256"], "maskedReviewed": False, "draft": None}
                        )
                    }
                ),
            )
            refresh_card(photo.photoId)
        except Exception as ex:  # noqa: BLE001
            notify(f"가린 사본 업로드 실패: {error_message(ex)}")

    def move(i: int, d: int) -> None:
        nxt = _sorted(state)
        j = i + d
        if j < 0 or j >= len(nxt):
            return
        nxt[i], nxt[j] = nxt[j], nxt[i]
        set_photos(nxt)
        refresh_all()

    def delete(pid: str) -> None:
        set_photos([x for x in _sorted(state) if x.photoId != pid])
        if cur["detail"] == pid:
            drawer.close()
        refresh_all()

    # ---------- AI 설명: 전송 동의 창 ----------
    async def ask_send(info: dict[str, Any], pids: list[str]) -> tuple[bool, bool]:
        """‘이 사진을 AI 공급자로 보냅니다’ 확인 창. (동의했는가, 이번 작업 중 다시 묻지 않기를 골랐는가)"""
        photos = {p.photoId: p for p in state.project.photos}
        labels = ", ".join(f"{_sorted(state).index(photos[i]) + 1}번 {photos[i].spaceLabel}" for i in pids if i in photos)
        what = f"이 사진 1장({labels})" if len(pids) == 1 else f"사진 {len(pids)}장({labels})"
        with dialog_frame(
            f"사진을 외부 AI 공급자({info['label']})로 전송합니다",
            f"{what}을(를) 분석하려면 전송에 동의해야 합니다. 동의하지 않으면 아무것도 전송하지 않습니다.",
            width="max-w-xl",
        ) as dlg:
            with ui.element("ul").classes("list-disc space-y-1.5 pl-5 text-sm leading-relaxed"):
                for h in (
                    f"공급자: <strong>{html.escape(info['label'])}</strong> · 전송처 호스트: <code>{html.escape(info['destination'])}</code>",
                    (
                        "전송 내용: 메타데이터(EXIF 위치정보 등)를 제거하고 크기를 줄인 <strong>사진 사본</strong>(가린 사본이 있으면 가린 사본만), "
                        "사용자가 고른 공간 라벨(예: 거실), 그리고 매물 메모에서 가져와 체크해 둔 해당 공간 관련 사실(예: ‘욕실 3개’). 원본 파일은 변경하지 않습니다."
                    ),
                    "전송하지 않는 것: 상세 주소, 가격, 연락처, 매물 전체 데이터, 비교 매물 데이터. 웹 검색·도구는 사용하지 않습니다.",
                    f"<strong>데이터 취급:</strong> {html.escape(info['notice'])}",
                    "미리보기와 MP4 렌더 과정에서는 AI 를 호출하지 않습니다.",
                ):
                    with ui.element("li"):
                        ui.html(h, sanitize=False)
            note("얼굴·우편물·차량번호·도어락 정보가 보이는 사진은 가린 사본을 사용하세요. 공급자를 바꾸면 다시 확인합니다.")
            remember = (
                ui.checkbox("이번 작업 중 다시 묻지 않기 (이 화면을 닫기 전까지, 같은 공급자일 때만)")
                .props("dense")
                .classes("text-sm")
                .mark("ai-send-remember")
            )
            with ui.row().classes("w-full justify-end gap-2"):
                button("취소", variant="outline", on_click=lambda: dlg.submit(None), marker="ai-send-cancel")
                button("전송 동의하고 분석", on_click=lambda: dlg.submit(True), marker="ai-send-confirm")
        dlg.open()
        ok = await dlg
        again = bool(remember.value)
        dlg.delete()
        return ok is True, again and ok is True

    async def ensure_ready() -> dict[str, Any] | None:
        """AI 를 쓸 수 있는 상태인지 확인하고 공급자 정보를 돌려준다 (쓸 수 없으면 사유를 알리고 None)"""
        s = ai_settings()
        if s is None:
            notify("API 서버에 연결할 수 없습니다. 수동 편집은 계속할 수 있습니다.")
            return None
        ps["ai"] = s
        if not s["enabled"]:
            notify(ERROR_MESSAGE["AI_DISABLED"])
            return None
        if not s["keyConfigured"]:
            notify("API 키가 설정되지 않았습니다. 설정 > AI 사진 설명에서 API 키를 저장하세요. 수동 편집은 계속할 수 있습니다.")
            return None
        cur_p = next((p for p in s["providers"] if p["id"] == s["provider"]), None)
        return {
            "id": s["provider"],
            "label": cur_p["label"] if cur_p else s["provider"],
            "destination": cur_p["destination"] if cur_p else "",
            "notice": cur_p["dataNotice"] if cur_p else "",
            "consent": bool(s["consentAcknowledged"]),
        }

    async def confirm_send(pids: list[str]) -> bool:
        """전송 동의를 받고(필요하면 공급자 확인도 함께 기록) 해당 사진에 전송 허용을 기록한다. 개인정보 검토 조건은 서버가 다시 검사한다."""
        info = await ensure_ready()
        if info is None:
            return False
        if not (info["consent"] and ps.get("skip_send") == info["id"]):
            ok, again = await ask_send(info, pids)
            if not ok:
                return False
            ps["skip_send"] = info["id"] if again else None
        if not info["consent"]:
            try:
                ps["ai"] = ctx.ai_for(user).service.acknowledge_consent(info["id"])
            except Exception as ex:  # noqa: BLE001
                notify(f"확인을 저장하지 못했습니다: {error_message(ex)}")
                return False
        state.mutate(lambda p: allow_photo_send(p, pids))
        return True

    # ---------- AI 설명: 생성 ----------
    async def generate_one(pid: str) -> None:
        """1장 = 요청 1건. 요청 당시의 photoId·이미지 버전에 연결하고, 응답 전에 사진이 바뀌었으면 결과를 적용하지 않는다."""
        photo = photo_of(pid)
        if photo is None:
            raise RuntimeError("사진을 찾을 수 없습니다")
        e = ai_send_eligibility(photo)
        if not e.ok:
            runs[pid] = {"state": "error", "message": e.reason or ""}
            refresh_card(pid)
            raise RuntimeError(e.reason)
        runs[pid] = {"state": "running"}
        refresh_card(pid)
        try:
            res = await ctx.ai_for(user).service.generate_caption(state.id, pid, image_version_of(photo))
            applied = False
            if res.ok and res.draft is not None and res.request is not None:
                r = apply_draft_result(state.project, res.request["photoId"], res.request["imageVersion"], res.draft)
                applied = r.applied
                state.replace(r.project)
            if not applied:
                message = "응답을 기다리는 동안 사진이 바뀌어 결과를 적용하지 않았습니다. 다시 생성하세요."
                runs[pid] = {"state": "discarded", "message": message}
                refresh_card(pid)
                raise RuntimeError(message)
            runs.pop(pid, None)
            editing[pid] = False
            refresh_card(pid)
        except Exception as err:
            if runs.get(pid, {}).get("state") != "discarded":
                runs[pid] = {"state": "error", "message": error_message(err)}
            refresh_card(pid)
            raise

    async def generate(photo: Photo) -> None:
        if runs.get(photo.photoId, {}).get("state") == "running":
            return
        priv = ai_privacy_eligibility(photo)
        if not priv.ok:
            notify(f"AI 로 보낼 수 없는 사진입니다: {priv.reason}. {PRIVACY_HELP}")
            return
        if (
            photo.ai.draft
            and photo.ai.draft.edited
            and not await confirm("직접 편집한 초안이 있습니다. 새로 생성하면 이 초안이 대체됩니다. 계속할까요?")
        ):
            return
        if not await confirm_send([photo.photoId]):
            return
        runs[photo.photoId] = {"state": "running"}
        refresh_card(photo.photoId)
        if await state.save() is None:
            runs.pop(photo.photoId, None)
            refresh_card(photo.photoId)
            return
        try:
            await generate_one(photo.photoId)
        except Exception:  # noqa: BLE001, S110 - 오류는 사진별로 표시된다
            pass

    async def batch_generate(retry_only: bool = False) -> None:
        targets = select_batch_targets(state.project.photos, MAX_PHOTOS, consent_pending=True)
        target = failed_ids(ps.get("batch", [])) if retry_only else targets.ids
        if not target:
            if not targets.skipped:
                notify("분석할 사진이 없습니다. 모든 사진에 이미 초안이 있거나 자막·설명과 공간 라벨이 정해져 있습니다.")
                return
            why: dict[str, int] = {}
            for sk in targets.skipped:
                why[sk.reason] = why.get(sk.reason, 0) + 1
            detail = " / ".join(f"{n}장: {r}" for r, n in why.items())
            notify(f"분석할 수 있는 사진이 없습니다 — {detail}. {PRIVACY_HELP}")
            return
        if not await confirm_send(target):
            return
        for pid in target:
            runs[pid] = {"state": "running"}
        if await state.save() is None:
            for pid in target:
                runs.pop(pid, None)
            refresh_all()
            return

        def on_update(items: list[BatchItem]) -> None:
            ps["batch"] = items
            header_view.refresh()
            for it in items:
                refresh_card(it.id)

        ps["batch"] = [BatchItem(id=i, status="pending") for i in target]
        for pid in target:  # 차례를 기다리는 사진은 ‘대기 중’으로 보인다
            runs.pop(pid, None)
        refresh_all()
        items = await run_batch(target, generate_one, concurrency=2, max_items=MAX_PHOTOS, on_update=on_update)
        ps["batch"] = items
        failed = len(failed_ids(items))
        skipped_note = f" (전송 조건 미충족 {len(targets.skipped)}장은 제외)" if not retry_only and targets.skipped else ""
        if failed:
            notify(f"일괄 생성 완료: {len(items) - failed}장 성공, {failed}장 실패 (실패한 사진만 다시 시도할 수 있습니다){skipped_note}")
        else:
            notify(f"일괄 생성 완료: {len(items)}장{skipped_note}")
        refresh_all()

    # ---------- AI 초안 적용 ----------
    async def apply_caption(photo: Photo) -> None:
        # ‘자막에 적용’을 직접 누르는 것이 확인이다. ‘확인 필요’ 초안은 화면에 주의만 표시한다
        r = apply_draft_to_caption(state.project, photo.photoId, review_confirmed=True)
        overwrite = False
        if r.error == "EXISTING_CAPTION":
            if not await confirm("이미 입력한 자막이 있습니다. AI 초안으로 바꿀까요?"):
                return
            overwrite = True
            r = apply_draft_to_caption(state.project, photo.photoId, review_confirmed=True, overwrite_existing=True)
        if r.error:
            notify(f"{APPLY_MESSAGE[r.error]}{f' ({r.detail})' if r.detail else ''}")
            return
        state.mutate(lambda p: apply_draft_to_caption(p, photo.photoId, review_confirmed=True, overwrite_existing=overwrite).project)
        notify("자막에 적용했습니다. 자막이 바뀌었으므로 기존 승인은 무효가 되며 다시 검토·승인해야 합니다.")
        refresh_all()

    async def apply_label(photo: Photo) -> None:
        r = apply_draft_label(state.project, photo.photoId)
        overwrite = False
        if r.error == "EXISTING_LABEL":
            if not await confirm("이미 정한 공간 라벨이 있습니다. AI 제안 라벨로 바꿀까요?"):
                return
            overwrite = True
            r = apply_draft_label(state.project, photo.photoId, overwrite_existing=True)
        if r.error:
            notify(LABEL_MESSAGE[r.error])
            return
        state.mutate(lambda p: apply_draft_label(p, photo.photoId, overwrite_existing=overwrite).project)
        notify("공간 라벨을 적용했습니다.")
        refresh_all()

    def apply_all() -> None:
        summary = apply_all_drafts(state.project).summary
        if not summary.labels and not summary.captions:
            extra = f" 확인 필요 {summary.needsReview}장은 사진별로 검토하세요." if summary.needsReview else ""
            extra += f" 직접 쓴 자막이 있는 {summary.existing}장은 덮어쓰지 않았습니다." if summary.existing else ""
            notify(f"적용할 초안이 없습니다.{extra}")
            return
        state.mutate(lambda p: apply_all_drafts(p).project)
        notify(
            f"공간 {summary.labels}장 · 자막 {summary.captions}장 적용"
            + (f", 확인 필요 {summary.needsReview}장은 사진별로 검토하세요" if summary.needsReview else "")
            + (f" (직접 쓴 자막 {summary.existing}장은 유지)" if summary.existing else "")
        )
        refresh_all()

    async def apply_all_including_review() -> None:
        pending = [
            p for p in state.project.photos if p.ai.draft and p.ai.draft.needsReview and p.ai.draft.imageVersion == image_version_of(p)
        ]
        if not pending:
            notify("확인 필요 초안이 없습니다.")
            return
        reasons = list(dict.fromkeys(p.ai.draft.reviewReason for p in pending if p.ai.draft and p.ai.draft.reviewReason))[:4]
        reason_text = ("AI 가 밝힌 확인 사유:\n- " + "\n- ".join(reasons) + "\n\n") if reasons else ""
        if not await confirm(
            f"‘확인 필요’ 초안 {len(pending)}장을 검토했다고 보고 자막·공간에 적용합니다.\n\n{reason_text}"
            "사진과 대조해 틀린 내용이 없는지 확인했나요? 금지 표현이나 미확인 정보(옵션·면적·방향 등)가 있으면 게시 검증에서 차단됩니다. 직접 쓴 자막은 덮어쓰지 않습니다."
        ):
            return
        summary = apply_all_drafts(state.project, include_needs_review=True).summary
        state.mutate(lambda p: apply_all_drafts(p, include_needs_review=True).project)
        notify(
            f"확인 필요 초안을 포함해 공간 {summary.labels}장 · 자막 {summary.captions}장 적용"
            + (f", 금지 표현 등으로 적용하지 못한 {summary.failed}장은 사진별로 확인하세요" if summary.failed else "")
            + (f" (직접 쓴 자막 {summary.existing}장은 유지)" if summary.existing else "")
        )
        refresh_all()

    # ---------- 크게 보기 ----------
    with ui.dialog() as lightbox, ui.card().classes("w-full max-w-5xl gap-3 p-4 rounded-xl"):

        @ui.refreshable
        def lightbox_body() -> None:
            photos = _sorted(state)
            idx = next((i for i, p in enumerate(photos) if p.photoId == cur["view"]), -1)
            if idx < 0:
                return
            p = photos[idx]
            ui.label(f"{idx + 1} / {len(photos)} · {p.spaceLabel}{' (대표 사진)' if idx == 0 else ''}").classes("text-lg font-semibold")
            size = f"{p.width:g}×{p.height:g}px" if p.width and p.height else "크기 정보 없음"
            ui.label(f"{p.photoId} · {size}{f' · 자막: {p.caption}' if p.caption else ''} · 좌우 방향키로 넘기고 Esc 로 닫습니다").classes(
                theme.MUTED + " text-sm"
            )
            with ui.element("div").classes("relative flex items-center justify-center rounded-md bg-neutral-950 w-full"):
                ui.image(photo_url(p.src)).props("fit=contain").classes("w-full").style("max-height: 75vh").mark("photo-lightbox-image")
                if len(photos) > 1:
                    ui.button(icon="chevron_left", on_click=lambda: step(-1)).props(
                        'round dense unelevated color=secondary text-color=dark aria-label="이전 사진"'
                    ).classes("absolute left-2 top-1/2")
                    ui.button(icon="chevron_right", on_click=lambda: step(1)).props(
                        'round dense unelevated color=secondary text-color=dark aria-label="다음 사진"'
                    ).classes("absolute right-2 top-1/2")

        lightbox_body()

    def step(d: int) -> None:
        photos = _sorted(state)
        idx = next((i for i, p in enumerate(photos) if p.photoId == cur["view"]), -1)
        if idx < 0 or not photos:
            return
        cur["view"] = photos[(idx + d) % len(photos)].photoId
        lightbox_body.refresh()

    def open_view(pid: str) -> None:
        cur["view"] = pid
        lightbox_body.refresh()
        lightbox.open()

    def on_key(e: events.KeyEventArguments) -> None:
        if lightbox.value and e.action.keydown:
            if e.key.arrow_left:
                step(-1)
            elif e.key.arrow_right:
                step(1)

    ui.keyboard(on_key=on_key)

    # ---------- 상세 패널 (오른쪽) ----------
    drawer = ui.dialog().props("position=right full-height transition-show=slide-left transition-hide=slide-right")
    drawer.mark("photo-detail")
    with drawer, ui.card().classes("h-full w-[480px] max-w-[96vw] flex-nowrap gap-0 overflow-y-auto rounded-none p-0"):

        @ui.refreshable
        def detail_fields() -> None:
            photos = _sorted(state)
            idx = next((i for i, p in enumerate(photos) if p.photoId == cur["detail"]), -1)
            if idx < 0:
                return
            p = photos[idx]
            pid = p.photoId
            with ui.row().classes("sticky top-0 z-10 w-full flex-nowrap items-center gap-2 border-b border-[#e0e3e7] bg-white px-4 py-3"):
                ui.label(f"사진 {idx + 1} / {len(photos)}").classes("font-semibold")
                if idx == 0:
                    badge("대표 사진", "info")
                _status_badge(p)
                ui.space()
                ui.button(icon="chevron_left", on_click=lambda: step_detail(-1)).props('flat round dense aria-label="이전 사진"')
                ui.button(icon="chevron_right", on_click=lambda: step_detail(1)).props('flat round dense aria-label="다음 사진"')
                ui.button(icon="close", on_click=drawer.close).props('flat round dense aria-label="닫기"').mark("photo-detail-close")
            with ui.column().classes("w-full gap-3 p-4"):
                with (
                    ui.element("button")
                    .classes("flex h-56 w-full cursor-zoom-in items-center justify-center overflow-hidden rounded-md bg-neutral-900 p-0")
                    .props(f'type="button" aria-label="{idx + 1}번 사진({p.spaceLabel}) 크게 보기" title="클릭하면 크게 봅니다"')
                    .on("click", lambda _=None: open_view(pid))
                ):
                    ui.image(photo_url(p.src)).props("fit=contain").classes("h-full w-full")
                with labeled("공간 라벨"):
                    ui.select(list(SPACE_LABELS), value=p.spaceLabel).props('outlined dense options-dense aria-label="공간 라벨"').classes(
                        "w-full"
                    ).mark(f"photo-space-detail-{pid}").on_value_change(
                        lambda e: patch(pid, lambda x: x.model_copy(update={"spaceLabel": e.value})) if e.value else None
                    )
                with labeled(f"자막 (영상에 표시{' · AI 작성' if p.ai.captionSource == 'ai' and p.caption else ''})"):
                    ui.input(value=p.caption).props('outlined dense aria-label="자막"').classes("w-full").mark(
                        f"photo-caption-detail-{pid}"
                    ).on_value_change(lambda e: _set_caption(pid, e.value or ""))
                with labeled("설명 (편집 화면 전용, 직접 작성)"):
                    ui.input(value=p.description).props('outlined dense aria-label="설명"').classes("w-full").on_value_change(
                        lambda e: patch(pid, lambda x: x.model_copy(update={"description": e.value or ""}))
                    )
                ui.switch(
                    "영상에 사용",
                    value=p.useInVideo,
                    on_change=lambda e: (patch(pid, lambda x: x.model_copy(update={"useInVideo": bool(e.value)})), _after_use_change()),
                ).props("dense").classes("text-sm")
                _rights_panel(p)

        @ui.refreshable
        def detail_ai() -> None:
            p = photo_of(cur["detail"])
            if p is None:
                return
            _ai_panel(p)

        @ui.refreshable
        def detail_foot() -> None:
            p = photo_of(cur["detail"])
            if p is None:
                return
            pid = p.photoId
            with ui.row().classes("mx-4 mb-4 w-full items-center gap-2 border-t border-[#e0e3e7] pt-3"):
                picker("사진 교체", lambda e, ph=p: replace_image(ph, e))
                button("삭제", variant="destructive", small=True, on_click=lambda: delete(pid), marker=f"photo-delete-{pid}")

        detail_fields()
        detail_ai()
        detail_foot()
    def _set_caption(pid: str, text: str) -> None:
        patch(
            pid,
            lambda x: x.model_copy(update={"caption": text, "ai": x.ai.model_copy(update={"captionSource": "manual"})}),
        )

    def _after_use_change() -> None:
        refresh_keeping_scroll(header_view)

    def step_detail(d: int) -> None:
        photos = _sorted(state)
        idx = next((i for i, p in enumerate(photos) if p.photoId == cur["detail"]), -1)
        if idx < 0 or not photos:
            return
        cur["detail"] = photos[(idx + d) % len(photos)].photoId
        refresh_detail()

    def open_detail(pid: str) -> None:
        cur["detail"] = pid
        refresh_detail()
        drawer.open()

    drawer.on("hide", lambda: (cur.__setitem__("detail", None), refresh_keeping_scroll(header_view, grid_view)))

    def _status_badge(p: Photo) -> None:
        if not p.useInVideo:
            badge("영상에서 제외", "muted")
        elif is_photo_confirmed(p):
            badge("확인됨", "success")
        else:
            badge("확인 전", "warning")

    def _rights_panel(p: Photo) -> None:
        c = p.privacy.checked
        items = (
            ("해당 매물(호실)의 실제 사진", p.isActualPhotoOfListing),
            ("생성형 보정 없음", not p.generativeEdited),
            ("사용 권한 확인", p.rights.status == "CONFIRMED"),
            ("개인정보 검토 완료", p.privacy.status == "CLEARED"),
            ("얼굴·우편물·차량번호·도어락 검토", bool(c.faces and c.mail and c.vehiclePlate and c.doorLock)),
        )
        with ui.expansion("권리·개인정보 확인 상태").props("dense").classes("w-full rounded-md border border-[#e0e3e7] text-sm"):
            with ui.column().classes("w-full gap-1 px-3 pb-3"):
                for text, ok in items:
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("check_circle" if ok else "radio_button_unchecked").classes("text-base " + ("text-[#007e46]" if ok else "text-[#b07100]"))
                        ui.label(text).classes("text-sm")
                note("사진별로 체크하지 않고, 위쪽 ‘사진 확인’에서 영상용 사진 전체를 한 번에 확인합니다.")

    def _ai_panel(p: Photo) -> None:
        pid = p.photoId
        priv = ai_privacy_eligibility(p)
        run = runs.get(pid)
        running = bool(run and run["state"] == "running")
        d = p.ai.draft
        stale = bool(d and d.imageVersion != image_version_of(p))
        with ui.column().classes("mx-4 mb-4 w-full max-w-[calc(100%-2rem)] gap-2 rounded-lg border border-dashed border-[#2256bb]/40 bg-[#2256bb]/5 p-3"):
            with ui.row().classes("w-full items-center gap-2"):
                ui.label("AI 사진 설명 (초안)").classes("text-sm font-semibold")
                if running:
                    _busy_chip("분석 중입니다")
            if running:
                with ui.column().classes("w-full gap-1.5 rounded-md bg-[#2256bb]/10 p-2").mark(f"ai-busy-{pid}"):
                    ui.label("AI 공급자의 응답을 기다리는 중입니다. 잠시만 기다려 주세요 (보통 수 초~수십 초).").classes("text-sm text-[#1b4494]")
                    ui.linear_progress(show_value=False).props("indeterminate rounded color=primary size=6px").classes("w-full")
            note(
                "전송 조건 충족 — ‘AI 분석’을 누르면 전송 동의 창이 열립니다. 동의해야 이 사진이 AI 공급자로 전송됩니다."
                if priv.ok
                else f"전송 불가: {priv.reason}. {PRIVACY_HELP}"
            )
            with ui.row().classes("w-full items-center gap-2"):
                gen = button(
                    "분석 중…" if running else "다시 분석" if d else "AI 분석",
                    icon=None if running else "auto_awesome",
                    small=True,
                    on_click=lambda ph=p: generate(ph),
                    marker=f"ai-generate-detail-{pid}",
                )
                gen.set_enabled(ai_ready() and priv.ok and not running)
                set_busy(gen, running)
                if not ai_ready():
                    gen.tooltip("설정에서 AI 사진 설명을 켜세요")
                if d:

                    def toggle_edit() -> None:
                        editing[pid] = not editing.get(pid)
                        detail_ai.refresh()

                    button("편집 닫기" if editing.get(pid) else "초안 편집", variant="outline", small=True, on_click=toggle_edit)
                    button(
                        "자막에 적용",
                        variant="outline",
                        small=True,
                        on_click=lambda ph=p: apply_caption(ph),
                        marker=f"ai-apply-caption-{pid}",
                    ).set_enabled(not stale)
                    button(
                        "초안 삭제",
                        variant="destructive",
                        small=True,
                        on_click=lambda: (
                            patch(pid, lambda x: x.model_copy(update={"ai": x.ai.model_copy(update={"draft": None})})),
                            refresh_card(pid),
                        ),
                    )
            if run and run.get("message"):
                with alert("destructive").classes("w-full"):
                    warn = ui.label(run["message"]).classes("text-sm").mark(f"ai-run-message-{pid}")
                    warn.classes(add="leading-relaxed")
            with (
                ui.expansion("가린 사본 (얼굴·우편물 등이 보일 때, 선택)", value=bool(ps.get("mask_open")))
                .props("dense")
                .classes("w-full rounded-md border border-[#e0e3e7] bg-white text-sm") as mask_exp
            ):
                mask_exp.on_value_change(lambda e: ps.__setitem__("mask_open", bool(e.value)))
                with ui.row().classes("w-full items-center gap-2 px-3 pb-3"):
                    picker("가린 사본 올리기", lambda e, ph=p: upload_masked(ph, e))
                    if p.ai.maskedSrc:
                        ui.checkbox(
                            "가린 사본을 검토함",
                            value=p.ai.maskedReviewed,
                            on_change=lambda e: (
                                patch(pid, lambda x: x.model_copy(update={"ai": x.ai.model_copy(update={"maskedReviewed": bool(e.value)})})),
                                refresh_card(pid),
                            ),
                        ).props("dense").classes("text-sm")
                        button(
                            "사본 제거",
                            variant="outline",
                            small=True,
                            on_click=lambda: (
                                patch(
                                    pid,
                                    lambda x: x.model_copy(
                                        update={
                                            "ai": x.ai.model_copy(
                                                update={"maskedSrc": None, "maskedSha256": None, "maskedReviewed": False, "draft": None}
                                            )
                                        }
                                    ),
                                ),
                                refresh_card(pid),
                            ),
                        )
            if d:
                _draft_box(state, p, d, stale, bool(editing.get(pid)), apply_label)

    # ---------- 머리말: 요약·도구 모음·일괄 분석 진행 ----------
    uploader = ui.upload(multiple=True, auto_upload=True, on_multi_upload=upload).props(
        'accept=".jpg,.jpeg,.png,image/jpeg,image/png" aria-label="사진 파일 선택"'
    )
    uploader.classes("hidden").mark("photo-upload")

    def on_upload_start() -> None:
        ps["uploading"] = True
        header_view.refresh()

    uploader.on("start", on_upload_start)
    def any_running() -> bool:
        return any(r.get("state") == "running" for r in runs.values()) or any(
            b.status in ("running", "pending") for b in ps.get("batch", [])
        )

    with card("my-2 gap-3 p-4"):

        @ui.refreshable
        def header_view() -> None:
            photos = _sorted(state)
            used = [p for p in photos if p.useInVideo]
            unconfirmed = [p for p in used if not is_photo_confirmed(p)]
            drafts = [p for p in photos if p.ai.draft]
            blocking = [i for i in split_issues(state.validation.blockingErrors).blocking if (i.field or "").startswith("photos")]
            busy = any_running()
            batch: list[BatchItem] = ps.get("batch", [])
            with ui.row().classes("w-full flex-wrap items-center gap-x-3 gap-y-1"):
                ui.label(f"사진 ({len(photos)}/{MAX_PHOTOS})").classes("text-base font-semibold").mark("photos-title")
                ui.label(
                    f"영상 사용 {len(used)}장 · 확인 전 {len(unconfirmed)}장 · AI 초안 {len(drafts)}장"
                ).classes("text-sm " + theme.MUTED).mark("photos-summary")
                if blocking:
                    badge(f"사진 차단 사유 {len(blocking)}건", "danger").mark("photos-issues")
                elif photos:
                    badge("사진 차단 사유 없음", "success")
            with ui.row().classes("w-full flex-wrap items-center gap-2"):
                pick = button(
                    "사진 업로드",
                    icon="add_photo_alternate",
                    on_click=lambda: uploader.run_method("pickFiles"),
                    marker="photo-pick",
                )
                pick.set_enabled(len(photos) < MAX_PHOTOS)
                b1 = button("전체 AI 분석", icon="auto_awesome", variant="outline", on_click=lambda: batch_generate(False), marker="ai-batch")
                b1.set_enabled(ai_ready() and not busy and bool(photos))
                if not ai_ready():
                    b1.tooltip("설정에서 AI 사진 설명을 켜세요")
                button("AI 초안 일괄 적용", variant="outline", on_click=apply_all, marker="ai-apply-all").set_enabled(bool(drafts) and not busy)
                with ui.button(icon="more_horiz").props('flat round dense color=grey-8 aria-label="사진 더보기"'):
                    with ui.menu():
                        if any(p.ai.draft and p.ai.draft.needsReview and not p.caption.strip() for p in photos):
                            ui.menu_item("확인 필요 초안까지 모두 적용", on_click=apply_all_including_review)
                        if failed_ids(batch) and not busy:
                            ui.menu_item(f"실패한 사진만 다시 시도 ({len(failed_ids(batch))})", on_click=lambda: batch_generate(True))
                        ui.menu_item("AI 분석 안내", on_click=lambda: help_dlg.open())
                ui.space()
                ui.label("JPG/PNG · 여러 장 · 최대 10장").classes("text-xs " + theme.MUTED)
                if ps.get("uploading"):
                    ui.label("업로드 중…").classes("text-sm " + theme.MUTED).mark("photo-uploading")
            if ps.get("ai") and ps["ai"]["enabled"] and not ps["ai"]["keyConfigured"]:
                with alert("warning"):
                    ui.label("선택한 AI 공급자의 API 키가 저장되어 있지 않습니다. 설정 > AI 사진 설명에서 API 키를 저장하세요.").classes("text-sm")
                    link("설정에서 API 키 저장", "/settings")
            elif not ai_ready():
                with ui.row().classes("items-baseline gap-1 text-sm " + theme.MUTED):
                    ui.label("AI 사진 설명이 꺼져 있습니다 (")
                    link("설정", "/settings")
                    ui.label("). 수동 편집은 그대로 사용할 수 있습니다.")
            if batch:
                _batch_banner(batch)

        header_view()

        update_attestation = photo_attestation(state.project, state.mutate)
        state.listen("photo-attestation", lambda: update_attestation(state.project))

    with ui.dialog() as help_dlg, ui.card().classes("w-full max-w-xl gap-3 p-6 rounded-xl"):
        ui.label("사진 AI 분석 안내").classes("text-lg font-semibold")
        note(
            "자막·설명이 없는 사진(또는 공간이 ‘기타 실내’인 사진)을 최대 10장, 동시 2건씩 분석합니다. 사진을 보고 공간(거실/욕실 등)도 제안하며, 공간 라벨은 사용자가 정하지 않은(기타 실내) 사진에만 적용됩니다. "
            "‘AI 초안 일괄 적용’은 직접 쓴 자막·정한 공간은 덮어쓰지 않고 ‘확인 필요’ 초안은 적용하지 않습니다."
        )
        note(
            "외부 전송 준비: ① 위의 ‘사진 확인’ 체크(개인정보 검토) → ② ‘AI 분석’ 또는 ‘전체 AI 분석’ → ③ 전송 동의 창에서 ‘전송 동의하고 분석’. "
            "개인정보가 보이는 사진은 ‘영상에 사용’을 해제하거나 가린 사본을 올리세요. 사진마다 전송을 허용하는 체크는 없으며, 분석할 때마다 동의 창이 열립니다."
        )
        with ui.row().classes("w-full justify-end"):
            button("닫기", variant="outline", on_click=help_dlg.close)

    # ---------- 사진 카드 격자 ----------
    @ui.refreshable
    def grid_view() -> None:
        photos = _sorted(state)
        cards.clear()
        if not photos:
            with ui.column().classes("w-full items-center gap-1 rounded-lg border border-dashed border-[#c7ccd3] bg-white py-10"):
                ui.icon("photo_library").classes("text-3xl " + theme.MUTED)
                ui.label("아직 사진이 없습니다. ‘사진 업로드’로 실제 매물 사진을 추가하세요.").classes("text-sm " + theme.MUTED)
            return
        ui.label("해당 매물(호실)의 실제 사진만 사용하세요. 사진은 이 PC 의 데이터 폴더에만 저장됩니다.").classes("mt-2 text-xs " + theme.MUTED)
        with ui.element("div").classes("grid w-full grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4").mark("photo-grid"):
            for p0 in photos:
                _photo_card(p0.photoId)

    def _batch_banner(items: list[BatchItem]) -> None:
        total = len(items)
        done = sum(1 for b in items if b.status in ("done", "failed"))
        failed = len(failed_ids(items))
        active = any(b.status in ("running", "pending") for b in items)
        if active:
            with ui.column().classes("w-full gap-1.5 rounded-lg border border-[#2256bb]/30 bg-[#2256bb]/10 px-3 py-2").mark("batch-banner"):
                with ui.row().classes("w-full items-center gap-2"):
                    ui.spinner(size="sm", color="primary")
                    ui.label("사진 AI 분석 중입니다").classes("text-sm font-semibold text-[#1b4494]")
                    ui.label(f"{done} / {total} 완료").classes("text-sm tabular-nums text-[#1b4494]").mark("batch-progress")
                    if failed:
                        ui.label(f"실패 {failed}").classes("text-sm text-[#de2024]")
                ui.linear_progress(value=done / total if total else 0, show_value=False).props("rounded color=primary size=8px").classes(
                    "w-full"
                )
        else:
            note(f"진행: {done}/{total} 완료 · 실패 {failed}").mark("batch-progress")

    def _busy_chip(text: str) -> None:
        with ui.row().classes("items-center gap-1 rounded-full bg-[#2256bb] px-2 py-0.5 text-xs font-medium text-white"):
            ui.spinner(size="xs", color="white")
            ui.label(text)

    def _photo_card(pid: str) -> None:
        @ui.refreshable
        def face() -> None:
            photos = _sorted(state)
            i = next((k for k, x in enumerate(photos) if x.photoId == pid), -1)
            if i < 0:
                return
            p = photos[i]
            run = runs.get(pid)
            running = bool(run and run["state"] == "running")
            waiting = any(b.id == pid and b.status == "pending" for b in ps.get("batch", []))
            failed = bool(run and run["state"] in ("error", "discarded"))
            d = p.ai.draft
            ring = "border-[#2256bb] ring-2 ring-[#2256bb]/60" if running else "border-[#de2024]/50" if failed else "border-[#e0e3e7]"
            with ui.column().classes(f"w-full min-w-0 gap-0 overflow-hidden rounded-lg border bg-white {ring}").mark(f"photo-card-{pid}"):
                with (
                    ui.element("button")
                    .classes("relative block h-32 w-full cursor-pointer overflow-hidden border-0 bg-neutral-900 p-0")
                    .props(f'type="button" aria-label="{i + 1}번 사진({p.spaceLabel}) 상세 보기" title="클릭하면 상세 패널을 엽니다"')
                    .on("click", lambda _=None: open_detail(pid))
                    .mark(f"photo-open-{pid}")
                ):
                    ui.image(photo_url(p.src)).props("fit=cover").classes("h-full w-full" + ("" if p.useInVideo else " opacity-40"))
                    with ui.row().classes("absolute left-1.5 top-1.5 items-center gap-1"):
                        ui.label(str(i + 1)).classes("rounded bg-black/70 px-1.5 text-xs font-bold text-white")
                        if i == 0:
                            ui.label("대표").classes("rounded bg-[#2256bb] px-1.5 text-xs font-medium text-white")
                    if running:
                        with ui.column().classes("absolute inset-x-0 bottom-0 top-0 items-center justify-center gap-1 bg-[#2256bb]/60"):
                            ui.spinner(size="md", color="white")
                            ui.label("분석 중입니다").classes("text-sm font-bold text-white").mark(f"ai-busy-{pid}")
                        ui.linear_progress(show_value=False).props("indeterminate color=white track-color=transparent size=5px").classes(
                            "absolute inset-x-0 bottom-0"
                        )
                    elif waiting:
                        ui.label("대기 중").classes("absolute bottom-1.5 left-1.5 rounded bg-[#2256bb]/85 px-1.5 text-xs font-medium text-white")
                with ui.column().classes("w-full gap-1.5 p-2.5"):
                    ui.select(list(SPACE_LABELS), value=p.spaceLabel).props(
                        'outlined dense options-dense hide-bottom-space aria-label="공간 라벨"'
                    ).classes("w-full text-sm").mark(f"photo-space-{pid}").on_value_change(
                        lambda e: patch(pid, lambda x: x.model_copy(update={"spaceLabel": e.value})) if e.value else None
                    )
                    with ui.row().classes("w-full flex-nowrap items-center justify-between gap-1"):

                        def use_changed(e: Any) -> None:
                            patch(pid, lambda x: x.model_copy(update={"useInVideo": bool(e.value)}))
                            refresh_keeping_scroll(header_view)
                            face.refresh()

                        ui.switch("영상 사용", value=p.useInVideo, on_change=use_changed).props("dense").classes("text-xs").mark(
                            f"photo-use-{pid}"
                        )
                        if not p.useInVideo:
                            ui.icon("visibility_off").classes("text-base " + theme.MUTED).tooltip("영상에서 제외")
                        elif is_photo_confirmed(p):
                            ui.icon("check_circle").classes("text-base text-[#007e46]").tooltip("권리·개인정보 확인됨")
                        else:
                            ui.icon("error_outline").classes("text-base text-[#b07100]").tooltip("확인 전 (위의 ‘사진 확인’)")
                    ui.input(
                        value=p.caption,
                        placeholder="자막 (영상에 표시)",
                    ).props('outlined dense hide-bottom-space aria-label="자막" maxlength=60').classes("w-full text-sm").mark(
                        f"photo-caption-{pid}"
                    ).on_value_change(lambda e: _set_caption(pid, e.value or ""))
                    if failed:
                        ui.label(f"분석 실패: {run['message'] if run else ''}").classes("line-clamp-2 text-xs text-[#de2024]").tooltip(
                            run["message"] if run else ""
                        )
                    elif d:
                        badge("AI 초안 있음", "info")
                    with ui.row().classes("w-full flex-nowrap items-center gap-1"):
                        left = ui.button(icon="chevron_left", on_click=lambda: move(i, -1)).props(
                            f'flat round dense size=sm aria-label="{i + 1}번 사진 앞으로"'
                        )
                        left.set_enabled(i > 0)
                        right = ui.button(icon="chevron_right", on_click=lambda: move(i, 1)).props(
                            f'flat round dense size=sm aria-label="{i + 1}번 사진 뒤로"'
                        )
                        right.set_enabled(i < len(photos) - 1)
                        button("편집", variant="outline", small=True, on_click=lambda: open_detail(pid), marker=f"photo-edit-{pid}")
                        gen = button(
                            "분석 중…" if running else "AI 분석",
                            small=True,
                            on_click=lambda ph=p: generate(ph),
                            marker=f"ai-generate-{pid}",
                        ).classes("ml-auto")
                        gen.set_enabled(ai_ready() and not running and not waiting)
                        set_busy(gen, running)
                        if not ai_ready():
                            gen.tooltip("설정에서 AI 사진 설명을 켜세요")

        cards[pid] = face.refresh
        face()

    grid_view()


def _draft_box(state: EditorState, p: Photo, d: Any, stale: bool, is_editing: bool, apply_label: Callable[[Photo], Any]) -> None:
    pid = p.photoId
    with ui.column().classes("w-full gap-3 rounded-md border border-[#e0e3e7] bg-white p-3 mt-1").mark(f"ai-draft-{pid}"):
        badge(f"초안 · {d.provider} {d.model}{' · 편집됨' if d.edited else ''}", "secondary")
        with ui.row().classes("w-full items-center gap-2 text-sm"):
            if d.spaceLabel:
                badge(f"AI 제안 공간: {d.spaceLabel}", "info")
                b = button(
                    "적용됨" if p.spaceLabel == d.spaceLabel else "AI 라벨 적용",
                    variant="outline",
                    small=True,
                    on_click=lambda: apply_label(p),
                )
                b.set_enabled(not stale and p.spaceLabel != d.spaceLabel)
            else:
                ui.label("AI 가 공간을 제안하지 않았습니다.").classes("text-xs " + theme.MUTED)
        if d.noteFactsUsed:
            note(f"메모 기재 사용: {', '.join(d.noteFactsUsed)}")
        if stale:
            warn_text("초안을 만든 뒤 사진이 바뀌어 적용할 수 없습니다. 다시 생성하세요.")
        with labeled(f"자막 초안 ({len(d.caption)}/{CAPTION_MAX_CHARS}자)", wide=True):
            cap = (
                ui.input(value=d.caption)
                .props(f'outlined dense maxlength={CAPTION_MAX_CHARS} aria-label="자막 초안"' + ("" if is_editing else " readonly"))
                .classes("w-full")
            )
            cap.mark(f"ai-draft-caption-{pid}")
            cap.on_value_change(lambda e: state.mutate(lambda pr: edit_draft(pr, pid, caption=e.value or "").project))
        with labeled("설명 초안", wide=True):
            desc = (
                ui.textarea(value=d.description)
                .props('outlined dense rows=2 aria-label="설명 초안"' + ("" if is_editing else " readonly"))
                .classes("w-full")
            )
            desc.on_value_change(lambda e: state.mutate(lambda pr: edit_draft(pr, pid, description=e.value or "").project))
        if d.needsReview:
            with alert("warning"):
                ui.label(f"주의: {d.reviewReason or '모델이 확신하지 못했습니다'}").classes("text-sm")
                ui.label("사진과 내용이 맞는지 확인한 뒤 ‘자막에 적용’을 누르세요.").classes("text-xs")
        note("AI 초안은 ‘자막에 적용’을 누르기 전까지 영상에 반영되지 않으며, 직접 쓴 자막·설명을 자동으로 덮어쓰지 않습니다.")
