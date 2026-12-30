import { describe, expect, it } from 'vitest';
import { attestationState, clearPhotoConfirmation, confirmAllPhotos, isPhotoConfirmed } from './photoAttestation';
import { sampleProject } from './samples';
import type { Project } from './schema';
import { validateListingForExport } from './validate';

const unconfirmed = (p: Project): Project => clearPhotoConfirmation({ ...p, photos: p.photos.map((x) => ({ ...x, generativeEdited: false })) });
const photoCodes = (p: Project) => validateListingForExport(p).blockingErrors.map((e) => e.code).filter((c) => c.startsWith('PHOTO_'));

describe('사진 일괄 확인', () => {
  it('한 번 확인하면 영상용 사진 전체의 사진별 검증 필드가 채워져 사진 관련 차단이 사라진다', () => {
    const before = unconfirmed(sampleProject());
    expect(attestationState(before).checked).toBe(false);
    expect(photoCodes(before)).toEqual(expect.arrayContaining(['PHOTO_NOT_ACTUAL', 'PHOTO_RIGHTS', 'PHOTO_PRIVACY_PENDING']));
    const after = confirmAllPhotos(before, '김가상', '2026-12-30');
    expect(attestationState(after)).toMatchObject({ checked: true, total: after.photos.length, confirmed: after.photos.length });
    expect(photoCodes(after)).toEqual([]);
    expect(after.photos[0].privacy.reviewedBy).toBe('김가상');
    expect(after.photos[0].rights.basis).toContain('2026-12-30');
  });

  it('확인을 해제하면 모든 사진이 다시 확인 전이 되어 게시가 차단된다', () => {
    const confirmed = confirmAllPhotos(unconfirmed(sampleProject()), '김가상', '2026-12-30');
    const cleared = clearPhotoConfirmation(confirmed);
    expect(attestationState(cleared).checked).toBe(false);
    expect(photoCodes(cleared).length).toBeGreaterThan(0);
  });

  it('확인한 뒤 추가된 사진(확인 전)이 있으면 체크 상태가 풀리고, 확인하지 않은 사진은 차단된다', () => {
    const confirmed = confirmAllPhotos(unconfirmed(sampleProject()), '김가상', '2026-12-30');
    const extra = { ...clearPhotoConfirmation({ ...confirmed, photos: [{ ...confirmed.photos[0], photoId: 'new-1', order: 99 }] }).photos[0] };
    const p = { ...confirmed, photos: [...confirmed.photos, extra] };
    expect(isPhotoConfirmed(extra)).toBe(false);
    expect(attestationState(p).checked).toBe(false);
    expect(photoCodes(p)).toContain('PHOTO_NOT_ACTUAL');
  });

  it('‘노출 있음’ 또는 생성형 보정으로 표시된 영상용 사진이 있으면 일괄 확인을 하지 않고, 영상에서 제외하면 확인할 수 있다', () => {
    const base = unconfirmed(sampleProject());
    const flagged: Project = { ...base, photos: base.photos.map((x, i) => (i === 0 ? { ...x, privacy: { ...x.privacy, status: 'ISSUES_FOUND' as const } } : i === 1 ? { ...x, generativeEdited: true } : x)) };
    expect(attestationState(flagged).blocked).toHaveLength(2);
    expect(confirmAllPhotos(flagged, '김가상', '2026-12-30')).toBe(flagged);
    const excluded: Project = { ...flagged, photos: flagged.photos.map((x, i) => (i < 2 ? { ...x, useInVideo: false } : x)) };
    expect(attestationState(excluded).blocked).toEqual([]);
    expect(attestationState(confirmAllPhotos(excluded, '김가상', '2026-12-30')).checked).toBe(true);
  });

  it('영상용 사진이 없으면 확인 상태가 아니다', () => {
    const none: Project = { ...sampleProject(), photos: [] };
    expect(attestationState(none)).toMatchObject({ total: 0, checked: false });
  });
});
