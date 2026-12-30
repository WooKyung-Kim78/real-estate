import type { Issue } from './validate';

/** 승인 단계에서 해결하는 항목. 데이터 수정이 필요한 ‘차단 사유’와 구분해 보여 준다. */
export const APPROVAL_STEP_CODES = ['NOT_APPROVED', 'APPROVAL_INVALIDATED', 'APPROVER_MISMATCH'];

/** 사진 확인 한 번으로 해결되는 코드. 사진별로 나오면 같은 말이 반복되므로 하나의 카드로 합친다. */
const PHOTO_CONFIRM_CODES = ['PHOTO_NOT_ACTUAL', 'PHOTO_RIGHTS', 'PHOTO_PRIVACY_PENDING', 'PHOTO_PRIVACY_INCOMPLETE'];
const PHOTO_PREFIX = /^사진 [^:]+: /;

/** 사진별로 반복되는 차단 사유를 합친다. 합쳐도 원래 검증 결과(blockingErrors)는 바뀌지 않는다. */
export function groupIssues(issues: Issue[]): Issue[] {
  const out: Issue[] = [];
  const confirm = issues.filter((i) => PHOTO_CONFIRM_CODES.includes(i.code));
  if (confirm.length) {
    const ids = new Set(confirm.map((i) => i.field ?? ''));
    out.push({
      code: 'PHOTO_CONFIRM',
      field: 'photos',
      message: `사진 ${ids.size}장의 확인이 끝나지 않았습니다. 사진 탭 위쪽의 ‘사진 확인’ 안내문을 읽고 한 번만 체크하세요.`,
    });
  }
  const byCode = new Map<string, Issue[]>();
  for (const i of issues) {
    if (PHOTO_CONFIRM_CODES.includes(i.code)) continue;
    if (i.field?.startsWith('photos.')) byCode.set(i.code, [...(byCode.get(i.code) ?? []), i]);
    else out.push(i);
  }
  for (const [code, list] of byCode) {
    out.push(list.length === 1 ? list[0] : { code, field: 'photos', message: `사진 ${list.length}장: ${list[0].message.replace(PHOTO_PREFIX, '')} (${list.map((i) => i.field!.slice('photos.'.length)).join(', ')})` });
  }
  return out;
}

export function splitIssues(blockingErrors: Issue[]) {
  return {
    blocking: groupIssues(blockingErrors.filter((e) => !APPROVAL_STEP_CODES.includes(e.code))),
    approval: blockingErrors.filter((e) => APPROVAL_STEP_CODES.includes(e.code)),
  };
}
