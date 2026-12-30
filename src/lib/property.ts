import type { PropertyType } from './schema';

/**
 * 매물 유형별 표시·검증 프로필.
 * 근거: 국토교통부고시 제2024-748호 「중개대상물의 표시·광고 명시사항 세부기준」 제5조(토지)·제6조(건축물). docs/kr-listing-ad-rules.md §3-1 참고.
 * 고시가 유형별로 다르게 정한 항목(지번·건물 동·방 수·관리비·방향 기준·용도·지목)만 프로필로 구분하고,
 * 앱이 구분하지 못하는 예외(단독주택 여부, 건축법상 용도 분류, 입목·공장재단 등)는 ‘수동 검토 필요’ 경고로 남긴다.
 */

export const PROPERTY_LABEL: Record<PropertyType, string> = {
  APARTMENT: '아파트',
  OFFICETEL: '오피스텔',
  VILLA: '빌라·다세대',
  COMMERCIAL: '상가',
  LAND: '토지',
  OTHER: '기타',
};

/** 제목·영상 칩에 쓰는 짧은 이름 (기타는 ‘매물’) */
export const propertyShortLabel = (t: PropertyType): string => (t === 'OTHER' ? '매물' : t === 'VILLA' ? '빌라' : PROPERTY_LABEL[t]);

/** 토지는 ‘전용’ 개념이 없어 ‘면적’으로 쓴다 */
export const areaWord = (t: PropertyType): string => (t === 'LAND' ? '면적' : '전용면적');
export const areaShort = (t: PropertyType): string => (t === 'LAND' ? '면적' : '전용');

export interface PropertyProfile {
  /** 단지·건물명을 요구하는가 ([앱 기준] 주택만. 고시는 건물명을 요구하지 않는다) */
  complexName: boolean;
  /** 소재지에 지번을 요구하는가 (고시 제6조제1호 가·나목: 주택. 상가 등은 읍·면·동·리까지 표시 가능) */
  jibun: boolean;
  /** 소재지에 건물의 동을 요구하는가 (고시 제6조제1호 나목: 단독주택을 제외한 주택·준주택) */
  buildingDong: boolean;
  /** 해당 층·총 층수 (고시 제6조제1호 나·다목, 제6호) */
  floors: boolean;
  /** 방 수 (제8호: 주택이 아닌 건축물은 생략 가능) */
  rooms: boolean;
  /** 욕실(또는 화장실) 수 (제8호: 주택이 아니어도 표시) */
  bathrooms: boolean;
  /** 방향 (제12호: 주거용은 주실, 그 밖의 건축물은 주된 출입구 기준) */
  direction: boolean;
  directionBasis: 'MAIN_ROOM' | 'MAIN_ENTRANCE';
  /** 입주가능일 (제7호, 건축물만) */
  moveIn: boolean;
  useApprovalDate: boolean;
  parking: boolean;
  /** 관리비 필수 여부 (제11호: 주택·준주택 이외 건축물은 표시하지 않을 수 있음). 입력했다면 유형과 관계없이 검증한다 */
  maintenance: boolean;
  /** 건축물대장·등기(위반건축물·미등기) 확인 (제4호) */
  registry: boolean;
  /** 건축물 용도(건축법 시행령 별표 1)를 직접 적어야 하는가 (제4호). 아파트·오피스텔·빌라는 유형 자체가 용도다 */
  buildingUse: boolean;
  /** 토지대장의 지목을 적어야 하는가 (제5조제4호) */
  landCategory: boolean;
  /** 같은 단지 신고 실거래·호가 비교 카드 (국토교통부 아파트 실거래 기준) */
  comparison: boolean;
}

const housing: PropertyProfile = {
  complexName: true, jibun: true, buildingDong: true, floors: true, rooms: true, bathrooms: true, direction: true, directionBasis: 'MAIN_ROOM', moveIn: true,
  useApprovalDate: true, parking: true, maintenance: true, registry: true, buildingUse: false, landCategory: false, comparison: false,
};
const none: PropertyProfile = {
  complexName: false, jibun: false, buildingDong: false, floors: false, rooms: false, bathrooms: false, direction: false, directionBasis: 'MAIN_ENTRANCE', moveIn: false,
  useApprovalDate: false, parking: false, maintenance: false, registry: false, buildingUse: false, landCategory: false, comparison: false,
};

export const PROPERTY_PROFILE: Record<PropertyType, PropertyProfile> = {
  APARTMENT: { ...housing, comparison: true },
  OFFICETEL: housing,
  VILLA: housing,
  COMMERCIAL: { ...housing, complexName: false, jibun: false, buildingDong: false, rooms: false, maintenance: false, directionBasis: 'MAIN_ENTRANCE', buildingUse: true },
  LAND: { ...none, landCategory: true },
  OTHER: none,
};

/** 유형별 필수 표시 항목 요약 (화면 안내용). 근거는 docs/kr-listing-ad-rules.md §3-1 */
export function requiredItemsText(t: PropertyType): string[] {
  const p = profileOf(t);
  const items = [`소재지${p.jibun ? (p.buildingDong ? '(지번·건물의 동)' : '(지번)') : '(시·군·구·법정동)'}`, `${areaWord(t)}(㎡)`, '가격', '거래 형태'];
  if (p.landCategory) items.push('지목');
  if (p.buildingUse) items.push('건축물 용도');
  if (p.floors) items.push('해당 층·총 층수');
  if (p.rooms) items.push('방 수');
  if (p.bathrooms) items.push(t === 'COMMERCIAL' ? '욕실(화장실) 수' : '욕실 수');
  if (p.useApprovalDate) items.push('사용승인일');
  if (p.parking) items.push('주차대수');
  if (p.maintenance) items.push('관리비');
  if (p.direction) items.push(p.directionBasis === 'MAIN_ENTRANCE' ? '방향(주된 출입구 기준)' : '방향(거실·안방 등 주실 기준)');
  if (p.registry) items.push('위반건축물·미등기 여부');
  if (p.moveIn) items.push('입주가능일');
  return items;
}

export const profileOf = (t: PropertyType): PropertyProfile => PROPERTY_PROFILE[t] ?? PROPERTY_PROFILE.OTHER;

/** 방향 표시에 붙는 기준 (고시 제6조제12호: 주거용은 주실, 그 밖의 건축물은 주된 출입구) */
export const directionBasisLabel = (t: PropertyType): string => (profileOf(t).directionBasis === 'MAIN_ENTRANCE' ? '주된 출입구' : '거실·안방 등 주실');
