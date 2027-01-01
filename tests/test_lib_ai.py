import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime

from realestate.lib.ai.batch import BATCH_DEFAULTS, failed_ids, run_batch
from realestate.lib.ai.guard import (
    ai_privacy_eligibility,
    ai_send_eligibility,
    allow_photo_send,
    apply_draft_result,
    apply_draft_to_caption,
    edit_draft,
    guard_caption_result,
    image_version_of,
    make_draft,
    parse_model_json,
    select_batch_targets,
)
from realestate.lib.ai.types import CaptionError, PhotoCaptionResult
from realestate.lib.approval import changed_versions, create_approval, invalidate_approval_if_changed
from realestate.lib.samples import sample_project
from realestate.lib.schema import Photo, Project
from realestate.lib.validate import validate_listing_for_export

GOOD: dict[str, object] = {
    "caption": "싱크대 옆으로 이어지는 조리대",
    "description": "주방 싱크대 옆으로 조리대가 이어져 있습니다.",
    "needsReview": False,
    "reviewReason": None,
    "spaceLabel": None,
    "noteFactsUsed": [],
}
good = PhotoCaptionResult.model_validate(GOOD)


def with_ai(p: Project, photo_id: str, fn: Callable[[Photo], Photo]) -> Project:
    return p.model_copy(update={"photos": [fn(x) if x.photoId == photo_id else x for x in p.photos]})


def ai_project() -> Project:
    """p1 을 외부 전송 가능 상태(이미지 해시 기록 + 전송 허용)로 만든 프로젝트 (승인 없음)"""
    return with_ai(
        sample_project(approved=False),
        "p1",
        lambda x: x.model_copy(update={"sha256": "hash-v1", "ai": x.ai.model_copy(update={"sendAllowed": True})}),
    )


def draft_for(p: Project, **over: object):
    return make_draft(
        good.model_copy(update=over),
        provider="openai",
        model="m",
        image_version=image_version_of(p.photos[0]),
        now=datetime(2026, 12, 29, tzinfo=UTC),
    )


def request_of(p: Project) -> tuple[str, str]:
    return "p1", image_version_of(p.photos[0])


class TestModelResponseValidation:
    def test_passes_valid_structure_and_allows_code_fence(self) -> None:
        assert parse_model_json(json.dumps(GOOD)) == good
        assert parse_model_json("```json\n" + json.dumps(GOOD) + "\n```").caption == good.caption

    def test_rejects_invalid_json_and_format_violations_as_invalid_response(self) -> None:
        def bad(raw: str) -> str | None:
            try:
                parse_model_json(raw)
            except CaptionError as e:
                return e.code
            return None

        assert bad("이건 JSON 이 아닙니다") == "INVALID_RESPONSE"
        assert bad(json.dumps({**GOOD, "caption": "가" * 31})) == "INVALID_RESPONSE"  # 30자 초과
        assert bad(json.dumps({**GOOD, "caption": "조리대가 있습니다. 싱크대도 있습니다."})) == "INVALID_RESPONSE"  # 두 문장
        assert bad(json.dumps({**GOOD, "description": "하나입니다. 둘입니다. 셋입니다."})) == "INVALID_RESPONSE"
        assert bad(json.dumps({**GOOD, "caption": "kitchen counter"})) == "INVALID_RESPONSE"  # 한국어 아님
        assert bad(json.dumps({**GOOD, "needsReview": "no"})) == "INVALID_RESPONSE"
        assert bad(json.dumps({**GOOD, "extra": 1})) == "INVALID_RESPONSE"
        assert bad(json.dumps({"caption": GOOD["caption"]})) == "INVALID_RESPONSE"

    def test_allows_exactly_thirty_characters(self) -> None:
        assert parse_model_json(json.dumps({**GOOD, "caption": "가" * 30})).caption == "가" * 30

    def test_forces_needs_review_when_photo_cannot_confirm_info(self) -> None:
        r = guard_caption_result(good.model_copy(update={"caption": "남향 거실에 채광이 좋습니다"}))
        assert r.needsReview is True
        assert r.reviewReason
        assert guard_caption_result(good).needsReview is False


