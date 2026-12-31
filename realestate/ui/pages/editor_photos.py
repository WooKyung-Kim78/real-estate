"""편집 화면 ‘사진’ 탭 (PhotosTab.tsx): 업로드·순서·자막·확인·AI 자막 초안(사진 1장 = 요청 1건)"""

from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Callable
from typing import Any

from nicegui import events, ui

from realestate.lib.ai.batch import BatchItem, failed_ids, run_batch
from realestate.lib.ai.guard import (
    ai_send_eligibility,
    apply_all_drafts,
    apply_draft_label,
    apply_draft_result,
    apply_draft_to_caption,
    edit_draft,
    image_version_of,
    select_batch_targets,
)
from realestate.lib.ai.types import CAPTION_MAX_CHARS, ERROR_MESSAGE
from realestate.lib.media import photo_url
from realestate.lib.photo_attestation import is_photo_confirmed
from realestate.lib.schema import SPACE_LABELS, Photo
from realestate.server.http import HttpError
from realestate.server.projects import MAX_PHOTO_BYTES
from realestate.ui import theme
from realestate.ui.components import alert, badge, button, confirm, dialog_frame, photo_attestation
from realestate.ui.pages._widgets import labeled, link, note, section, warn_text
from realestate.ui.pages.editor_state import EditorState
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


def _sorted(state: EditorState) -> list[Photo]:
    return sorted(state.project.photos, key=lambda p: p.order)


