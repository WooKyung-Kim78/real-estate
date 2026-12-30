import { scanAdText } from './adPhrases';
import { changedVersions, VERSION_LABEL } from './approval';
import { buildComparisonCards, computeResults } from './compare/cards';
import { daysBetween, isValidDate } from './format';
import type { CompareResult } from './compare/engine';
import { parseAllowedExternalUrl } from './links';
import { areaWord, profileOf, PROPERTY_LABEL } from './property';
import type { Project } from './schema';

/**
 * 게시용 내보내기 검증. 앱(서버)과 CLI 의 게시용 렌더 진입점이 모두 이 함수를 호출한다.
 * 이 함수는 적법성이나 적정 가격을 보증하지 않는다. 확인하지 못한 예외는 manualReview 경고로 남긴다.
 */

export interface Issue {
  code: string;
  message: string;
  field?: string;
  /** 앱이 판단할 수 없어 사람이 확인해야 하는 항목 */
  manualReview?: boolean;
}

export interface ValidationResult {
  blockingErrors: Issue[];
  warnings: Issue[];
}

const posInt = (v: number | undefined): v is number => typeof v === 'number' && Number.isInteger(v) && v > 0;
const posNum = (v: number | undefined): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0;
const blank = (s: string | undefined) => !s || !s.trim();