class TestManualDescriptionPreserved:
    def test_saving_draft_keeps_manual_caption_and_description(self) -> None:
        p0 = with_ai(ai_project(), "p1", lambda x: x.model_copy(update={"caption": "직접 쓴 자막", "description": "직접 쓴 설명"}))
        r = apply_draft_result(p0, *request_of(p0), draft_for(p0))
        assert r.applied is True
        p1 = r.project.photos[0]
        assert p1.caption == "직접 쓴 자막"
        assert p1.description == "직접 쓴 설명"
        assert p1.ai.draft is not None and p1.ai.draft.caption == good.caption

    def test_apply_to_caption_does_not_overwrite_without_confirmation_and_changes_only_caption(self) -> None:
        p = with_ai(ai_project(), "p1", lambda x: x.model_copy(update={"caption": "직접 쓴 자막", "description": "직접 쓴 설명"}))
        p = apply_draft_result(p, *request_of(p), draft_for(p)).project
        blocked = apply_draft_to_caption(p, "p1")
        assert blocked.error == "EXISTING_CAPTION"
        assert blocked.project.photos[0].caption == "직접 쓴 자막"
        ok = apply_draft_to_caption(p, "p1", overwrite_existing=True).project
        assert ok.photos[0].caption == good.caption
        assert ok.photos[0].description == "직접 쓴 설명"
        assert ok.photos[0].ai.captionSource == "ai"
        # 매물 정보·비교 카드·사무소(필수표시)는 수정되지 않는다
        assert ok.listing == p.listing
        assert ok.comparison == p.comparison
        assert ok.office == p.office

    def test_needs_review_draft_requires_confirmation_and_forbidden_phrase_blocked(self) -> None:
        p = ai_project()
        p = apply_draft_result(p, *request_of(p), draft_for(p, needsReview=True, reviewReason="불확실")).project
        assert apply_draft_to_caption(p, "p1").error == "REVIEW_REQUIRED"
        assert apply_draft_to_caption(p, "p1", review_confirmed=True).error is None
        bad = apply_draft_result(ai_project(), *request_of(p), draft_for(p, caption="주변 최저가 거실"))
        assert apply_draft_to_caption(bad.project, "p1", review_confirmed=True).error == "FORBIDDEN_PHRASE"

    def test_draft_edit_cannot_exceed_thirty_characters(self) -> None:
        p = ai_project()
        p = apply_draft_result(p, *request_of(p), draft_for(p)).project
        assert edit_draft(p, "p1", caption="가" * 31).error
        e = edit_draft(p, "p1", caption="넓은 거실 전경")
        draft = e.project.photos[0].ai.draft
        assert draft is not None and (draft.caption, draft.edited) == ("넓은 거실 전경", True)


class TestReplacedPhotoDiscarded:
    def test_discards_draft_when_image_version_differs(self) -> None:
        p0 = ai_project()
        photo_id, version = request_of(p0)
        draft = draft_for(p0)
        replaced = with_ai(p0, "p1", lambda x: x.model_copy(update={"sha256": "hash-v2"}))
        r = apply_draft_result(replaced, photo_id, version, draft)
        assert r.applied is False
        assert r.reason == "PHOTO_REPLACED"
        assert r.project.photos[0].ai.draft is None
        # 사진이 삭제된 경우
        gone = apply_draft_result(p0.model_copy(update={"photos": p0.photos[1:]}), photo_id, version, draft)
        assert (gone.applied, gone.reason) == (False, "PHOTO_NOT_FOUND")

    def test_rejects_caption_apply_when_photo_replaced_after_draft(self) -> None:
        p = ai_project()
        p = apply_draft_result(p, *request_of(p), draft_for(p)).project
        replaced = with_ai(p, "p1", lambda x: x.model_copy(update={"sha256": "hash-v2"}))
        assert apply_draft_to_caption(replaced, "p1").error == "DRAFT_STALE"


class TestApprovalInvalidation:
    def test_draft_save_keeps_approval_but_caption_apply_invalidates(self) -> None:
        start = ai_project()
        s = start.model_copy(update={"approval": create_approval(start, start.office.brokerName)})
        assert changed_versions(s) == []
        assert validate_listing_for_export(s).blockingErrors == []

        with_draft = apply_draft_result(s, *request_of(s), draft_for(s)).project
        assert changed_versions(with_draft) == []  # 초안만으로는 무효가 되지 않음
        assert invalidate_approval_if_changed(with_draft).approval is not None

        applied = apply_draft_to_caption(with_draft, "p1").project
        assert changed_versions(applied) == ["photos"]
        q = invalidate_approval_if_changed(applied)
        assert q.approval is None
        assert "NOT_APPROVED" in [e.code for e in validate_listing_for_export(q).blockingErrors]
        # 재검토·재승인 후에는 다시 게시 가능
        reapproved = q.model_copy(update={"approval": create_approval(q, q.office.brokerName)})
        assert validate_listing_for_export(reapproved).blockingErrors == []


