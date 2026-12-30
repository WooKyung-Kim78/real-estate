import { describe, expect, it } from 'vitest';
import { createApproval } from './approval';
import { detailRows } from './facts';
import { planRender, WATERMARK_REVIEW, WATERMARK_TEST } from './exportGuard';
import { sampleProject, askingRow } from './samples';
import type { Listing, Project } from './schema';
import { validateListingForExport } from './validate';

const codes = (p: Project) => validateListingForExport(p).blockingErrors.map((e) => e.code);
const reapprove = (p: Project): Project => ({ ...p, approval: createApproval({ ...p, approval: undefined }, p.office.brokerName) });
const edit = (p: Project, listing: Partial<Listing>, approve = true): Project => {
  const q = { ...p, listing: { ...p.listing, ...listing } };
  return approve ? reapprove(q) : q;
};

describe('기본: 승인된 가상 매물은 차단 사유가 없다', () => {
  it('blockingErrors 가 비어 있다', () => {
    expect(validateListingForExport(sampleProject()).blockingErrors).toEqual([]);
  });
});

describe('1) 필수 표시 항목 검증', () => {
  it('월세인데 월 차임이 없으면 차단한다', () => {
    const p = edit(sampleProject(), { dealType: 'MONTHLY_RENT', salePriceManwon: undefined, monthlyDepositManwon: 5000 });
    expect(codes(p)).toContain('PRICE_MONTHLY_RENT');
  });

  it('월세의 월 차임 0 도 누락과 동일하게 차단한다', () => {
    const p = edit(sampleProject(), { dealType: 'MONTHLY_RENT', salePriceManwon: undefined, monthlyDepositManwon: 5000, monthlyRentManwon: 0 });
    expect(codes(p)).toContain('PRICE_MONTHLY_RENT');
  });

  it('미확인 관리비를 0원으로 처리하면 차단한다', () => {
    const p = edit(sampleProject(), { maintenanceFee: { status: 'UNKNOWN', monthlyKrw: 0, isFixed: true, items: [], itemsUnverifiable: { applied: false, reason: '' }, includedItemsNote: '' } });
    expect(codes(p)).toContain('MAINTENANCE_UNKNOWN_AS_ZERO');
  });

  it('관리비 미확인은 사유가 없으면 차단하고, 사유가 있으면 수동 검토 경고만 남긴다', () => {
    const unknown = { status: 'UNKNOWN' as const, isFixed: true, items: [], includedItemsNote: '' };
    const blocked = edit(sampleProject(), { maintenanceFee: { ...unknown, itemsUnverifiable: { applied: false, reason: '' } } });
    expect(codes(blocked)).toContain('MAINTENANCE_UNCONFIRMED');
    const ok = edit(sampleProject(), { maintenanceFee: { ...unknown, itemsUnverifiable: { applied: true, reason: '의뢰인이 세부내역을 제시하지 않음' } } });
    const r = validateListingForExport(ok);
    expect(r.blockingErrors).toEqual([]);
    expect(r.warnings.some((w) => w.code === 'MAINTENANCE_UNVERIFIABLE' && w.manualReview)).toBe(true);
  });

  it('월 10만 원 이상 정액 관리비는 비목별 금액이 필요하다', () => {
    const base = sampleProject().listing.maintenanceFee;
    expect(codes(edit(sampleProject(), { maintenanceFee: { ...base, items: [] } }))).toContain('MAINTENANCE_ITEMS_REQUIRED');
    expect(codes(edit(sampleProject(), { maintenanceFee: { ...base, items: [{ name: '일반관리비', amountKrw: 1000 }] } }))).toContain('MAINTENANCE_ITEMS_SUM');
  });

  it('해당 층·총 층수가 없으면 차단하고, 층 예외는 사유를 요구한다', () => {
    const noFloor = edit(sampleProject(), { floor: { exception: { applied: false, reason: '' } } });
    expect(codes(noFloor)).toEqual(expect.arrayContaining(['FLOOR_TOTAL', 'FLOOR_CURRENT']));
    const exNoReason = edit(sampleProject(), { floor: { totalFloors: 25, band: '고층', exception: { applied: true, reason: '' } } });
    expect(codes(exNoReason)).toContain('FLOOR_EXCEPTION_REASON');
    const exOk = edit(sampleProject(), { floor: { totalFloors: 25, band: '고층', exception: { applied: true, reason: '의뢰인이 해당 층 비공개 요청' } } });
    expect(codes(exOk)).toEqual([]);
  });

  it('소재지 표기 예외도 사유가 없으면 차단한다', () => {
    const p = edit(sampleProject(), { location: { ...sampleProject().listing.location, jibun: '', buildingDong: '', exception: { applied: true, reason: '' } } });
    expect(codes(p)).toContain('LOCATION_EXCEPTION_REASON');
  });

  it('거래 형태와 맞지 않는 가격 필드가 있으면 차단한다', () => {
    expect(codes(edit(sampleProject(), { monthlyRentManwon: 100 }))).toContain('PRICE_FIELD_MISMATCH');
  });

  it('직거래는 미지원으로 차단한다', () => {
    expect(codes(edit(sampleProject(), { engagement: 'DIRECT_DEAL' }))).toContain('UNSUPPORTED_DIRECT_DEAL');
  });

  it('아파트 외 유형도 게시용으로 검증하되 ‘수동 검토 필요’ 경고를 남긴다', () => {
    for (const propertyType of ['OFFICETEL', 'VILLA', 'COMMERCIAL', 'LAND', 'OTHER'] as const) {
      const r = validateListingForExport(edit(sampleProject(), { propertyType }));
      expect(r.blockingErrors.map((e) => e.code), propertyType).not.toContain('UNSUPPORTED_PROPERTY_TYPE');
      expect(r.warnings.find((w) => w.code === 'PROPERTY_TYPE_MANUAL_REVIEW'), propertyType).toMatchObject({ manualReview: true });
    }
    expect(validateListingForExport(sampleProject()).warnings.some((w) => w.code === 'PROPERTY_TYPE_MANUAL_REVIEW')).toBe(false);
  });

  describe('매물 유형별 필수 항목 (고시 제2024-748호 제5·6조)', () => {
    const loc = () => sampleProject().listing.location;
    const noMaintenance = { status: 'UNKNOWN' as const, isFixed: true, items: [], itemsUnverifiable: { applied: false, reason: '' }, includedItemsNote: '' };

    it('아파트·오피스텔·빌라(주택·준주택)는 지번과 건물의 동을 요구한다', () => {
      for (const propertyType of ['APARTMENT', 'OFFICETEL', 'VILLA'] as const) {
        const c = codes(edit(sampleProject(), { propertyType, location: { ...loc(), buildingDong: '', jibun: '' } }));
        expect(c, propertyType).toEqual(expect.arrayContaining(['LOCATION_DONG', 'LOCATION_JIBUN']));
      }
    });

    it('동 구분이 없는 건물은 예외 + 사유를 기록하면 통과하고 사유가 없으면 차단한다', () => {
      const exception = (reason: string) => edit(sampleProject(), { propertyType: 'VILLA', location: { ...loc(), buildingDong: '', exception: { applied: true, reason } } });
      expect(codes(exception(''))).toContain('LOCATION_EXCEPTION_REASON');
      const ok = validateListingForExport(exception('단동 건물로 동 표기 없음'));
      expect(ok.blockingErrors).toEqual([]);
      expect(ok.warnings.some((w) => w.code === 'LOCATION_EXCEPTION' && w.manualReview)).toBe(true);
    });

    it('상가는 지번·건물의 동·방 수·관리비를 요구하지 않지만 층·욕실(화장실) 수·방향·주차·사용승인일·건축물 용도는 요구한다', () => {
      const base = { propertyType: 'COMMERCIAL' as const, buildingUse: '제1종 근린생활시설', direction: { value: '남' as const, basis: '주된 출입구' } };
      const relaxed = edit(sampleProject(), { ...base, location: { ...loc(), jibun: '', buildingDong: '' }, rooms: undefined, maintenanceFee: noMaintenance });
      expect(codes(relaxed)).toEqual([]);
      const strict = edit(sampleProject(), {
        ...base,
        buildingUse: '',
        bathrooms: undefined,
        direction: { basis: '' },
        parking: { status: 'UNKNOWN', note: '' },
        useApprovalDate: undefined,
        floor: { exception: { applied: false, reason: '' } },
      });
      expect(codes(strict)).toEqual(expect.arrayContaining(['BUILDING_USE', 'BATHROOMS', 'DIRECTION', 'PARKING_UNKNOWN', 'USE_APPROVAL_DATE', 'FLOOR_TOTAL', 'FLOOR_CURRENT']));
      expect(codes(strict)).not.toContain('ROOMS');
    });

    it('방향 기준은 입력받지 않고 유형별로 자동 표시한다: 주거용은 주실, 상가는 주된 출입구', () => {
      const shop = edit(sampleProject(), { propertyType: 'COMMERCIAL', buildingUse: '판매시설', direction: { value: '남', basis: '' } });
      expect(codes(shop)).toEqual([]);
      expect(detailRows(shop.listing).find(([k]) => k === '방향')?.[1]).toBe('남향 (주된 출입구 기준)');
      expect(detailRows(sampleProject().listing).find(([k]) => k === '방향')?.[1]).toBe('남향 (거실·안방 등 주실 기준)');
    });

    it('상가가 관리비를 입력했다면 미확인을 0원으로 처리하는 것은 막는다', () => {
      const p = edit(sampleProject(), { propertyType: 'COMMERCIAL', buildingUse: '판매시설', maintenanceFee: { ...noMaintenance, monthlyKrw: 0 } });
      expect(codes(p)).toContain('MAINTENANCE_UNKNOWN_AS_ZERO');
    });

    it('토지는 지목을 요구하고, 층·방·욕실·주차·방향·사용승인일·관리비·입주가능일·건물 정보는 요구하지 않는다', () => {
      const land = {
        propertyType: 'LAND' as const,
        landCategory: '대',
        location: { ...loc(), buildingDong: '', complexName: '', jibun: '' },
        floor: { exception: { applied: false, reason: '' } },
        rooms: undefined,
        bathrooms: undefined,
        useApprovalDate: undefined,
        parking: { status: 'UNKNOWN' as const, note: '' },
        direction: { basis: '' },
        moveIn: { type: 'UNKNOWN' as const, immediateConfirmed: false },
        maintenanceFee: noMaintenance,
      };
      expect(codes(edit(sampleProject(), land))).toEqual([]);
      expect(codes(edit(sampleProject(), { ...land, landCategory: '' }))).toEqual(['LAND_CATEGORY']);
    });

    it('기타 유형은 소재지·면적·가격·거래 형태만 요구한다', () => {
      const other = edit(sampleProject(), {
        propertyType: 'OTHER',
        location: { ...loc(), buildingDong: '', complexName: '', jibun: '' },
        floor: { exception: { applied: false, reason: '' } },
        rooms: undefined,
        bathrooms: undefined,
        useApprovalDate: undefined,
        parking: { status: 'UNKNOWN', note: '' },
        direction: { basis: '' },
        moveIn: { type: 'UNKNOWN', immediateConfirmed: false },
        maintenanceFee: noMaintenance,
      });
      expect(codes(other)).toEqual([]);
    });

    it('오피스텔·빌라는 방·욕실·층·방향·입주가능일을 요구한다 (주택·준주택)', () => {
      for (const propertyType of ['OFFICETEL', 'VILLA'] as const) {
        const c = codes(edit(sampleProject(), { propertyType, rooms: undefined, bathrooms: undefined, direction: { basis: '' }, moveIn: { type: 'UNKNOWN', immediateConfirmed: false }, floor: { exception: { applied: false, reason: '' } } }));
        expect(c, propertyType).toEqual(expect.arrayContaining(['ROOMS', 'BATHROOMS', 'DIRECTION', 'MOVE_IN_UNKNOWN', 'FLOOR_TOTAL']));
      }
    });
  });

  it('아파트 외 유형은 주변 매물 비교 카드를 만들지 않고 사유를 남기며, 필수 표시는 유지한다', () => {
    const p = edit(sampleProject(), { propertyType: 'OFFICETEL' });
    const r = validateListingForExport(p);
    expect(r.warnings.some((w) => w.code === 'COMPARISON_APARTMENT_ONLY')).toBe(true);
    expect(r.blockingErrors).toEqual([]);
  });

  it('미확인 즉시입주·도보시간·우위 문구·중개보조원 표시를 차단한다', () => {
    const p = edit(sampleProject(), { highlights: ['즉시입주 가능', '역 도보 3분', '주변 최저가 급매', '실장 직통 연락'] });
    expect(codes(p)).toEqual(expect.arrayContaining(['UNVERIFIED_CLAIM', 'SUPERIORITY_CLAIM', 'ASSISTANT_INFO']));
  });

  it('중개의뢰·거래 가능 상태 확인이 없으면 차단한다', () => {
    const p = edit(sampleProject(), { brokerageRequest: { confirmed: false, evidenceNote: '' }, status: 'UNKNOWN' });
    expect(codes(p)).toEqual(expect.arrayContaining(['NO_BROKERAGE_REQUEST', 'STATUS_UNCONFIRMED']));
  });

  it('중개사무소 필수 표시와 신고된 전화번호를 확인한다', () => {
    const p = reapprove({ ...sampleProject(), office: { ...sampleProject().office, phoneReported: false, registrationNumber: '', brokerName: '' } });
    expect(codes(p)).toEqual(expect.arrayContaining(['OFFICE_PHONE_UNREPORTED', 'OFFICE_REG_NO', 'BROKER_NAME']));
  });
});

