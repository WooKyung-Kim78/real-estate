from __future__ import annotations

from realestate.lib.photo_attestation import attestation_state, clear_photo_confirmation, confirm_all_photos, is_photo_confirmed
from realestate.lib.samples import sample_project
from realestate.lib.schema import Project
from realestate.lib.validate import validate_listing_for_export


def unconfirmed(p: Project) -> Project:
    return clear_photo_confirmation(p.model_copy(update={"photos": [x.model_copy(update={"generativeEdited": False}) for x in p.photos]}))


def photo_codes(p: Project) -> list[str]:
    return [e.code for e in validate_listing_for_export(p).blockingErrors if e.code.startswith("PHOTO_")]


def test_single_confirmation_fills_all_photo_fields():
    before = unconfirmed(sample_project())
    assert attestation_state(before).checked is False
    assert {"PHOTO_NOT_ACTUAL", "PHOTO_RIGHTS", "PHOTO_PRIVACY_PENDING"} <= set(photo_codes(before))
    after = confirm_all_photos(before, "김가상", "2026-12-30")
    state = attestation_state(after)
    assert state.checked is True
    assert state.total == len(after.photos)
    assert state.confirmed == len(after.photos)
    assert photo_codes(after) == []
    assert after.photos[0].privacy.reviewedBy == "김가상"
    assert "2026-12-30" in after.photos[0].rights.basis


def test_clearing_confirmation_blocks_publish_again():
    confirmed = confirm_all_photos(unconfirmed(sample_project()), "김가상", "2026-12-30")
    cleared = clear_photo_confirmation(confirmed)
    assert attestation_state(cleared).checked is False
    assert len(photo_codes(cleared)) > 0


def test_photo_added_after_confirmation_breaks_checked_state():
    confirmed = confirm_all_photos(unconfirmed(sample_project()), "김가상", "2026-12-30")
    first = confirmed.photos[0].model_copy(update={"photoId": "new-1", "order": 99})
    extra = clear_photo_confirmation(confirmed.model_copy(update={"photos": [first]})).photos[0]
    p = confirmed.model_copy(update={"photos": [*confirmed.photos, extra]})
    assert is_photo_confirmed(extra) is False
    assert attestation_state(p).checked is False
    assert "PHOTO_NOT_ACTUAL" in photo_codes(p)


def test_flagged_photos_block_bulk_confirmation_until_excluded():
    base = unconfirmed(sample_project())
    photos = []
    for i, x in enumerate(base.photos):
        if i == 0:
            x = x.model_copy(update={"privacy": x.privacy.model_copy(update={"status": "ISSUES_FOUND"})})
        elif i == 1:
            x = x.model_copy(update={"generativeEdited": True})
        photos.append(x)
    flagged = base.model_copy(update={"photos": photos})
    assert len(attestation_state(flagged).blocked) == 2
    assert confirm_all_photos(flagged, "김가상", "2026-12-30") is flagged
    excluded = flagged.model_copy(
        update={"photos": [x.model_copy(update={"useInVideo": False}) if i < 2 else x for i, x in enumerate(flagged.photos)]}
    )
    assert attestation_state(excluded).blocked == []
    assert attestation_state(confirm_all_photos(excluded, "김가상", "2026-12-30")).checked is True


def test_no_video_photos_is_not_checked():
    none = sample_project().model_copy(update={"photos": []})
    state = attestation_state(none)
    assert state.total == 0
    assert state.checked is False