class TestSendEligibility:
    @staticmethod
    def photo(over: Callable[[Photo], Photo]) -> Photo:
        return over(sample_project().photos[0])

    def test_only_allowed_and_privacy_reviewed_photos_can_be_sent(self) -> None:
        photo = self.photo
        assert ai_send_eligibility(photo(lambda x: x)).ok is False  # 기본 불허
        assert ai_send_eligibility(photo(lambda x: x.model_copy(update={"ai": x.ai.model_copy(update={"sendAllowed": True})}))).ok is True
        pending = photo(
            lambda x: x.model_copy(
                update={"ai": x.ai.model_copy(update={"sendAllowed": True}), "privacy": x.privacy.model_copy(update={"status": "PENDING"})}
            )
        )
        assert ai_send_eligibility(pending).ok is False
        door = photo(
            lambda x: x.model_copy(
                update={
                    "ai": x.ai.model_copy(update={"sendAllowed": True}),
                    "privacy": x.privacy.model_copy(update={"checked": x.privacy.checked.model_copy(update={"doorLock": False})}),
                }
            )
        )
        assert ai_send_eligibility(door).ok is False

    def test_exposed_photo_needs_reviewed_masked_copy_and_masked_copy_is_sent(self) -> None:
        def exposed(masked: bool, reviewed: bool) -> Photo:
            return self.photo(
                lambda x: x.model_copy(
                    update={
                        "privacy": x.privacy.model_copy(update={"status": "ISSUES_FOUND"}),
                        "ai": x.ai.model_copy(
                            update={"sendAllowed": True, "maskedSrc": "local-media/m.png" if masked else None, "maskedReviewed": reviewed}
                        ),
                    }
                )
            )

        assert ai_send_eligibility(exposed(False, False)).ok is False
        assert ai_send_eligibility(exposed(True, False)).ok is False
        e = ai_send_eligibility(exposed(True, True))
        assert (e.ok, e.source, e.src) == (True, "masked", "local-media/m.png")

    def test_consent_dialog_records_send_allowed_only_for_privacy_reviewed_photos(self) -> None:
        """사진별 체크 대신 동의 창이 sendAllowed 를 켠다. 동의 창은 개인정보 검토를 대신하지 못한다."""
        p = sample_project(approved=False)
        assert not any(x.ai.sendAllowed for x in p.photos)  # 기본은 불허
        assert ai_privacy_eligibility(p.photos[0]).ok is True and ai_send_eligibility(p.photos[0]).ok is False
        pending = with_ai(p, "p2", lambda x: x.model_copy(update={"privacy": x.privacy.model_copy(update={"status": "PENDING"})}))
        allowed = allow_photo_send(pending, ["p1", "p2"])
        by_id = {x.photoId: x for x in allowed.photos}
        assert by_id["p1"].ai.sendAllowed is True and ai_send_eligibility(by_id["p1"]).ok is True
        assert by_id["p2"].ai.sendAllowed is False  # 개인정보 검토가 끝나지 않은 사진은 동의해도 허용되지 않는다
        assert by_id["p3"].ai.sendAllowed is False  # 요청하지 않은 사진은 그대로
        assert changed_versions(allowed) == []  # 전송 허용 표시는 승인 대상이 아니다

    def test_batch_targets_before_consent_look_at_privacy_only(self) -> None:
        p = sample_project(approved=False)
        assert select_batch_targets(p.photos).ids == []  # 동의 전에는 전송 조건 미충족
        before = select_batch_targets(p.photos, consent_pending=True)
        assert before.ids[:2] == ["p1", "p2"] and not before.skipped


class TestBatch:
    async def test_two_concurrent_max_ten_and_retry_only_failed(self) -> None:
        active = 0
        peak = 0
        calls: list[str] = []
        fail = {"i3", "i7"}

        async def worker(id_: str) -> None:
            nonlocal active, peak
            calls.append(id_)
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.005)
            active -= 1
            if id_ in fail:
                raise RuntimeError("boom")

        ids = [f"i{i}" for i in range(12)]
        items = await run_batch(ids, worker)
        assert len(items) == BATCH_DEFAULTS.max
        assert peak == 2
        assert failed_ids(items) == ["i3", "i7"]
        assert next(i for i in items if i.id == "i3").error == "boom"
        fail.clear()
        calls.clear()
        retry = await run_batch(failed_ids(items), worker)
        assert sorted(calls) == ["i3", "i7"]
        assert failed_ids(retry) == []

    def test_targets_are_only_photos_without_text_or_draft_that_can_be_sent(self) -> None:
        p = sample_project()
        allowed = {"p1", "p2", "p3", "p4"}

        def tweak(x: Photo) -> Photo:
            if x.photoId in allowed:
                x = x.model_copy(update={"ai": x.ai.model_copy(update={"sendAllowed": True})})
            if x.photoId == "p2":
                return x.model_copy(update={"caption": "직접 쓴 자막"})
            if x.photoId == "p3":
                return x.model_copy(update={"description": "직접 쓴 설명"})
            return x

        p = p.model_copy(update={"photos": [tweak(x) for x in p.photos]})
        t = select_batch_targets(p.photos)
        assert t.ids == ["p1", "p4"]
        assert len(t.skipped) > 0
        assert select_batch_targets(p.photos, 1).ids == ["p1"]