describe('5) 사진·비교 자료 권한 미확인 게시 차단', () => {
  it('실제 사진 여부·사용 권한·개인정보 검토가 안 된 사진은 차단한다', () => {
    const p = sampleProject();
    const photos = p.photos.map((x, i) =>
      i === 0 ? { ...x, isActualPhotoOfListing: false } : i === 1 ? { ...x, rights: { status: 'UNCONFIRMED' as const, basis: '' } } : i === 2 ? { ...x, privacy: { ...x.privacy, status: 'PENDING' as const } } : i === 3 ? { ...x, generativeEdited: true } : x,
    );
    expect(codes(reapprove({ ...p, photos }))).toEqual(expect.arrayContaining(['PHOTO_NOT_ACTUAL', 'PHOTO_RIGHTS', 'PHOTO_PRIVACY_PENDING', 'PHOTO_GENERATIVE_EDIT']));
  });

  it('개인정보 체크리스트가 일부만 체크되었으면 차단한다', () => {
    const p = sampleProject();
    const photos = p.photos.map((x, i) => (i === 0 ? { ...x, privacy: { ...x.privacy, checked: { ...x.privacy.checked, doorLock: false } } } : x));
    expect(codes(reapprove({ ...p, photos }))).toContain('PHOTO_PRIVACY_INCOMPLETE');
  });

  it('사진은 최대 10장이며 JPG/PNG 만 허용한다', () => {
    expect(codes(reapprove(sampleProject({ photos: 11 })))).toContain('PHOTO_COUNT');
    const p = sampleProject();
    const photos = p.photos.map((x, i) => (i === 0 ? { ...x, src: 'local-media/a.gif' } : x));
    expect(codes(reapprove({ ...p, photos }))).toContain('PHOTO_FORMAT');
  });

  it('영상 재사용 권한이 확인되지 않은 호가를 카드 표본에 쓰면 차단한다', () => {
    const p = sampleProject();
    const asking = [askingRow(1), askingRow(2), askingRow(3, { usage: { appViewAllowed: true, videoReuseAllowed: false, basis: '' } })];
    const q = reapprove({ ...p, comparison: { ...p.comparison, askingRows: asking, cardSelection: { reported: true, asking: true, nearby: false } } });
    expect(codes(q)).toContain('COMPARISON_NO_VIDEO_RIGHT');
  });

  it('영상 권한이 있는 호가 3건이면 통과한다', () => {
    const p = sampleProject();
    const q = reapprove({ ...p, comparison: { ...p.comparison, askingRows: [askingRow(1), askingRow(2), askingRow(3)], cardSelection: { reported: true, asking: true, nearby: false } } });
    expect(codes(q)).toEqual([]);
  });

  it('출처·확인일이 없는 실거래 자료가 카드 표본에 있으면 차단한다', () => {
    const p = sampleProject();
    const rows = p.comparison.reportedRows.map((r, i) => (i === 0 ? { ...r, verifiedAt: undefined } : r));
    expect(codes(reapprove({ ...p, comparison: { ...p.comparison, reportedRows: rows } }))).toContain('COMPARISON_NO_SOURCE');
  });

  it('호가 목록에 실거래 행이 섞이면 차단한다', () => {
    const p = sampleProject();
    const mixed = { ...p, comparison: { ...p.comparison, askingRows: [p.comparison.reportedRows[0]] } };
    expect(codes(reapprove(mixed))).toContain('MIXED_KIND');
  });
});