export function validateListingForExport(project: Project, opts: { now?: Date } = {}): ValidationResult {
  const blockingErrors: Issue[] = [];
  const warnings: Issue[] = [];
  const err = (code: string, message: string, field?: string) => blockingErrors.push({ code, message, field });
  const warn = (code: string, message: string, field?: string, manualReview = false) => warnings.push({ code, message, field, manualReview });
  const { listing: l, office, photos, comparison } = project;

  // 지원 범위: 유형별 규칙은 고시 제5조(토지)·제6조(건축물) 기준(src/lib/property.ts). 앱이 구분하지 못하는 예외는 수동 검토로 남긴다
  if (l.propertyType !== 'APARTMENT')
    warn(
      'PROPERTY_TYPE_MANUAL_REVIEW',
      `매물 유형이 ‘${PROPERTY_LABEL[l.propertyType]}’입니다. 고시 제${l.propertyType === 'LAND' ? '5' : '6'}조 기준으로 필수 항목을 검증했지만, ${
        l.propertyType === 'OTHER' ? '입목·공장재단·광업재단 등 유형별 표시사항(입목내역 등)' : '단독주택 여부, 건축법상 용도 분류 등 앱이 구분하지 못하는 예외'
      }는 확인하지 못했습니다. 담당 개업공인중개사가 직접 확인해야 합니다 (수동 검토 필요)`,
      'listing.propertyType',
      true,
    );
  if (l.engagement === 'DIRECT_DEAL') err('UNSUPPORTED_DIRECT_DEAL', '직거래는 지원하지 않습니다. 개업공인중개사가 의뢰받은 매물만 가능합니다', 'listing.engagement');
  if (l.isTestData) err('TEST_DATA', '테스트 데이터는 승인과 무관하게 게시용으로 내보낼 수 없습니다 (‘테스트용 · 게시 금지’)', 'listing.isTestData');

  // 중개의뢰·거래 상태
  if (!l.brokerageRequest.confirmed) err('NO_BROKERAGE_REQUEST', '중개의뢰 확인이 되지 않았습니다', 'listing.brokerageRequest');
  if (l.status === 'CONTRACT_COMPLETED') err('CONTRACT_COMPLETED', '계약이 완료된 매물입니다. 게시용 내보내기가 차단됩니다. 이미 게시한 영상·설명란이 있다면 수정 또는 삭제 여부를 담당자가 확인하세요', 'listing.status');
  else if (l.status === 'REQUEST_WITHDRAWN') err('REQUEST_WITHDRAWN', '중개의뢰가 철회된 매물입니다. 게시용 내보내기가 차단됩니다. 이미 게시한 영상·설명란이 있다면 수정 또는 삭제 여부를 담당자가 확인하세요', 'listing.status');
  else if (l.status !== 'AVAILABLE') err('STATUS_UNCONFIRMED', '거래 가능 상태가 확인되지 않았습니다', 'listing.status');
  if (l.status === 'AVAILABLE' && !isValidDate(l.statusCheckedAt)) err('STATUS_CHECK_DATE_MISSING', '거래 가능 상태 확인일이 없습니다', 'listing.statusCheckedAt');
  if (opts.now && isValidDate(l.statusCheckedAt) && daysBetween(l.statusCheckedAt!, opts.now.toISOString().slice(0, 10)) > 3)
    warn('STATUS_CHECK_STALE', '거래 가능 상태 확인일이 3일 넘게 지났습니다. 게시 직전에 다시 확인하세요', 'listing.statusCheckedAt');

  // 중개사무소·개업공인중개사 (시행령 제17조의2제1항)
  if (blank(office.name)) err('OFFICE_NAME', '중개사무소 명칭이 없습니다', 'office.name');
  if (blank(office.address)) err('OFFICE_ADDRESS', '중개사무소 소재지가 없습니다', 'office.address');
  if (blank(office.phone)) err('OFFICE_PHONE', '연락처가 없습니다', 'office.phone');
  else if (!office.phoneReported) err('OFFICE_PHONE_UNREPORTED', '신고된 전화번호로 확인되지 않았습니다', 'office.phoneReported');
  if (blank(office.registrationNumber)) err('OFFICE_REG_NO', '중개사무소 등록번호가 없습니다', 'office.registrationNumber');
  else if (!/^\d{5}-\d{4}-\d{5}$/.test(office.registrationNumber.trim()))
    warn('OFFICE_REG_NO_FORMAT', '등록번호가 일반적인 형식(00000-0000-00000)과 다릅니다. 등록증과 대조하세요', 'office.registrationNumber', true);
  if (blank(office.brokerName)) err('BROKER_NAME', '개업공인중개사 성명(법인은 대표자 성명)이 없습니다', 'office.brokerName');

  validateListingFields(project, err, warn);

  // 사진
  const used = photos.filter((p) => p.useInVideo);
  if (photos.length > 10) err('PHOTO_COUNT', `사진은 최대 10장입니다 (현재 ${photos.length}장)`, 'photos');
  if (used.length === 0) err('NO_PHOTOS', '영상에 사용할 실제 사진이 없습니다', 'photos');
  else if (used.length < 5) warn('FEW_PHOTOS', `사진이 ${used.length}장이라 영상 길이(45~55초)를 채우기 어렵습니다. 5장 이상을 권장합니다`, 'photos');
  const ids = new Set<string>();
  for (const p of photos) {
    if (ids.has(p.photoId)) err('PHOTO_ID_DUP', `photoId 가 중복되었습니다: ${p.photoId}`, 'photos');
    ids.add(p.photoId);
    if (!/\.(jpe?g|png)$/i.test(p.src)) err('PHOTO_FORMAT', `JPG/PNG 만 사용할 수 있습니다: ${p.photoId}`, `photos.${p.photoId}`);
  }
  for (const p of used) {
    const tag = `사진 ${p.photoId}(${p.spaceLabel})`;
    if (!p.isActualPhotoOfListing) err('PHOTO_NOT_ACTUAL', `${tag}: 해당 매물(호실)의 실제 사진으로 확인되지 않았습니다`, `photos.${p.photoId}`);
    if (p.generativeEdited) err('PHOTO_GENERATIVE_EDIT', `${tag}: 구조·전망을 바꾸는 생성형 보정 사진은 사용할 수 없습니다`, `photos.${p.photoId}`);
    if (p.rights.status !== 'CONFIRMED') err('PHOTO_RIGHTS', `${tag}: 사용 권한이 확인되지 않았습니다`, `photos.${p.photoId}`);
    if (p.privacy.status === 'ISSUES_FOUND') err('PHOTO_PRIVACY_ISSUE', `${tag}: 개인정보 노출 문제가 표시되어 있습니다 (얼굴·우편물·차량번호·도어락)`, `photos.${p.photoId}`);
    else if (p.privacy.status !== 'CLEARED') err('PHOTO_PRIVACY_PENDING', `${tag}: 개인정보 검토가 끝나지 않았습니다`, `photos.${p.photoId}`);
    else if (!(p.privacy.checked.faces && p.privacy.checked.mail && p.privacy.checked.vehiclePlate && p.privacy.checked.doorLock))
      err('PHOTO_PRIVACY_INCOMPLETE', `${tag}: 얼굴·우편물·차량번호·도어락 검토 항목이 모두 체크되지 않았습니다`, `photos.${p.photoId}`);
  }
  const orders = used.map((p) => p.order);
  for (const p of used) {
    if (p.caption && p.ai.captionSource === 'ai')
      warn('AI_CAPTION', `사진 ${p.photoId}: AI 가 작성한 자막이 적용되어 있습니다. 사진 내용과 일치하는지, 면적·방향·수리·옵션 등을 단정하지 않았는지 확인하세요`, `photos.${p.photoId}.caption`, true);
    if (Array.from(p.caption).length > 30) warn('CAPTION_LONG', `사진 ${p.photoId}: 자막이 30자를 넘어 휴대폰 화면에서 읽기 어려울 수 있습니다`, `photos.${p.photoId}.caption`);
  }
  if (new Set(orders).size !== orders.length) warn('PHOTO_ORDER_DUP', '사진 순서 값이 중복되어 입력 순서로 정렬됩니다', 'photos');

  // 자막·문구
  const texts = [...l.highlights.map((t, i) => ({ t, f: `listing.highlights.${i}` })), ...photos.filter((p) => p.useInVideo).map((p) => ({ t: p.caption, f: `photos.${p.photoId}.caption` }))];
  for (const { t, f } of texts) {
    for (const h of scanAdText(t, l.verifiedClaims)) {
      if (h.code === 'SUPERIORITY_CLAIM') err('SUPERIORITY_CLAIM', `우위·확정 표현은 사용할 수 없습니다: "${h.match}"`, f);
      else if (h.code === 'ASSISTANT_INFO') err('ASSISTANT_INFO', `중개보조원 관련 표시는 광고에 쓸 수 없습니다: "${h.match}"`, f);
      else err('UNVERIFIED_CLAIM', `확인되지 않은 문구입니다(즉시입주·도보시간·옵션): "${h.match}"`, f);
    }
  }
  for (const [name, v] of [['office.name', office.name], ['office.brokerName', office.brokerName]] as const)
    if (scanAdText(v).some((h) => h.code === 'ASSISTANT_INFO')) err('ASSISTANT_INFO', '중개보조원 관련 표시는 광고에 쓸 수 없습니다', name);

  validateComparison(project, err, warn);

  // 승인 (담당 개업공인중개사 최종 승인)
  if (!project.approval) err('NOT_APPROVED', '담당 개업공인중개사의 최종 승인이 없습니다', 'approval');
  else {
    const changed = changedVersions(project);
    if (changed.length) err('APPROVAL_INVALIDATED', `승인 이후 변경되어 승인이 무효입니다: ${changed.map((k) => VERSION_LABEL[k]).join(', ')}`, 'approval');
    if (blank(office.brokerName) || project.approval.approvedBy.trim() !== office.brokerName.trim())
      err('APPROVER_MISMATCH', '승인자가 담당 개업공인중개사 성명과 일치하지 않습니다', 'approval.approvedBy');
  }
  return { blockingErrors, warnings };
}

