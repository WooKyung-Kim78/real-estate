from __future__ import annotations

from typing import NamedTuple

from .validate import Issue

# 승인 단계에서 해결하는 항목. 데이터 수정이 필요한 ‘차단 사유’와 구분해 보여 준다.
APPROVAL_STEP_CODES = ["NOT_APPROVED", "APPROVAL_INVALIDATED", "APPROVER_MISMATCH"]

# 사진 확인 한 번으로 해결되는 코드. 사진별로 나오면 같은 말이 반복되므로 하나의 카드로 합친다.
_PHOTO_CONFIRM_CODES = ["PHOTO_NOT_ACTUAL", "PHOTO_RIGHTS", "PHOTO_PRIVACY_PENDING", "PHOTO_PRIVACY_INCOMPLETE"]
_PHOTO_PREFIX = "사진 "


def _strip_photo_prefix(message: str) -> str:
    """‘사진 <id>: ’ 로 시작하면 그 머리말을 뺀다 (정규식 /^사진 [^:]+: /)"""
    if message.startswith(_PHOTO_PREFIX):
        colon = message.find(":", len(_PHOTO_PREFIX))
        if colon > len(_PHOTO_PREFIX) and message[colon + 1 : colon + 2] == " ":
            return message[colon + 2 :]
    return message


def group_issues(issues: list[Issue]) -> list[Issue]:
    """사진별로 반복되는 차단 사유를 합친다. 합쳐도 원래 검증 결과(blockingErrors)는 바뀌지 않는다."""
    out: list[Issue] = []
    confirm = [i for i in issues if i.code in _PHOTO_CONFIRM_CODES]
    if confirm:
        ids = {i.field or "" for i in confirm}
        out.append(
            Issue(
                code="PHOTO_CONFIRM",
                field="photos",
                message=f"사진 {len(ids)}장의 확인이 끝나지 않았습니다. 사진 탭 위쪽의 ‘사진 확인’ 안내문을 읽고 한 번만 체크하세요.",
            )
        )
    by_code: dict[str, list[Issue]] = {}
    for i in issues:
        if i.code in _PHOTO_CONFIRM_CODES:
            continue
        if i.field and i.field.startswith("photos."):
            by_code.setdefault(i.code, []).append(i)
        else:
            out.append(i)
    for code, lst in by_code.items():
        if len(lst) == 1:
            out.append(lst[0])
        else:
            fields = ", ".join((i.field or "")[len("photos.") :] for i in lst)
            out.append(Issue(code=code, field="photos", message=f"사진 {len(lst)}장: {_strip_photo_prefix(lst[0].message)} ({fields})"))
    return out


class SplitIssues(NamedTuple):
    blocking: list[Issue]
    approval: list[Issue]


def split_issues(blocking_errors: list[Issue]) -> SplitIssues:
    return SplitIssues(
        blocking=group_issues([e for e in blocking_errors if e.code not in APPROVAL_STEP_CODES]),
        approval=[e for e in blocking_errors if e.code in APPROVAL_STEP_CODES],
    )
