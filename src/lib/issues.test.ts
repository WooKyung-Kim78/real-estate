import { describe, expect, it } from 'vitest';
import { clearPhotoConfirmation } from './photoAttestation';
import { splitIssues } from './issues';
import { sampleProject } from './samples';
import { validateListingForExport } from './validate';

describe('차단 사유 카드 묶음', () => {
  it('사진별로 반복되는 확인 사유는 하나의 카드로 합치고, 승인 단계 항목은 따로 둔다', () => {
    const base = sampleProject();
    const p = { ...base, listing: { ...base.listing, isTestData: false }, photos: clearPhotoConfirmation(base).photos, approval: undefined };
    const raw = validateListingForExport(p).blockingErrors;
    expect(raw.filter((e) => e.code === 'PHOTO_NOT_ACTUAL').length).toBe(base.photos.length);
    const { blocking, approval } = splitIssues(raw);
    expect(blocking.filter((e) => e.code === 'PHOTO_CONFIRM')).toHaveLength(1);
    expect(blocking.some((e) => e.code.startsWith('PHOTO_') && e.code !== 'PHOTO_CONFIRM')).toBe(false);
    expect(approval.map((e) => e.code)).toEqual(['NOT_APPROVED']);
    expect(blocking.map((e) => e.code)).not.toContain('NOT_APPROVED');
  });

  it('검증 결과 자체(blockingErrors)는 합치지 않아 게시 차단에 영향이 없다', () => {
    const base = sampleProject();
    const p = { ...base, photos: clearPhotoConfirmation(base).photos };
    const raw = validateListingForExport(p).blockingErrors;
    splitIssues(raw);
    expect(validateListingForExport(p).blockingErrors).toEqual(raw);
  });
});