type Err = (code: string, message: string, field?: string) => void;
type Warn = (code: string, message: string, field?: string, manualReview?: boolean) => void;

function validateListingFields(project: Project, err: Err, warn: Warn) {
  const l = project.listing;
  const loc = l.location;
  const prof = profileOf(l.propertyType);
  const typeWord = PROPERTY_LABEL[l.propertyType];
  if (blank(loc.sigungu) || blank(loc.legalDong)) err('LOCATION_REGION', '소재지(시군구·법정동)가 없습니다', 'listing.location');
  if (prof.complexName && blank(loc.complexName)) err('LOCATION_COMPLEX', l.propertyType === 'APARTMENT' ? '단지명이 없습니다' : '단지·건물명이 없습니다', 'listing.location.complexName');
  if (loc.exception.applied) {
    if (blank(loc.exception.reason)) err('LOCATION_EXCEPTION_REASON', '소재지 표기 예외를 적용하려면 사유를 기록해야 합니다', 'listing.location.exception');
    warn('LOCATION_EXCEPTION', '소재지(지번·건물 동) 표기 예외를 적용했습니다. 고시상 예외 요건을 담당자가 직접 확인하세요', 'listing.location.exception', true);
  } else {
    if (prof.jibun && blank(loc.jibun)) err('LOCATION_JIBUN', `${typeWord} 소재지에는 지번이 필요합니다 (예외 적용 시 사유 기록)`, 'listing.location.jibun');
    if (prof.buildingDong && blank(loc.buildingDong))
      err('LOCATION_DONG', `${typeWord} 소재지에는 건물의 동 표기가 필요합니다. 동 구분이 없는 건물이면 예외 적용 + 사유 기록`, 'listing.location.buildingDong');
  }

  if (prof.landCategory && blank(l.landCategory)) err('LAND_CATEGORY', '토지의 지목(토지대장 기준)이 없습니다', 'listing.landCategory');
  if (prof.buildingUse && blank(l.buildingUse)) err('BUILDING_USE', '건축물 용도(근린생활시설·판매시설 등, 건축법 시행령 별표 1)가 없습니다', 'listing.buildingUse');

  if (!posNum(l.exclusiveAreaM2)) err('AREA_MISSING', `${areaWord(l.propertyType)}(㎡)이 없거나 0 이하입니다`, 'listing.exclusiveAreaM2');

  const f = { sale: l.salePriceManwon, jeonse: l.jeonseDepositManwon, dep: l.monthlyDepositManwon, rent: l.monthlyRentManwon };
  if (l.dealType === 'SALE') {
    if (!posInt(f.sale)) err('PRICE_SALE', '매매가(만원)가 없거나 올바르지 않습니다', 'listing.salePriceManwon');
    if (f.jeonse !== undefined || f.dep !== undefined || f.rent !== undefined) err('PRICE_FIELD_MISMATCH', '매매 매물에 전세·월세 금액 필드가 입력되어 있습니다', 'listing');
  } else if (l.dealType === 'JEONSE') {
    if (!posInt(f.jeonse)) err('PRICE_JEONSE', '전세보증금(만원)이 없거나 올바르지 않습니다', 'listing.jeonseDepositManwon');
    if (f.sale !== undefined || f.dep !== undefined || f.rent !== undefined) err('PRICE_FIELD_MISMATCH', '전세 매물에 매매가·월세 금액 필드가 입력되어 있습니다', 'listing');
  } else {
    if (!posInt(f.dep)) err('PRICE_MONTHLY_DEPOSIT', '월세 보증금(만원)이 없거나 올바르지 않습니다', 'listing.monthlyDepositManwon');
    if (!posInt(f.rent)) err('PRICE_MONTHLY_RENT', '월 차임(만원)이 없거나 0 이하입니다 (월세는 월 차임 필수)', 'listing.monthlyRentManwon');
    if (f.sale !== undefined || f.jeonse !== undefined) err('PRICE_FIELD_MISMATCH', '월세 매물에 매매가·전세보증금 필드가 입력되어 있습니다', 'listing');
  }

  // 층 (시행령: 총 층수 / 고시: 해당 층수, 의뢰인 요청 시 저·중·고 대체) — 건물이 있는 유형만
  const fl = l.floor;
  if (prof.floors) {
    if (!posInt(fl.totalFloors)) err('FLOOR_TOTAL', '건축물 총 층수가 없습니다', 'listing.floor.totalFloors');
    if (fl.exception.applied) {
      if (blank(fl.exception.reason)) err('FLOOR_EXCEPTION_REASON', '해당 층 표기 예외를 적용하려면 사유(의뢰인 요청 등)를 기록해야 합니다', 'listing.floor.exception');
      if (!fl.band) err('FLOOR_BAND', '해당 층을 저·중·고층으로 대체하려면 구분을 선택해야 합니다', 'listing.floor.band');
      warn('FLOOR_EXCEPTION', '해당 층을 저·중·고층으로 대체했습니다. 예외 요건을 담당자가 확인하세요', 'listing.floor.exception', true);
    } else if (typeof fl.currentFloor !== 'number' || !Number.isInteger(fl.currentFloor) || fl.currentFloor === 0)
      err('FLOOR_CURRENT', '해당 층이 없습니다 (의뢰인이 원하지 않는 경우 예외 적용 + 사유 기록)', 'listing.floor.currentFloor');
    else if (posInt(fl.totalFloors) && fl.currentFloor > fl.totalFloors) err('FLOOR_RANGE', '해당 층이 총 층수보다 큽니다', 'listing.floor');
  }

  // 입주가능일 (제7호: 건축물만)
  const mi = l.moveIn;
  if (!prof.moveIn) {
    // 토지·기타는 입주가능일을 요구하지 않는다
  } else if (mi.type === 'DATE') {
    if (!isValidDate(mi.date)) err('MOVE_IN_DATE', '입주가능일 날짜가 올바르지 않습니다', 'listing.moveIn.date');
  } else if (mi.type === 'IMMEDIATE') {
    if (!mi.immediateConfirmed) err('MOVE_IN_IMMEDIATE_UNCONFIRMED', '‘즉시입주’는 실제 입주 가능 여부를 확인한 경우에만 표시할 수 있습니다', 'listing.moveIn');
  } else if (mi.type === 'NEGOTIABLE_PERIOD') {
    if (!mi.period || !/^\d{4}-\d{2}$/.test(mi.periodMonth ?? '')) err('MOVE_IN_PERIOD', '초·중·하순 표시에는 월(YYYY-MM)과 순기가 필요합니다', 'listing.moveIn');
    else warn('MOVE_IN_PERIOD', '초·중·하순 표시는 당사자 합의로 조정 가능한 경우에만 쓸 수 있습니다. 확인하세요', 'listing.moveIn', true);
  } else err('MOVE_IN_UNKNOWN', '입주가능일이 확인되지 않았습니다', 'listing.moveIn');

  if (prof.rooms && !posInt(l.rooms)) err('ROOMS', '방 수가 없거나 올바르지 않습니다', 'listing.rooms');
  if (prof.bathrooms && !posInt(l.bathrooms)) err('BATHROOMS', '욕실 수가 없거나 올바르지 않습니다', 'listing.bathrooms');
  if (prof.useApprovalDate && !isValidDate(l.useApprovalDate)) err('USE_APPROVAL_DATE', '사용승인일(사용검사·준공 등)이 없거나 형식이 올바르지 않습니다', 'listing.useApprovalDate');

  // 주차
  if (prof.parking) {
    if (l.parking.status === 'UNKNOWN') err('PARKING_UNKNOWN', '주차 여부가 확인되지 않았습니다', 'listing.parking');
    else if (l.parking.status === 'AVAILABLE' && !posInt(l.parking.spaces)) err('PARKING_SPACES', '주차 가능이면 주차대수(1 이상)를 입력해야 합니다', 'listing.parking.spaces');
  }

  // 관리비는 주택·준주택 외 건축물은 생략 가능하지만, 입력했다면 같은 기준으로 검증한다 (0원 처리 금지 등)
  if (prof.maintenance || l.maintenanceFee.status !== 'UNKNOWN' || l.maintenanceFee.monthlyKrw !== undefined) validateMaintenance(l, err, warn);

  if (prof.direction || l.direction.value) {
    // 방향 기준은 입력받지 않고 유형별로 고시가 정한 기준(주실/주된 출입구)을 표시에 자동으로 붙인다
    if (!l.direction.value) err('DIRECTION', '방향이 없습니다', 'listing.direction.value');
  }

  const reg = l.buildingRegistry;
  if (reg.violationBuilding === 'YES') warn('VIOLATION_BUILDING', '위반건축물입니다. 영상 상세 카드에 ‘위반건축물’이 자동 표시됩니다', 'listing.buildingRegistry');
  if (reg.unregistered === 'YES') warn('UNREGISTERED', '미등기 건물입니다. 영상 상세 카드에 ‘미등기건물’이 자동 표시됩니다', 'listing.buildingRegistry');
  if (prof.registry && (reg.violationBuilding === 'UNKNOWN' || reg.unregistered === 'UNKNOWN'))
    warn('REGISTRY_UNKNOWN', '건축물대장·등기 기준 위반건축물/미등기 여부가 확인되지 않았습니다. 확인 후 입력하세요', 'listing.buildingRegistry', true);
}

