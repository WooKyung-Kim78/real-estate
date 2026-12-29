import { createApproval } from './approval';
import type { ComparisonRow, Photo, Project } from './schema';
import { ProjectSchema, SPACE_LABELS } from './schema';

/** 가상 데이터 생성기. 실제 매물·실존 중개사무소와 무관하며 테스트·샘플 파일 생성에만 쓴다. */

export const SAMPLE_QUERY_DATE = '2026-12-29';
export const SAMPLE_LABELS = ['거실', '주방', '침실', '욕실', '현관', '발코니', '침실', '드레스룸', '거실', '기타 실내'] as const;

export function samplePhotos(n = 8): Photo[] {
  return Array.from({ length: n }, (_, i) =>
    ({
      photoId: `p${i + 1}`,
      src: `sample-media/room-${(i % 6) + 1}.png`,
      spaceLabel: SAMPLE_LABELS[i % SAMPLE_LABELS.length] ?? SPACE_LABELS[0],
      order: i + 1,
      useInVideo: true,
      isActualPhotoOfListing: true,
      generativeEdited: false,
      rights: { status: 'CONFIRMED', basis: '자체 생성 테스트 이미지' },
      privacy: { status: 'CLEARED', checked: { faces: true, mail: true, vehiclePlate: true, doorLock: true }, reviewedBy: '테스트' },
      caption: '',
    }) as Photo,
  );
}

export function reportedRow(i: number, over: Partial<ComparisonRow> = {}): ComparisonRow {
  return {
    rowId: `rt-${i}`,
    kind: 'REPORTED_TRANSACTION',
    dealType: 'SALE',
    complex: { name: '가상한빛아파트', sido: '서울특별시', sigungu: '마포구', legalDong: '상암동', jibun: '123-4' },
    exclusiveAreaM2: 84.97,
    floor: 5 + i,
    priceManwon: 118000 + i * 1500,
    source: { name: '국토교통부 실거래가 공개시스템 CSV', kind: 'MOLIT_CSV', fileName: 'sample.csv' },
    verifiedAt: SAMPLE_QUERY_DATE,
    contractDate: `2026-11-${String(5 + i).padStart(2, '0')}`,
    cancelled: 'NO',
    usage: { appViewAllowed: true, videoReuseAllowed: true, basis: '공공 공개자료' },
    rawHash: `raw${i}`,
    importBatchId: 'b1',
    sourceRowNumber: 20 + i,
    ...over,
  };
}

export function askingRow(i: number, over: Partial<ComparisonRow> = {}): ComparisonRow {
  return {
    rowId: `ask-${i}`,
    kind: 'ASKING',
    dealType: 'SALE',
    complex: { name: '가상한빛아파트', sido: '서울특별시', sigungu: '마포구', legalDong: '상암동', jibun: '123-4' },
    exclusiveAreaM2: 84.97,
    floor: 3 + i * 2,
    priceManwon: 124000 + i * 1000,
    source: { name: '제휴사 가상데이터', kind: 'PARTNER_CSV' },
    verifiedAt: '2026-12-28',
    cancelled: 'UNKNOWN',
    usage: { appViewAllowed: true, videoReuseAllowed: true, basis: '제휴 계약서 가상 근거' },
    rawHash: `ask-raw${i}`,
    importBatchId: 'b2',
    ...over,
  };
}

export interface SampleOptions {
  photos?: number;
  reportedCount?: number;
  isTestData?: boolean;
  approved?: boolean;
}

/** isTestData=false, 모든 검증을 통과하는 승인된 기본 프로젝트(테스트용). 샘플 JSON 은 isTestData=true 로 만든다. */
export function sampleProject(opts: SampleOptions = {}): Project {
  const { photos = 8, reportedCount = 5, isTestData = false, approved = true } = opts;
  const project: Project = ProjectSchema.parse({
    schemaVersion: 1,
    listing: {
      listingId: 'sample-sale-001',
      isTestData,
      propertyType: 'APARTMENT',
      dealType: 'SALE',
      engagement: 'BROKER_COMMISSION',
      brokerageRequest: { confirmed: true, requestedAt: '2026-12-20', evidenceNote: '가상 중개의뢰 확인' },
      status: 'AVAILABLE',
      statusCheckedAt: SAMPLE_QUERY_DATE,
      location: { sido: '서울특별시', sigungu: '마포구', legalDong: '상암동', jibun: '123-4', complexName: '가상한빛아파트', buildingDong: '101동' },
      exclusiveAreaM2: 84.97,
      salePriceManwon: 125000,
      floor: { currentFloor: 12, totalFloors: 25 },
      moveIn: { type: 'DATE', date: '2027-02-15' },
      rooms: 3,
      bathrooms: 2,
      useApprovalDate: '2009-06-12',
      parking: { status: 'AVAILABLE', spaces: 1 },
      maintenanceFee: {
        status: 'CONFIRMED',
        monthlyKrw: 150000,
        isFixed: true,
        items: [
          { name: '일반관리비', amountKrw: 60000 },
          { name: '전기', amountKrw: 20000 },
          { name: '수도', amountKrw: 10000 },
          { name: '난방', amountKrw: 40000 },
          { name: '기타관리비', amountKrw: 20000 },
        ],
      },
      direction: { value: '남', basis: '거실 기준' },
      buildingRegistry: { violationBuilding: 'NO', unregistered: 'NO' },
      highlights: [],
    },
    office: {
      name: '가상 한빛공인중개사사무소',
      address: '서울특별시 마포구 가상로 1, 101호',
      phone: '02-000-0000',
      phoneReported: true,
      registrationNumber: '11000-2026-00001',
      brokerName: '김가상',
    },
    photos: samplePhotos(photos),
    comparison: {
      queryDate: SAMPLE_QUERY_DATE,
      reportedRows: Array.from({ length: reportedCount }, (_, i) => reportedRow(i)),
      askingRows: [],
      cardSelection: { reported: true, asking: false, nearby: false },
    },
  });
  return approved ? { ...project, approval: createApproval(project, project.office.brokerName, '가상 승인', new Date('2026-12-29T09:00:00Z')) } : project;
}
