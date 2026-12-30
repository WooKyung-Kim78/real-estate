import type { Photo, Project } from './schema';

/**
 * 사진 확인을 사진마다 하지 않고 한 번에 한다. 담당자가 안내문을 읽고 한 번 체크하면
 * 영상에 쓰는 모든 사진의 ‘실제 사진·생성형 보정 없음·사용 권한·개인정보(얼굴·우편물·차량번호·도어락)’ 확인 필드를 함께 채운다.
 * 게시 검증(validateListingForExport)은 여전히 사진별 필드를 검사하므로 이 확인이 빠진 사진은 그대로 차단된다.
 * 앱이 사진을 대신 검토하는 것은 아니며 확인 책임은 담당 개업공인중개사에게 있다.
 */

export const PHOTO_ATTESTATION_ITEMS = [
  '모든 사진은 홍보하는 이 매물(호실)의 실제 사진이며, 다른 호실·다른 매물 사진이 아닙니다.',
  '구조·전망·크기를 바꾸는 생성형 AI 보정을 하지 않았습니다.',
  '사진을 영상과 YouTube 게시물에 사용할 권한(촬영자·의뢰인 동의 등)을 확인했습니다.',
  '모든 사진에서 얼굴, 우편물, 차량번호, 도어락 번호 등 개인정보가 보이지 않음을 직접 확인했습니다. 보이는 사진은 영상에서 제외했거나 가려진 사본으로 바꿨습니다.',
] as const;

const ALL_CHECKED = { faces: true, mail: true, vehiclePlate: true, doorLock: true };
const NONE_CHECKED = { faces: false, mail: false, vehiclePlate: false, doorLock: false };

export function isPhotoConfirmed(p: Photo): boolean {
  const c = p.privacy.checked;
  return p.isActualPhotoOfListing && !p.generativeEdited && p.rights.status === 'CONFIRMED' && p.privacy.status === 'CLEARED' && c.faces && c.mail && c.vehiclePlate && c.doorLock;
}

export interface AttestationState {
  /** 영상에 쓰는 사진 수 */
  total: number;
  confirmed: number;
  /** 모든 영상용 사진이 확인되어 체크 상태인가 */
  checked: boolean;
  /** 한 번에 확인할 수 없는 사진: ‘노출 있음’ 또는 생성형 보정으로 표시된 영상용 사진 */
  blocked: Photo[];
}

export function attestationState(project: Project): AttestationState {
  const used = project.photos.filter((p) => p.useInVideo);
  const confirmed = used.filter(isPhotoConfirmed).length;
  return {
    total: used.length,
    confirmed,
    checked: used.length > 0 && confirmed === used.length,
    blocked: used.filter((p) => p.privacy.status === 'ISSUES_FOUND' || p.generativeEdited),
  };
}

/** 영상용 사진 전체를 확인 완료로 표시한다. 한 번에 확인할 수 없는 사진이 있으면 아무것도 바꾸지 않는다. */
export function confirmAllPhotos(project: Project, by: string, date: string): Project {
  if (attestationState(project).blocked.length) return project;
  return {
    ...project,
    photos: project.photos.map((p) =>
      p.useInVideo
        ? {
            ...p,
            isActualPhotoOfListing: true,
            generativeEdited: false,
            rights: { status: 'CONFIRMED' as const, basis: `일괄 확인 · ${by || '담당자'} · ${date}` },
            privacy: { status: 'CLEARED' as const, checked: { ...ALL_CHECKED }, reviewedBy: by },
          }
        : p,
    ),
  };
}

/** 영상용 사진의 확인을 모두 되돌린다 (확인 전 상태). */
export function clearPhotoConfirmation(project: Project): Project {
  return {
    ...project,
    photos: project.photos.map((p) =>
      p.useInVideo
        ? {
            ...p,
            isActualPhotoOfListing: false,
            rights: { status: 'UNCONFIRMED' as const, basis: '' },
            privacy: { status: 'PENDING' as const, checked: { ...NONE_CHECKED }, reviewedBy: '' },
          }
        : p,
    ),
  };
}