function validateMaintenance(l: Project['listing'], err: Err, warn: Warn) {
  const m = l.maintenanceFee;
  const amt = m.monthlyKrw;
  if (m.status === 'UNKNOWN') {
    if (amt === 0) err('MAINTENANCE_UNKNOWN_AS_ZERO', '관리비가 확인되지 않았는데 0원으로 입력되었습니다. 미확인을 0원으로 처리할 수 없습니다', 'listing.maintenanceFee');
    else if (amt !== undefined) err('MAINTENANCE_STATUS', '관리비 금액이 있는데 상태가 ‘미확인’입니다. 상태를 확인(CONFIRMED)으로 바꾸세요', 'listing.maintenanceFee');
    else if (!m.itemsUnverifiable.applied || blank(m.itemsUnverifiable.reason)) err('MAINTENANCE_UNCONFIRMED', '관리비가 확인되지 않았습니다 (확인 불가 사유를 기록하지 않으면 게시할 수 없습니다)', 'listing.maintenanceFee');
    else warn('MAINTENANCE_UNVERIFIABLE', '관리비를 ‘확인 불가’로 표시합니다. 사유가 고시상 예외에 해당하는지 담당자가 확인하세요', 'listing.maintenanceFee', true);
    return;
  }
  if (m.status === 'NONE') {
    if (amt !== undefined && amt !== 0) err('MAINTENANCE_NONE_AMOUNT', '관리비 ‘없음’인데 금액이 입력되어 있습니다', 'listing.maintenanceFee');
    return;
  }
  if (!posInt(amt)) {
    err('MAINTENANCE_AMOUNT', '관리비 금액(원)이 없거나 0 이하입니다. 관리비가 없으면 상태를 ‘없음’으로 선택하세요', 'listing.maintenanceFee.monthlyKrw');
    return;
  }
  for (const it of m.items) if (blank(it.name) || !posInt(it.amountKrw)) err('MAINTENANCE_ITEM', `관리비 비목이 올바르지 않습니다: ${it.name || '(이름 없음)'}`, 'listing.maintenanceFee.items');
  if (m.isFixed && amt >= 100_000) {
    // 월 10만 원 이상 정액 관리비는 비목별 금액 표시 (확인 불가 시 예외)
    if (m.items.length === 0) {
      if (!m.itemsUnverifiable.applied || blank(m.itemsUnverifiable.reason))
        err('MAINTENANCE_ITEMS_REQUIRED', '월 10만 원 이상 정액 관리비는 비목별 금액을 표시해야 합니다 (확인 불가 시 예외 적용 + 사유 기록)', 'listing.maintenanceFee.items');
      else warn('MAINTENANCE_ITEMS_EXCEPTION', '관리비 비목별 금액 확인 불가 예외를 적용했습니다. 요건을 담당자가 확인하세요', 'listing.maintenanceFee', true);
    } else if (m.items.reduce((s, i) => s + (Number.isFinite(i.amountKrw) ? i.amountKrw : 0), 0) !== amt)
      err('MAINTENANCE_ITEMS_SUM', '비목별 금액의 합계가 관리비 총액과 다릅니다', 'listing.maintenanceFee.items');
  } else if (blank(m.includedItemsNote)) {
    warn('MAINTENANCE_INCLUDED_ITEMS', '월평균액 또는 10만 원 미만 관리비는 포함 비목 설명을 함께 적는 것을 권장합니다', 'listing.maintenanceFee.includedItemsNote', true);
  }
}