describe('6) 승인·무효화·내보내기 차단', () => {
  it('승인 전에는 게시 불가이고 검토용 워터마크만 허용한다', () => {
    const p = sampleProject({ approved: false });
    expect(codes(p)).toContain('NOT_APPROVED');
    expect(planRender(p, 'review').watermark).toBe(WATERMARK_REVIEW);
    const pub = planRender(p, 'publish');
    expect(pub.allowed).toBe(false);
    expect(pub.watermark).toBe(WATERMARK_REVIEW);
  });

  it('승인 후 가격이 바뀌면 승인이 무효가 된다', () => {
    const p = sampleProject();
    expect(planRender(p, 'publish').allowed).toBe(true);
    const changed = { ...p, listing: { ...p.listing, salePriceManwon: 124000 } };
    const r = validateListingForExport(changed);
    expect(r.blockingErrors.map((e) => e.code)).toContain('APPROVAL_INVALIDATED');
    expect(r.blockingErrors.find((e) => e.code === 'APPROVAL_INVALIDATED')!.message).toContain('가격');
    expect(planRender(changed, 'publish').allowed).toBe(false);
  });

  it('승인 후 비교 조건·사진·거래 상태가 바뀌어도 무효가 된다', () => {
    const p = sampleProject();
    const cond = { ...p, comparison: { ...p.comparison, options: { ...p.comparison.options, areaToleranceM2: 3 } } };
    expect(codes(cond)).toContain('APPROVAL_INVALIDATED');
    const rows = { ...p, comparison: { ...p.comparison, reportedRows: p.comparison.reportedRows.slice(1) } };
    expect(codes(rows)).toContain('APPROVAL_INVALIDATED');
    const photos = { ...p, photos: [...p.photos].reverse().map((x, i) => ({ ...x, order: i + 1 })) };
    expect(codes(photos)).toContain('APPROVAL_INVALIDATED');
    const status = { ...p, listing: { ...p.listing, statusCheckedAt: '2026-12-30' } };
    expect(codes(status)).toContain('APPROVAL_INVALIDATED');
  });

  it('승인자가 담당 개업공인중개사와 다르면 차단한다', () => {
    const p = sampleProject();
    expect(codes({ ...p, approval: { ...p.approval!, approvedBy: '다른사람' } })).toContain('APPROVER_MISMATCH');
  });

  it('계약 완료·의뢰 철회는 게시용 내보내기를 막고 기존 게시물 확인을 안내한다', () => {
    for (const status of ['CONTRACT_COMPLETED', 'REQUEST_WITHDRAWN'] as const) {
      const p = edit(sampleProject(), { status });
      const r = validateListingForExport(p);
      const e = r.blockingErrors.find((x) => x.code === status)!;
      expect(e.message).toContain('수정 또는 삭제');
      expect(planRender(p, 'publish').allowed).toBe(false);
    }
  });

  it('테스트 데이터는 승인과 무관하게 ‘테스트용 · 게시 금지’를 유지한다', () => {
    const p = sampleProject({ isTestData: true });
    expect(p.approval).toBeDefined();
    const pub = planRender(p, 'publish');
    expect(pub.allowed).toBe(false);
    expect(pub.watermark).toBe(WATERMARK_TEST);
    expect(planRender(p, 'review').watermark).toBe(WATERMARK_TEST);
  });

  it('모든 조건을 통과한 승인 데이터만 워터마크 없는 게시용이 된다', () => {
    const plan = planRender(sampleProject(), 'publish');
    expect(plan.allowed).toBe(true);
    expect(plan.watermark).toBeNull();
    expect(plan.effectiveMode).toBe('publish');
  });
});