def build_photos_tab(state: EditorState, rerender: Callable[[], None]) -> None:
    ctx, user = state.ctx, state.user
    ps: dict[str, Any] = state.ui.setdefault("photos", {})
    runs: dict[str, dict[str, str]] = ps.setdefault("runs", {})
    editing: dict[str, bool] = ps.setdefault("editing", {})
    batch: list[BatchItem] = ps.get("batch", [])
    notify = state.notify
    cards: dict[str, Callable[[], None]] = {}
    view_id: dict[str, str | None] = {"id": None}

    def ai_settings() -> dict[str, Any] | None:
        try:
            return ctx.ai_for(user).service.public_settings()
        except Exception:  # noqa: BLE001 - 설정을 읽지 못해도 수동 편집은 계속한다
            return None

    ai = ai_settings()
    ps["ai"] = ai

    # ---------- 변경 도우미 ----------
    def set_photos(nxt: list[Photo]) -> None:
        state.mutate(lambda p: p.model_copy(update={"photos": [x.model_copy(update={"order": i + 1}) for i, x in enumerate(nxt)]}))

    def patch(pid: str, fn: Callable[[Photo], Photo]) -> None:
        state.mutate(lambda p: p.model_copy(update={"photos": [fn(x) if x.photoId == pid else x for x in p.photos]}))

    def refresh_card(pid: str) -> None:
        cb = cards.get(pid)
        if cb:
            cb()

    # ---------- 업로드 ----------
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
        rerender()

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
            from realestate.lib.schema import PhotoAi, PhotoPrivacy, PhotoRights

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
            rerender()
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
            rerender()
        except Exception as ex:  # noqa: BLE001
            notify(f"가린 사본 업로드 실패: {error_message(ex)}")

    def move(i: int, d: int) -> None:
        nxt = _sorted(state)
        j = i + d
        if j < 0 or j >= len(nxt):
            return
        nxt[i], nxt[j] = nxt[j], nxt[i]
        set_photos(nxt)
        rerender()

    def delete(pid: str) -> None:
        set_photos([x for x in _sorted(state) if x.photoId != pid])
        rerender()

    # ---------- AI 설명 ----------
    async def ask_consent(cur: dict[str, Any]) -> bool:
        with dialog_frame(
            f"사진을 외부 AI 공급자({cur['label']})로 전송합니다",
            "처음 한 번 확인이 필요합니다. 공급자를 바꾸면 다시 확인합니다.",
            width="max-w-xl",
        ) as dlg:
            with ui.element("ul").classes("list-disc space-y-1.5 pl-5 text-sm leading-relaxed"):
                for h in (
                    f"전송처: <code>{html.escape(cur['destination'])}</code>",
                    "전송 대상: 개인정보 검토가 끝나고 <strong>외부 전송을 허용한 사진</strong>만, 한 번에 1장씩.",
                    (
                        "전송 내용: 메타데이터(EXIF 위치정보 등)를 제거하고 크기를 줄인 <strong>사본</strong>과, 사용자가 고른 공간 라벨(예: 거실), "
                        "그리고 매물 메모에서 가져와 체크해 둔 해당 공간 관련 사실(예: ‘욕실 3개’). 원본 파일은 변경하지 않습니다."
                    ),
                    "전송하지 않는 것: 상세 주소, 연락처, 매물 전체 데이터, 비교 매물 데이터. 웹 검색·도구는 사용하지 않습니다.",
                    f"<strong>데이터 취급:</strong> {html.escape(cur['notice'])}",
                    "미리보기와 MP4 렌더 과정에서는 AI 를 호출하지 않습니다.",
                ):
                    with ui.element("li"):
                        ui.html(h, sanitize=False)
            note("얼굴·우편물·차량번호·도어락 정보가 보이는 사진은 가린 사본을 사용하세요. 공급자를 바꾸면 다시 확인합니다.")
            with ui.row().classes("w-full justify-end gap-2"):
                button("취소", variant="outline", on_click=lambda: dlg.submit(False))
                button("확인하고 계속", on_click=lambda: dlg.submit(True), marker="ai-consent-ok")
        dlg.open()
        ok = await dlg
        dlg.delete()
        return ok is True

    async def ensure_ready() -> bool:
        s = ai_settings()
        if s is None:
            notify("API 서버에 연결할 수 없습니다. 수동 편집은 계속할 수 있습니다.")
            return False
        ps["ai"] = s
        if not s["enabled"]:
            notify(ERROR_MESSAGE["AI_DISABLED"])
            return False
        if not s["keyConfigured"]:
            notify("API 키가 설정되지 않았습니다. 설정 > AI 사진 설명에서 API 키를 저장하세요. 수동 편집은 계속할 수 있습니다.")
            return False
        if not s["consentAcknowledged"]:
            cur = next((p for p in s["providers"] if p["id"] == s["provider"]), None)
            info = {
                "label": cur["label"] if cur else s["provider"],
                "destination": cur["destination"] if cur else "",
                "notice": cur["dataNotice"] if cur else "",
            }
            if not await ask_consent(info):
                return False
            try:
                ps["ai"] = ctx.ai_for(user).service.acknowledge_consent(s["provider"])
            except Exception as ex:  # noqa: BLE001
                notify(f"확인을 저장하지 못했습니다: {error_message(ex)}")
                return False
        return True

    async def generate_one(pid: str) -> None:
        """1장 = 요청 1건. 요청 당시의 photoId·이미지 버전에 연결하고, 응답 전에 사진이 바뀌었으면 결과를 적용하지 않는다."""
        photo = next((p for p in state.project.photos if p.photoId == pid), None)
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
        if (
            photo.ai.draft
            and photo.ai.draft.edited
            and not await confirm("직접 편집한 초안이 있습니다. 새로 생성하면 이 초안이 대체됩니다. 계속할까요?")
        ):
            return
        if not await ensure_ready() or await state.save() is None:
            return
        try:
            await generate_one(photo.photoId)
        except Exception:  # noqa: BLE001, S110 - 오류는 사진별로 표시된다
            pass

    async def batch_generate(retry_only: bool = False) -> None:
        targets = select_batch_targets(state.project.photos, MAX_PHOTOS)
        target = failed_ids(ps.get("batch", [])) if retry_only else targets.ids
        if not target:
            if not targets.skipped:
                notify("분석할 사진이 없습니다. 모든 사진에 이미 초안이 있거나 자막·설명과 공간 라벨이 정해져 있습니다.")
                return
            why: dict[str, int] = {}
            for sk in targets.skipped:
                why[sk.reason] = why.get(sk.reason, 0) + 1
            detail = " / ".join(f"{n}장: {r}" for r, n in why.items())
            notify(
                f"분석할 수 있는 사진이 없습니다. 외부 전송 조건을 충족한 사진만 AI 에 보낼 수 있습니다 — {detail}. ‘사진 확인’을 체크한 뒤 ‘검토 끝난 사진 전송 허용’을 누르세요."
            )
            return
        if not await ensure_ready() or await state.save() is None:
            return

        def on_update(items: list[BatchItem]) -> None:
            ps["batch"] = items
            batch_view.refresh()

        items = await run_batch(target, generate_one, concurrency=2, max_items=MAX_PHOTOS, on_update=on_update)
        ps["batch"] = items
        failed = len(failed_ids(items))
        skipped_note = f" (전송 조건 미충족 {len(targets.skipped)}장은 제외)" if not retry_only and targets.skipped else ""
        if failed:
            notify(f"일괄 생성 완료: {len(items) - failed}장 성공, {failed}장 실패 (실패한 사진만 다시 시도할 수 있습니다){skipped_note}")
        else:
            notify(f"일괄 생성 완료: {len(items)}장{skipped_note}")
        rerender()

    async def allow_reviewed() -> None:
        ready = [
            p
            for p in state.project.photos
            if not p.ai.sendAllowed
            and p.privacy.status == "CLEARED"
            and p.privacy.checked.faces
            and p.privacy.checked.mail
            and p.privacy.checked.vehiclePlate
            and p.privacy.checked.doorLock
        ]
        if not ready:
            notify("전송 허용으로 바꿀 사진이 없습니다. 먼저 위의 ‘사진 확인’을 체크하세요.")
            return
        if not await confirm(
            f"개인정보 검토(얼굴·우편물·차량번호·도어락)를 마친 사진 {len(ready)}장을 AI 공급자 전송 허용으로 바꿉니다. "
            "전송되는 것은 메타데이터를 제거한 사본이며, 허용은 사진별로 다시 끌 수 있습니다. 계속할까요?"
        ):
            return
        ids = {p.photoId for p in ready}
        state.mutate(
            lambda p: p.model_copy(
                update={
                    "photos": [
                        x.model_copy(update={"ai": x.ai.model_copy(update={"sendAllowed": True})}) if x.photoId in ids else x
                        for x in p.photos
                    ]
                }
            )
        )
        notify(f"{len(ready)}장을 전송 허용으로 바꿨습니다.")
        rerender()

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
        rerender()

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
        rerender()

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
        rerender()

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
        rerender()

    # ---------- 크게 보기 ----------
    with ui.dialog() as lightbox, ui.card().classes("w-full max-w-5xl gap-3 p-4 rounded-xl"):

        @ui.refreshable
        def lightbox_body() -> None:
            photos = _sorted(state)
            idx = next((i for i, p in enumerate(photos) if p.photoId == view_id["id"]), -1)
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
        idx = next((i for i, p in enumerate(photos) if p.photoId == view_id["id"]), -1)
        if idx < 0 or not photos:
            return
        view_id["id"] = photos[(idx + d) % len(photos)].photoId
        lightbox_body.refresh()

    def open_view(pid: str) -> None:
        view_id["id"] = pid
        lightbox_body.refresh()
        lightbox.open()

    def on_key(e: events.KeyEventArguments) -> None:
        if lightbox.value and e.action.keydown:
            if e.key.arrow_left:
                step(-1)
            elif e.key.arrow_right:
                step(1)

    ui.keyboard(on_key=on_key)

    # ---------- 본문 ----------
    photos = _sorted(state)
    ai_ready = bool(ai and ai["enabled"])
    batch_busy = any(b.status in ("running", "pending") for b in batch)
    has_drafts = any(p.ai.draft for p in photos)

    with section(
        f"사진 ({len(photos)}/{MAX_PHOTOS})",
        "해당 매물(호실)의 실제 사진만 사용하세요. 다른 호실 사진, 구조·전망을 바꾸는 생성형 보정 사진은 사용할 수 없습니다. 사진 확인은 아래 안내문에서 한 번만 체크합니다. "
        "사진은 서버에 로그인한 내 계정의 매물로만 저장되며, 다른 사용자는 볼 수 없습니다.",
        mark="photos-section",
    ):
        uploader = ui.upload(multiple=True, auto_upload=True, on_multi_upload=upload).props(
            'accept=".jpg,.jpeg,.png,image/jpeg,image/png" aria-label="사진 파일 선택"'
        )
        uploader.classes("hidden").mark("photo-upload")
        with ui.row().classes("w-full items-center gap-3"):
            pick = button(
                "사진 파일 선택",
                icon="add_photo_alternate",
                variant="outline",
                on_click=lambda: uploader.run_method("pickFiles"),
                marker="photo-pick",
            )
            ui.label("JPG/PNG, 여러 장 가능").classes("text-sm " + theme.MUTED)
            uploading = ui.label("업로드 중…").classes("text-sm " + theme.MUTED)
            uploading.set_visibility(False)
        uploader.on("start", lambda: uploading.set_visibility(True))
        if len(photos) >= MAX_PHOTOS:
            pick.disable()

        update_attestation = photo_attestation(state.project, state.mutate)
        state.listen("photo-attestation", lambda: update_attestation(state.project))

        if ai and ai["enabled"] and not ai["keyConfigured"]:
            with alert("warning"):
                ui.label(
                    "선택한 AI 공급자의 API 키가 저장되어 있지 않습니다. 설정 > AI 사진 설명에서 API 키를 저장하세요. 수동 편집은 계속할 수 있습니다."
                ).classes("text-sm")
                link("설정에서 API 키 저장", "/settings")
        with ui.row().classes("w-full items-center gap-3"):
            b1 = button(
                "사진 AI 분석 (공간·자막 초안 일괄 생성)", variant="outline", on_click=lambda: batch_generate(False), marker="ai-batch"
            )
            b1.set_enabled(ai_ready and not batch_busy)
            if not ai_ready:
                b1.tooltip("설정에서 AI 사진 설명을 켜세요")
            if failed_ids(batch) and not batch_busy:
                button(f"실패한 사진만 다시 시도 ({len(failed_ids(batch))})", variant="outline", on_click=lambda: batch_generate(True))
            button("AI 초안 일괄 적용", variant="outline", on_click=apply_all, marker="ai-apply-all").set_enabled(
                has_drafts and not batch_busy
            )
            if any(p.ai.draft and p.ai.draft.needsReview and not p.caption.strip() for p in photos):
                button("확인 필요 초안까지 모두 적용", variant="outline", on_click=apply_all_including_review).set_enabled(
                    not batch_busy
                ).tooltip("AI 가 ‘확인 필요’로 표시한 초안의 사유를 확인한 뒤 한꺼번에 적용합니다")
            allow = button("검토 끝난 사진 전송 허용", variant="outline", on_click=allow_reviewed, marker="ai-allow")
            allow.set_enabled(not batch_busy and any(not p.ai.sendAllowed for p in photos))
            allow.tooltip("‘사진 확인’을 마친 사진만 대상입니다")
            if not ai_ready:
                with ui.row().classes("items-baseline gap-1 text-sm " + theme.MUTED):
                    ui.label("AI 사진 설명이 꺼져 있습니다 (")
                    link("설정", "/settings")
                    ui.label("). 수동 편집은 그대로 사용할 수 있습니다.")

            @ui.refreshable
            def batch_view() -> None:
                items: list[BatchItem] = ps.get("batch", [])
                if items:
                    note(f"진행: {sum(1 for b in items if b.status == 'done')}/{len(items)} 완료 · 실패 {len(failed_ids(items))}").mark(
                        "batch-progress"
                    )

            batch_view()
        note(
            "자막·설명이 없는 사진(또는 공간이 ‘기타 실내’인 사진)을 최대 10장, 동시 2건씩 분석합니다. 사진을 보고 공간(거실/욕실 등)도 제안하며, 공간 라벨은 사용자가 정하지 않은(기타 실내) 사진에만 적용됩니다. "
            "‘AI 초안 일괄 적용’은 직접 쓴 자막·정한 공간은 덮어쓰지 않고 ‘확인 필요’ 초안은 적용하지 않습니다. "
            "외부 전송 준비: ① 위의 ‘사진 확인’ 체크 → ② ‘검토 끝난 사진 전송 허용’ → ③ ‘사진 AI 분석’. 개인정보가 보이는 사진은 ‘영상에 사용’을 해제하거나 가린 사본을 올리세요."
        )

        with ui.column().classes("w-full gap-4 mt-3"):
            for p0 in photos:
                _photo_card(
                    state,
                    p0.photoId,
                    cards,
                    runs,
                    editing,
                    ai_ready,
                    rerender,
                    open_view,
                    move,
                    delete,
                    patch,
                    picker,
                    replace_image,
                    upload_masked,
                    generate,
                    apply_caption,
                    apply_label,
                )