function validateComparison(project: Project, err: Err, warn: Warn) {
  const c = project.comparison;
  for (const r of c.reportedRows) if (r.kind !== 'REPORTED_TRANSACTION') err('MIXED_KIND', `신고 실거래 목록에 호가 행이 섞여 있습니다: ${r.rowId}`, 'comparison.reportedRows');
  for (const r of c.askingRows) if (r.kind !== 'ASKING') err('MIXED_KIND', `호가 목록에 신고 실거래 행이 섞여 있습니다: ${r.rowId}`, 'comparison.askingRows');
  if (!blank(c.naverUrl)) {
    const p = parseAllowedExternalUrl(c.naverUrl);
    if (!p.ok) warn('NAVER_URL', `네이버 부동산 링크: ${p.reason}`, 'comparison.naverUrl');
  }
  const sel = c.cardSelection;
  if (!sel.reported && !sel.asking) return;
  if (!profileOf(project.listing.propertyType).comparison) {
    warn('COMPARISON_APARTMENT_ONLY', '주변 매물 비교 카드는 아파트(같은 단지 기준)만 지원합니다. 이 매물 유형에서는 카드를 생략하고 매물·중개사무소 필수 표시는 유지합니다', 'comparison');
    return;
  }
  if (!isValidDate(c.queryDate)) {
    warn('QUERY_DATE_MISSING', '조회일이 없어 비교 카드를 만들 수 없습니다 (기본 영상에서 카드 생략)', 'comparison.queryDate');
    return;
  }
  const { reported, asking } = computeResults(project);
  const check = (label: string, groups: CompareResult | null) => {
    if (!groups) return;
    const lists = [groups.same, ...(sel.nearby && groups.nearby ? [groups.nearby] : [])];
    for (const g of lists) {
      for (const r of g.included) {
        if (!r.usage.videoReuseAllowed) err('COMPARISON_NO_VIDEO_RIGHT', `${label}: 영상 재사용 권한이 확인되지 않은 자료가 비교 표본에 있습니다 (${r.rowId})`, 'comparison');
        if (blank(r.source.name) || !isValidDate(r.verifiedAt)) err('COMPARISON_NO_SOURCE', `${label}: 출처 또는 확인일이 없는 자료가 비교 표본에 있습니다 (${r.rowId})`, 'comparison');
      }
    }
    if (groups.review.length) warn('COMPARISON_REVIEW', `${label}: 단지 매칭·중복·본인 매물 여부가 모호한 ${groups.review.length}건은 자동 집계에서 제외되었습니다. 검토하세요`, 'comparison', true);
  };
  if (sel.reported) check('신고 실거래', reported);
  if (sel.asking) check('현재 호가', asking);
  const { omitted } = buildComparisonCards(project);
  for (const o of omitted) if (o.reason !== 'NOT_SELECTED') warn(`CARD_OMITTED_${o.id}`, `${o.id === 'REPORTED' ? '신고 실거래' : '현재 호가'} 카드 생략: ${o.message}`, 'comparison');
}
