from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, NamedTuple

from pydantic import ValidationError

from ..ad_phrases import scan_ad_text
from ..jsutil import js_regex, js_trim
from ..schema import Photo, Project
from .types import CAPTION_MAX_CHARS, AiDraft, CaptionError, PhotoCaptionResult

_CODE_FENCE = js_regex(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
# 사진만으로 확인할 수 없는 정보(면적·방향·수리·채광·옵션·가격 등)
_RISKY = js_regex(
    r"\d+\s*(㎡|평)|[동서남북]향|리모델링|올수리|수리|채광|풀\s*옵션|옵션|시세|가격|급매|최저|즉시\s*입주|입주\s*가능|도보|역세권"
)


def image_version_of(photo: Photo) -> str:
    """이미지 버전: 전송에 쓰는 파일(가린 사본이 있으면 사본)의 해시. 사진이 교체되면 달라진다."""
    original = photo.src if photo.sha256 is None else photo.sha256
    if photo.ai.maskedSrc:
        return f"{original}+{photo.ai.maskedSrc if photo.ai.maskedSha256 is None else photo.ai.maskedSha256}"
    return original


@dataclass
class SendEligibility:
    ok: bool
    source: Literal["original", "masked"] | None = None
    src: str | None = None
    reason: str | None = None


def ai_privacy_eligibility(photo: Photo) -> SendEligibility:
    """개인정보 조건만 본 외부 전송 가능 여부: 검토가 끝난 사진(또는 노출이 있으면 검토한 가린 사본). 사용자의 전송 동의(sendAllowed)는 보지 않는다."""
    c = photo.privacy.checked
    all_checked = c.faces and c.mail and c.vehiclePlate and c.doorLock
    if photo.privacy.status == "CLEARED" and all_checked:
        return SendEligibility(True, source="masked" if photo.ai.maskedSrc else "original", src=photo.ai.maskedSrc or photo.src)
    if photo.privacy.status == "ISSUES_FOUND":
        if photo.ai.maskedSrc and photo.ai.maskedReviewed:
            return SendEligibility(True, source="masked", src=photo.ai.maskedSrc)
        return SendEligibility(False, reason="개인정보 노출이 있는 사진은 가린 사본을 올리고 검토해야 전송할 수 있습니다")
    return SendEligibility(False, reason="개인정보 검토가 끝나지 않았습니다")


def ai_send_eligibility(photo: Photo) -> SendEligibility:
    """외부 전송 가능 여부: 개인정보 검토가 끝났고 사용자가 전송을 허용한 사진만. 서버는 이 검사를 항상 다시 한다."""
    if not photo.ai.sendAllowed:
        return SendEligibility(False, reason="이 사진의 외부 전송을 허용하지 않았습니다")
    return ai_privacy_eligibility(photo)


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


def _json_loads(text: str) -> Any:
    # JSON.parse 는 NaN·Infinity 를 받아들이지 않는다
    return json.loads(text, parse_constant=_reject_constant)


def parse_json_text(raw: str) -> Any:
    """모델이 코드 펜스나 설명 문장으로 감싸 보낸 JSON 도 읽는다. 실패하면 INVALID_RESPONSE."""
    text = js_trim(raw)
    fence = _CODE_FENCE.match(text)
    if fence:
        text = fence.group(1)
    try:
        return _json_loads(text)
    except ValueError:
        # 앞뒤에 설명이 붙은 경우: 첫 ‘{’ 부터 마지막 ‘}’ 까지를 다시 시도한다
        a = text.find("{")
        b = text.rfind("}")
        if a >= 0 and b > a:
            try:
                return _json_loads(text[a : b + 1])
            except ValueError:
                pass
        raise CaptionError("INVALID_RESPONSE", "json-parse") from None


def parse_model_json(raw: str) -> PhotoCaptionResult:
    data = parse_json_text(raw)
    try:
        return PhotoCaptionResult.model_validate(data, strict=True)
    except ValidationError as e:
        paths = ",".join(".".join(str(p) for p in err["loc"]) or "(root)" for err in e.errors())
        raise CaptionError("INVALID_RESPONSE", f"schema: {paths}") from None


def guard_caption_result(r: PhotoCaptionResult) -> PhotoCaptionResult:
    """사진만으로 확인할 수 없는 정보가 섞이면 사람이 검토하도록 표시한다."""
    if r.needsReview or not (_RISKY.search(r.caption) or _RISKY.search(r.description)):
        return r
    return r.model_copy(
        update={
            "needsReview": True,
            "reviewReason": r.reviewReason
            if r.reviewReason is not None
            else "사진만으로 확인할 수 없는 정보(면적·방향·수리·채광·옵션·가격 등)가 포함되었을 수 있습니다",
        }
    )


def _iso(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    u = now.astimezone(UTC)
    return f"{u:%Y-%m-%dT%H:%M:%S}.{u.microsecond // 1000:03d}Z"


def make_draft(
    r: PhotoCaptionResult, *, provider: str, model: str, image_version: str, now: datetime, allowed_facts: list[str] | None = None
) -> AiDraft:
    # 제공한 목록에 있는 문장만 ‘메모에서 가져온 사실’로 인정한다 (모델이 지어낸 문장은 버린다)
    allowed = set(allowed_facts or [])
    used = [f for f in r.noteFactsUsed if f in allowed]
    g = guard_caption_result(r.model_copy(update={"noteFactsUsed": used}))
    # 메모 정보는 사진으로 확인된 사실이 아니므로 사람이 확인한 뒤에만 적용하게 한다
    if used and not g.needsReview:
        g = g.model_copy(
            update={"needsReview": True, "reviewReason": "중개사 메모 정보가 포함되어 있습니다. 메모 내용이 사실인지 확인하세요"}
        )
    return AiDraft(
        caption=g.caption,
        description=g.description,
        needsReview=g.needsReview,
        reviewReason=g.reviewReason,
        spaceLabel=g.spaceLabel,
        noteFactsUsed=g.noteFactsUsed,
        provider=provider,
        model=model,
        imageVersion=image_version,
        generatedAt=_iso(now),
        edited=False,
    )


def _map_photo(p: Project, photo_id: str, fn: Any) -> Project:
    return p.model_copy(update={"photos": [fn(x) if x.photoId == photo_id else x for x in p.photos]})


def _with_ai(x: Photo, **update: Any) -> Photo:
    return x.model_copy(update={"ai": x.ai.model_copy(update=update)})


def allow_photo_send(project: Project, photo_ids: list[str]) -> Project:
    """사용자가 ‘전송 동의하고 분석’ 창에서 확인한 사진에 전송 허용(sendAllowed)을 기록한다.

    개인정보 조건(ai_privacy_eligibility)을 충족하지 못한 사진은 허용하지 않는다 — 동의 창은 개인정보 검토를 대신하지 않는다.
    """
    ids = set(photo_ids)
    return project.model_copy(
        update={
            "photos": [
                _with_ai(x, sendAllowed=True) if x.photoId in ids and not x.ai.sendAllowed and ai_privacy_eligibility(x).ok else x
                for x in project.photos
            ]
        }
    )


@dataclass
class DraftApplyResult:
    project: Project
    applied: bool
    reason: Literal["PHOTO_NOT_FOUND", "PHOTO_REPLACED"] | None = None


def apply_draft_result(project: Project, photo_id: str, requested_image_version: str, draft: AiDraft) -> DraftApplyResult:
    """응답을 프로젝트에 초안으로 저장한다. 요청 당시의 photoId·이미지 버전과 현재 사진이 다르면(응답 전에 교체됨) 폐기한다.

    초안은 photo.ai.draft 에만 들어가며 직접 작성한 자막(caption)·설명(description)은 건드리지 않는다.
    """
    photo = next((p for p in project.photos if p.photoId == photo_id), None)
    if photo is None:
        return DraftApplyResult(project, False, "PHOTO_NOT_FOUND")
    if image_version_of(photo) != requested_image_version or draft.imageVersion != requested_image_version:
        return DraftApplyResult(project, False, "PHOTO_REPLACED")
    return DraftApplyResult(_map_photo(project, photo.photoId, lambda x: _with_ai(x, draft=draft)), True)


@dataclass
class DraftEditResult:
    project: Project
    error: str | None = None


def edit_draft(project: Project, photo_id: str, caption: str | None = None, description: str | None = None) -> DraftEditResult:
    photo = next((p for p in project.photos if p.photoId == photo_id), None)
    if photo is None or photo.ai.draft is None:
        return DraftEditResult(project, "편집할 초안이 없습니다")
    draft = photo.ai.draft
    new_caption = draft.caption if caption is None else caption
    if len(new_caption) > CAPTION_MAX_CHARS:
        return DraftEditResult(project, f"자막은 공백 포함 {CAPTION_MAX_CHARS}자 이하여야 합니다")
    nxt = draft.model_copy(
        update={"caption": new_caption, "description": draft.description if description is None else description, "edited": True}
    )
    return DraftEditResult(_map_photo(project, photo_id, lambda x: _with_ai(x, draft=nxt)))


ApplyCaptionError = Literal["NO_DRAFT", "DRAFT_STALE", "REVIEW_REQUIRED", "EXISTING_CAPTION", "INVALID_CAPTION", "FORBIDDEN_PHRASE"]


@dataclass
class CaptionApplyResult:
    project: Project
    error: ApplyCaptionError | None = None
    detail: str | None = None


def apply_draft_to_caption(
    project: Project, photo_id: str, *, overwrite_existing: bool = False, review_confirmed: bool = False
) -> CaptionApplyResult:
    """‘자막에 적용’: 사용자가 눌렀을 때만 photo.caption 을 바꾼다 (사진 자막 한 곳만 수정, 매물 정보·비교 카드·필수표시는 수정하지 못한다).

    자막이 바뀌면 사진 버전 해시가 달라져 기존 승인이 무효가 되므로 호출 측에서 invalidate_approval_if_changed 를 적용한다.
    """
    photo = next((p for p in project.photos if p.photoId == photo_id), None)
    draft = photo.ai.draft if photo else None
    if photo is None or draft is None:
        return CaptionApplyResult(project, "NO_DRAFT")
    if draft.imageVersion != image_version_of(photo):
        return CaptionApplyResult(project, "DRAFT_STALE")
    if draft.needsReview and not review_confirmed:
        return CaptionApplyResult(project, "REVIEW_REQUIRED", draft.reviewReason)
    caption = js_trim(draft.caption)
    if not caption or len(caption) > CAPTION_MAX_CHARS:
        return CaptionApplyResult(project, "INVALID_CAPTION")
    hits = scan_ad_text(caption, project.listing.verifiedClaims)
    if hits:
        return CaptionApplyResult(project, "FORBIDDEN_PHRASE", hits[0].match)
    if js_trim(photo.caption) and photo.caption != caption and not overwrite_existing:
        return CaptionApplyResult(project, "EXISTING_CAPTION")
    return CaptionApplyResult(
        _map_photo(project, photo_id, lambda x: _with_ai(x, captionSource="ai").model_copy(update={"caption": caption}))
    )


@dataclass
class SkippedPhoto:
    photoId: str
    reason: str


class BatchTargets(NamedTuple):
    ids: list[str]
    skipped: list[SkippedPhoto]


def select_batch_targets(photos: list[Photo], max_count: int = 10, *, consent_pending: bool = False) -> BatchTargets:
    """일괄 분석 대상: 외부 전송 조건을 충족하고, 초안이 없으며, (자막·설명이 없거나 공간 라벨이 정해지지 않은) 사진 (최대 max_count 장).

    consent_pending 이면 사용자의 전송 동의(sendAllowed)는 곧 받을 것으로 보고 개인정보 조건만 본다 (동의 창에서 확인을 받은 뒤 sendAllowed 를 켠다).
    """
    check = ai_privacy_eligibility if consent_pending else ai_send_eligibility
    ids: list[str] = []
    skipped: list[SkippedPhoto] = []
    for p in sorted(photos, key=lambda x: x.order):
        has_text = bool(js_trim(p.caption) or js_trim(p.description))
        if p.ai.draft or (has_text and p.spaceLabel != "기타 실내"):
            continue
        e = check(p)
        if not e.ok:
            skipped.append(SkippedPhoto(p.photoId, e.reason or ""))
        elif len(ids) < max_count:
            ids.append(p.photoId)
    return BatchTargets(ids, skipped)


ApplyLabelError = Literal["NO_DRAFT", "DRAFT_STALE", "NO_LABEL", "EXISTING_LABEL"]


@dataclass
class LabelApplyResult:
    project: Project
    error: ApplyLabelError | None = None


def apply_draft_label(project: Project, photo_id: str, *, overwrite_existing: bool = False) -> LabelApplyResult:
    """‘AI 라벨 적용’: 사용자가 눌렀을 때만 photo.spaceLabel 을 바꾼다. 이미 사용자가 정한 라벨(기타 실내가 아닌 값)은 덮어쓰지 않는다.

    라벨이 바뀌면 사진 버전 해시가 달라져 기존 승인이 무효가 되므로 호출 측에서 invalidate_approval_if_changed 를 적용한다.
    """
    photo = next((p for p in project.photos if p.photoId == photo_id), None)
    draft = photo.ai.draft if photo else None
    if photo is None or draft is None:
        return LabelApplyResult(project, "NO_DRAFT")
    if draft.imageVersion != image_version_of(photo):
        return LabelApplyResult(project, "DRAFT_STALE")
    label = draft.spaceLabel
    if not label:
        return LabelApplyResult(project, "NO_LABEL")
    if photo.spaceLabel != "기타 실내" and photo.spaceLabel != label and not overwrite_existing:
        return LabelApplyResult(project, "EXISTING_LABEL")
    return LabelApplyResult(_map_photo(project, photo_id, lambda x: x.model_copy(update={"spaceLabel": label})))


@dataclass
class BulkApplySummary:
    labels: int = 0
    captions: int = 0
    needsReview: int = 0
    existing: int = 0
    failed: int = 0


class BulkApplyResult(NamedTuple):
    project: Project
    summary: BulkApplySummary


def apply_all_drafts(project: Project, *, include_needs_review: bool = False) -> BulkApplyResult:
    """‘AI 초안 일괄 적용’(사용자가 버튼을 눌렀을 때만): 최신 초안이 있는 사진에 대해
    라벨이 정해지지 않았으면 AI 라벨을, 자막이 비어 있고 ‘확인 필요’가 아닌 초안이면 AI 자막을 적용한다.
    직접 쓴 자막·정한 라벨은 덮어쓰지 않고, ‘확인 필요’ 초안은 건드리지 않아 사진별로 검토하게 한다.
    """
    summary = BulkApplySummary()
    cur = project
    for p in sorted(project.photos, key=lambda x: x.order):
        if p.ai.draft is None or p.ai.draft.imageVersion != image_version_of(p):
            continue
        lab = apply_draft_label(cur, p.photoId)
        if not lab.error:
            cur = lab.project
            summary.labels += 1
        if p.ai.draft.needsReview and not include_needs_review:
            summary.needsReview += 1
            continue
        cap = apply_draft_to_caption(cur, p.photoId, review_confirmed=include_needs_review)
        if not cap.error:
            cur = cap.project
            summary.captions += 1
        elif cap.error == "EXISTING_CAPTION":
            summary.existing += 1
        else:
            summary.failed += 1
    return BulkApplyResult(cur, summary)
