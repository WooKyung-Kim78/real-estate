from __future__ import annotations

from realestate.lib.issues import split_issues
from realestate.lib.photo_attestation import clear_photo_confirmation
from realestate.lib.samples import sample_project
from realestate.lib.validate import validate_listing_for_export


def test_repeated_photo_issues_are_merged_and_approval_steps_separated():
    base = sample_project()
    p = base.model_copy(
        update={
            "listing": base.listing.model_copy(update={"isTestData": False}),
            "photos": clear_photo_confirmation(base).photos,
            "approval": None,
        }
    )
    raw = validate_listing_for_export(p).blockingErrors
    assert len([e for e in raw if e.code == "PHOTO_NOT_ACTUAL"]) == len(base.photos)
    blocking, approval = split_issues(raw)
    assert len([e for e in blocking if e.code == "PHOTO_CONFIRM"]) == 1
    assert not any(e.code.startswith("PHOTO_") and e.code != "PHOTO_CONFIRM" for e in blocking)
    assert [e.code for e in approval] == ["NOT_APPROVED"]
    assert "NOT_APPROVED" not in [e.code for e in blocking]


def test_validation_result_itself_is_not_merged():
    base = sample_project()
    p = base.model_copy(update={"photos": clear_photo_confirmation(base).photos})
    raw = validate_listing_for_export(p).blockingErrors
    split_issues(raw)
    assert validate_listing_for_export(p).blockingErrors == raw