def _photo_card(
    state: EditorState,
    pid: str,
    cards: dict[str, Callable[[], None]],
    runs: dict[str, dict[str, str]],
    editing: dict[str, bool],
    ai_ready: bool,
    rerender: Callable[[], None],
    open_view: Callable[[str], None],
    move: Callable[[int, int], None],
    delete: Callable[[str], None],
    patch: Callable[[str, Callable[[Photo], Photo]], None],
    picker: Callable[..., None],
    replace_image: Callable[..., Any],
    upload_masked: Callable[..., Any],
    generate: Callable[[Photo], Any],
    apply_caption: Callable[[Photo], Any],
    apply_label: Callable[[Photo], Any],
) -> None:
    @ui.refreshable
    def card() -> None:
        photos = _sorted(state)
        i = next((k for k, x in enumerate(photos) if x.photoId == pid), -1)
        if i < 0:
            return
        p = photos[i]
        elig = ai_send_eligibility(p)
        run = runs.get(pid)
        d = p.ai.draft
        stale = bool(d and d.imageVersion != image_version_of(p))
        with ui.row().classes("w-full flex-nowrap items-start gap-4 rounded-lg border border-[#e0e3e7] p-4").mark(f"photo-card-{pid}"):
            with (
                ui.element("button")
                .classes("h-40 w-44 shrink-0 cursor-zoom-in overflow-hidden rounded-md bg-neutral-900")
                .props(f'type="button" aria-label="{i + 1}번 사진({p.spaceLabel}) 크게 보기" title="클릭하면 크게 봅니다"')
                .on("click", lambda _=None: open_view(pid))
            ):
                ui.image(photo_url(p.src)).props("fit=contain").classes("h-full w-full")
            with ui.column().classes("min-w-0 flex-1 gap-3"):
                with ui.row().classes("w-full items-center gap-2"):
                    ui.label(f"{i + 1}. {p.photoId}").classes("font-semibold")
                    if i == 0:
                        badge("대표 사진", "info")
                    up = button("▲", variant="outline", small=True, on_click=lambda: move(i, -1)).props(f'aria-label="{i + 1}번 사진 위로"')
                    up.set_enabled(i > 0)
                    dn = button("▼", variant="outline", small=True, on_click=lambda: move(i, 1)).props(
                        f'aria-label="{i + 1}번 사진 아래로"'
                    )
                    dn.set_enabled(i < len(photos) - 1)
                    button("삭제", variant="destructive", small=True, on_click=lambda: delete(pid), marker=f"photo-delete-{pid}")
                    picker("사진 교체", lambda e, ph=p: replace_image(ph, e))
                with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-4 w-full"):
                    with labeled("공간 라벨"):
                        sel = (
                            ui.select(list(SPACE_LABELS), value=p.spaceLabel)
                            .props('outlined dense options-dense aria-label="공간 라벨"')
                            .classes("w-full")
                        )
                        sel.mark(f"photo-space-{pid}")
                        sel.on_value_change(
                            lambda e: patch(pid, lambda x: x.model_copy(update={"spaceLabel": e.value})) if e.value else None
                        )
                    with labeled(f"자막 (영상에 표시{' · AI 작성' if p.ai.captionSource == 'ai' and p.caption else ''})", wide=True):
                        cap = (
                            ui.input(value=p.caption)
                            .props('outlined dense aria-label="자막"')
                            .classes("w-full")
                            .mark(f"photo-caption-{pid}")
                        )
                        cap.on_value_change(
                            lambda e: patch(
                                pid,
                                lambda x: x.model_copy(
                                    update={"caption": e.value or "", "ai": x.ai.model_copy(update={"captionSource": "manual"})}
                                ),
                            )
                        )
                    with labeled("설명 (편집 화면 전용, 직접 작성)", wide=True):
                        ui.input(value=p.description).props('outlined dense aria-label="설명"').classes("w-full").on_value_change(
                            lambda e: patch(pid, lambda x: x.model_copy(update={"description": e.value or ""}))
                        )
                with ui.row().classes("w-full items-center gap-3"):

                    def use_changed(e: Any) -> None:
                        patch(pid, lambda x: x.model_copy(update={"useInVideo": bool(e.value)}))
                        card.refresh()

                    ui.checkbox("영상에 사용", value=p.useInVideo, on_change=use_changed).props("dense").classes("text-sm").mark(
                        f"photo-use-{pid}"
                    )
                    if not p.useInVideo:
                        badge("영상에서 제외", "muted")
                    elif is_photo_confirmed(p):
                        badge("확인됨", "success")
                    else:
                        badge("확인 전 (위의 ‘사진 확인’)", "warning")

                with ui.column().classes("w-full gap-2 rounded-lg border border-dashed border-[#2256bb]/40 bg-[#2256bb]/5 p-3 my-1"):
                    ui.label("AI 사진 설명 (초안)").classes("text-sm font-semibold")
                    with ui.row().classes("w-full items-center gap-3"):
                        ui.checkbox(
                            "이 사진을 AI 공급자에 전송 허용 (메타데이터 제거한 사본)",
                            value=p.ai.sendAllowed,
                            on_change=lambda e: (
                                patch(pid, lambda x: x.model_copy(update={"ai": x.ai.model_copy(update={"sendAllowed": bool(e.value)})})),
                                card.refresh(),
                            ),
                        ).props("dense").classes("text-sm").mark(f"photo-send-{pid}")
                        picker("가린 사본(선택)", lambda e, ph=p: upload_masked(ph, e))
                        if p.ai.maskedSrc:
                            ui.checkbox(
                                "가린 사본을 검토함",
                                value=p.ai.maskedReviewed,
                                on_change=lambda e: (
                                    patch(
                                        pid,
                                        lambda x: x.model_copy(update={"ai": x.ai.model_copy(update={"maskedReviewed": bool(e.value)})}),
                                    ),
                                    card.refresh(),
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
                                    card.refresh(),
                                ),
                            )
                    if not elig.ok:
                        note(f"전송 불가: {elig.reason}")
                    else:
                        note(f"전송 가능 ({'가린 사본' if elig.source == 'masked' else '원본에서 만든 처리 사본'})")
                    with ui.row().classes("w-full items-center gap-2"):
                        running = bool(run and run["state"] == "running")
                        gen = button(
                            "생성 중…" if running else "다시 생성" if d else "AI 설명 생성",
                            small=True,
                            on_click=lambda ph=p: generate(ph),
                            marker=f"ai-generate-{pid}",
                        )
                        gen.set_enabled(ai_ready and elig.ok and not running)
                        if running:
                            gen.props("loading")
                        if not ai_ready:
                            gen.tooltip("설정에서 AI 사진 설명을 켜세요")
                        if d:

                            def toggle_edit() -> None:
                                editing[pid] = not editing.get(pid)
                                card.refresh()

                            button("편집 닫기" if editing.get(pid) else "편집", variant="outline", small=True, on_click=toggle_edit)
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
                                    card.refresh(),
                                ),
                            )
                    if run and run.get("message"):
                        warn_text(run["message"]).mark(f"ai-run-message-{pid}")
                    if d:
                        _draft_box(state, p, d, stale, bool(editing.get(pid)), apply_label)

    cards[pid] = card.refresh
    card()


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
