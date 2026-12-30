import { z } from 'zod';
import { AiDraftSchema, SPACE_LABELS } from './ai/types';
import { DEFAULT_FONT, FONT_IDS } from './fonts';

/**
 * 도메인 스키마. 편집 중인 초안도 표현할 수 있도록 구조 검증은 느슨하게 두고,
 * 게시 가능 여부는 validate.ts 의 validateListingForExport() 가 판단한다.
 * 금액은 만원 단위(…Manwon)로만 보관하며, 누락 값은 undefined 로 남기고 0 으로 바꾸지 않는다.
 */

export const dateStr = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'YYYY-MM-DD 형식이어야 합니다');

export const DealTypeSchema = z.enum(['SALE', 'JEONSE', 'MONTHLY_RENT']);
export type DealType = z.infer<typeof DealTypeSchema>;

export const PropertyTypeSchema = z.enum(['APARTMENT', 'OFFICETEL', 'VILLA', 'COMMERCIAL', 'LAND', 'OTHER']);
export type PropertyType = z.infer<typeof PropertyTypeSchema>;

const ExceptionSchema = z.object({
  applied: z.boolean().default(false),
  reason: z.string().default(''),
});
export type ExceptionRecord = z.infer<typeof ExceptionSchema>;

export { SPACE_LABELS };

export const PhotoSchema = z.object({
  photoId: z.string().min(1),
  /** public/ 기준 상대 경로 (예: local-media/abc.jpg) */
  src: z.string().min(1),
  spaceLabel: z.enum(SPACE_LABELS).default('기타 실내'),
  order: z.number().int(),
  useInVideo: z.boolean().default(true),
  /** 해당 매물(호실)의 실제 사진인지 */
  isActualPhotoOfListing: z.boolean().default(false),
  /** 구조·전망 등을 바꾸는 생성형 보정 여부 */
  generativeEdited: z.boolean().default(false),
  rights: z
    .object({ status: z.enum(['CONFIRMED', 'UNCONFIRMED']).default('UNCONFIRMED'), basis: z.string().default('') })
    .default({}),
  privacy: z
    .object({
      status: z.enum(['PENDING', 'CLEARED', 'ISSUES_FOUND']).default('PENDING'),
      /** 얼굴·우편물·차량번호·도어락 노출 여부를 각각 검토했는지 */
      checked: z
        .object({
          faces: z.boolean().default(false),
          mail: z.boolean().default(false),
          vehiclePlate: z.boolean().default(false),
          doorLock: z.boolean().default(false),
        })
        .default({}),
      reviewedBy: z.string().default(''),
    })
    .default({}),
  width: z.number().optional(),
  height: z.number().optional(),
  sha256: z.string().optional(),
  caption: z.string().default(''),
  /** 편집 화면 전용 직접 작성 설명 (AI 가 자동으로 덮어쓰지 않는다) */
  description: z.string().default(''),
  ai: z
    .object({
      /** 이 사진을 외부 AI 공급자에 전송해도 되는지 (기본 불허) */
      sendAllowed: z.boolean().default(false),
      /** 얼굴·우편물·차량번호·도어락 등을 가린 사본 (원본은 변경하지 않음) */
      maskedSrc: z.string().optional(),
      maskedSha256: z.string().optional(),
      maskedReviewed: z.boolean().default(false),
      captionSource: z.enum(['manual', 'ai']).default('manual'),
      draft: AiDraftSchema.optional(),
    })
    .default({}),
});
export type Photo = z.infer<typeof PhotoSchema>;

export const OfficeProfileSchema = z.object({
  name: z.string().default(''),
  address: z.string().default(''),
  /** 개설등록·변경신고 등으로 신고된 전화번호 */
  phone: z.string().default(''),
  phoneReported: z.boolean().default(false),
  registrationNumber: z.string().default(''),
  /** 개업공인중개사 성명(법인은 대표자 성명). 중개보조원 정보는 보관·표시하지 않는다. */
  brokerName: z.string().default(''),
});
export type OfficeProfile = z.infer<typeof OfficeProfileSchema>;

export const ListingSchema = z.object({
  listingId: z.string().min(1),
  /** 개발·시연용 가상 데이터. true 이면 승인과 무관하게 게시용 내보내기 불가 */
  isTestData: z.boolean().default(false),
  propertyType: PropertyTypeSchema.default('APARTMENT'),
  dealType: DealTypeSchema,
  engagement: z.enum(['BROKER_COMMISSION', 'DIRECT_DEAL']).default('BROKER_COMMISSION'),
  brokerageRequest: z
    .object({
      confirmed: z.boolean().default(false),
      requestedAt: dateStr.optional(),
      evidenceNote: z.string().default(''),
    })
    .default({}),
  status: z.enum(['AVAILABLE', 'CONTRACT_COMPLETED', 'REQUEST_WITHDRAWN', 'UNKNOWN']).default('UNKNOWN'),
  statusCheckedAt: dateStr.optional(),
  location: z
    .object({
      sido: z.string().default(''),
      sigungu: z.string().default(''),
      legalDong: z.string().default(''),
      /** 지번 (예: 123-4) */
      jibun: z.string().default(''),
      complexName: z.string().default(''),
      complexId: z.string().optional(),
      /** 건물의 동 (예: 101동). 호수는 광고에 쓰지 않으므로 보관하지 않는다. */
      buildingDong: z.string().default(''),
      /** 아파트 소재지 표기 예외(지번·건물 동 생략). 적용 시 사유 기록 필수 */
      exception: ExceptionSchema.default({}),
    })
    .default({}),
  exclusiveAreaM2: z.number().optional(),
  /** 건축물 용도(건축법 시행령 별표 1: 근린생활시설·판매시설 등). 상가는 필수 (고시 제6조제4호). 기본값을 두지 않아 기존 승인 해시가 바뀌지 않는다 */
  buildingUse: z.string().optional(),
  /** 토지대장의 지목 (전·답·대 등). 토지는 필수 (고시 제5조제4호) */
  landCategory: z.string().optional(),
  salePriceManwon: z.number().optional(),
  jeonseDepositManwon: z.number().optional(),
  monthlyDepositManwon: z.number().optional(),
  monthlyRentManwon: z.number().optional(),
  floor: z
    .object({
      currentFloor: z.number().optional(),
      totalFloors: z.number().optional(),
      /** 의뢰인이 원하지 않는 경우 해당 층을 저·중·고로 대체하는 예외 */
      exception: ExceptionSchema.default({}),
      band: z.enum(['저층', '중층', '고층']).optional(),
    })
    .default({}),
  moveIn: z
    .object({
      type: z.enum(['DATE', 'IMMEDIATE', 'NEGOTIABLE_PERIOD', 'UNKNOWN']).default('UNKNOWN'),
      date: dateStr.optional(),
      /** NEGOTIABLE_PERIOD: 당사자 합의로 조정 가능한 경우 초·중·하순 */
      period: z.enum(['초순', '중순', '하순']).optional(),
      periodMonth: z.string().optional(),
      /** 즉시입주는 실제로 확인된 경우에만 */
      immediateConfirmed: z.boolean().default(false),
    })
    .default({}),
  rooms: z.number().optional(),
  bathrooms: z.number().optional(),
  useApprovalDate: dateStr.optional(),
  parking: z
    .object({
      status: z.enum(['AVAILABLE', 'NONE', 'UNKNOWN']).default('UNKNOWN'),
      spaces: z.number().optional(),
      note: z.string().default(''),
    })
    .default({}),
  maintenanceFee: z
    .object({
      status: z.enum(['CONFIRMED', 'NONE', 'UNKNOWN']).default('UNKNOWN'),
      monthlyKrw: z.number().optional(),
      isFixed: z.boolean().default(true),
      items: z.array(z.object({ name: z.string(), amountKrw: z.number() })).default([]),
      /** 정액 10만원 이상이나 의뢰인이 세부내역을 제시하지 않아 비목별 금액을 확인할 수 없는 경우 */
      itemsUnverifiable: ExceptionSchema.default({}),
      /** 월평균액 표시 시 포함 비목 설명 */
      includedItemsNote: z.string().default(''),
    })
    .default({}),
  direction: z
    .object({
      value: z.enum(['동', '서', '남', '북', '북동', '북서', '남동', '남서']).optional(),
      /** 거실·안방 등 기준 */
      basis: z.string().default(''),
    })
    .default({}),
  buildingRegistry: z
    .object({
      violationBuilding: z.enum(['YES', 'NO', 'UNKNOWN']).default('UNKNOWN'),
      unregistered: z.enum(['YES', 'NO', 'UNKNOWN']).default('UNKNOWN'),
    })
    .default({}),
  /** 영상 자막에 쓸 수 있는 사용자 문구 (공간별 소개 등). 우위·미확인 문구 검사 대상 */
  highlights: z.array(z.string()).default([]),
  /** 사실 확인을 마친 문구 종류 (즉시입주·도보·옵션) */
  verifiedClaims: z.array(z.enum(['IMMEDIATE_MOVE_IN', 'WALK_TIME', 'OPTIONS'])).default([]),
});
export type Listing = z.infer<typeof ListingSchema>;

export const CompareKindSchema = z.enum(['ASKING', 'REPORTED_TRANSACTION']);
export type CompareKind = z.infer<typeof CompareKindSchema>;

export const ComparisonRowSchema = z.object({
  rowId: z.string().min(1),
  kind: CompareKindSchema,
  dealType: DealTypeSchema,
  complex: z.object({
    name: z.string().default(''),
    sido: z.string().default(''),
    sigungu: z.string().default(''),
    legalDong: z.string().default(''),
    jibun: z.string().default(''),
    complexId: z.string().optional(),
  }),
  exclusiveAreaM2: z.number().optional(),
  floor: z.number().optional(),
  priceManwon: z.number().optional(),
  depositManwon: z.number().optional(),
  monthlyRentManwon: z.number().optional(),
  source: z.object({
    name: z.string().default(''),
    kind: z.enum(['MOLIT_CSV', 'MOLIT_API', 'MANUAL', 'PARTNER_CSV', 'OWN_DATA']),
    fileName: z.string().optional(),
  }),
  /** 자료를 확인(조회·가져오기)한 날 */
  verifiedAt: dateStr.optional(),
  /** 신고 실거래: 계약일 */
  contractDate: dateStr.optional(),
  /** 신고 실거래: 취소(해제) 여부. 자료에 정보가 없으면 UNKNOWN */
  cancelled: z.enum(['YES', 'NO', 'UNKNOWN']).default('UNKNOWN'),
  /** 호가: 앱 조회 허용 / 영상 재사용 허용을 별도로 기록 */
  usage: z
    .object({
      appViewAllowed: z.boolean().default(false),
      videoReuseAllowed: z.boolean().default(false),
      basis: z.string().default(''),
    })
    .default({}),
  /** 호가 행이 홍보 대상 매물 자체임을 확인할 수 있는 식별자 */
  listingRef: z.string().optional(),
  /** 동일 레코드 판별용: 같은 값이 다른 가져오기 배치에서 다시 나타나면 확정 중복 */
  rawHash: z.string().optional(),
  importBatchId: z.string().optional(),
  sourceRowNumber: z.number().optional(),
});
export type ComparisonRow = z.infer<typeof ComparisonRowSchema>;

export const CompareOptionsSchema = z.object({
  /** 앱 기본값(법정 기준 아님) */
  areaToleranceM2: z.number().default(5),
  recentDays: z.number().default(90),
  minSample: z.number().default(3),
  askingMaxAgeDays: z.number().default(7),
  nearby: z
    .object({
      enabled: z.boolean().default(false),
      scope: z.enum(['SAME_LEGAL_DONG', 'LISTED_COMPLEXES']).default('SAME_LEGAL_DONG'),
      complexNames: z.array(z.string()).default([]),
    })
    .default({}),
});
export type CompareOptions = z.infer<typeof CompareOptionsSchema>;

export const ComparisonConfigSchema = z.object({
  /** 조회일 (비교 기준일) */
  queryDate: dateStr.optional(),
  options: CompareOptionsSchema.default({}),
  askingRows: z.array(ComparisonRowSchema).default([]),
  reportedRows: z.array(ComparisonRowSchema).default([]),
  cardSelection: z
    .object({
      reported: z.boolean().default(true),
      asking: z.boolean().default(false),
      nearby: z.boolean().default(false),
    })
    .default({}),
  /** 사용자가 직접 입력한 네이버 부동산 원문 링크 (새 탭 열기 전용) */
  naverUrl: z.string().default(''),
});
export type ComparisonConfig = z.infer<typeof ComparisonConfigSchema>;

export const ApprovalSchema = z.object({
  approvedBy: z.string(),
  approvedAt: z.string(),
  /** 승인 시점 대상 버전 (approval.ts computeVersions) */
  versions: z.object({
    listing: z.string(),
    price: z.string(),
    status: z.string(),
    photos: z.string(),
    comparison: z.string(),
    terms: z.string(),
  }),
  note: z.string().default(''),
});
export type Approval = z.infer<typeof ApprovalSchema>;

/** 매물 메모(AI 정리)에서 가져온 사진 관련 사실. 원문 메모는 보관하지 않는다. 사진 자막 초안의 참고 자료로만 쓰이며 승인 버전에는 포함되지 않는다. */
export const IntakeSchema = z.object({
  analyzedAt: z.string().default(''),
  provider: z.string().default(''),
  model: z.string().default(''),
  photoFacts: z.array(z.object({ space: z.enum(SPACE_LABELS), text: z.string().min(1).max(60) })).max(20).default([]),
  /** 항목으로 옮기지 못한 메모(연세·렌트 조건 등)와 사용자가 적은 내부 메모. 영상·설명란에는 쓰이지 않으며 승인 버전에도 포함되지 않는다 */
  notes: z.array(z.string().min(1).max(200)).max(12).default([]),
});
export type Intake = z.infer<typeof IntakeSchema>;

/** 영상 소리: 배경 음악(public/music 의 파일)과 아나운서 음성(장면별로 미리 만들어 저장한 클립). 승인 대상 버전에는 포함되지 않는다. */
export const MUSIC_FILE_RE = /^[\w.-]{1,80}\.(?:mp3|wav|m4a|ogg)$/i;
export const DEFAULT_MUSIC = 'bright-morning.wav';
export const NarrationClipSchema = z.object({
  /** 장면 낭독 문장의 해시. 문장이 바뀌면 이 클립은 쓰이지 않는다 */
  textHash: z.string().min(1).max(40),
  src: z.string().min(1).max(100),
  seconds: z.number().positive().max(120),
});
export const AudioSchema = z
  .object({
    music: z
      .object({
        id: z.string().regex(MUSIC_FILE_RE).nullable().default(DEFAULT_MUSIC),
        volume: z.number().min(0).max(1).default(0.18),
      })
      .default({}),
    narration: z
      .object({
        enabled: z.boolean().default(false),
        voice: z.string().max(100).default(''),
        generatedAt: z.string().default(''),
        clips: z.array(NarrationClipSchema).max(40).default([]),
      })
      .default({}),
  })
  .default({});
export type AudioConfig = z.infer<typeof AudioSchema>;

export const ProjectSchema = z.object({
  schemaVersion: z.literal(1).default(1),
  listing: ListingSchema,
  office: OfficeProfileSchema,
  photos: z.array(PhotoSchema).default([]),
  comparison: ComparisonConfigSchema.default({}),
  approval: ApprovalSchema.optional(),
  intake: IntakeSchema.optional(),
  /** 영상 글씨체 (표시 방식이며 승인 대상 버전에는 포함되지 않는다) */
  videoFont: z.enum(FONT_IDS).default(DEFAULT_FONT),
  audio: AudioSchema,
});
export type Project = z.infer<typeof ProjectSchema>;

export function parseProject(json: unknown): { project?: Project; errors: string[] } {
  const r = ProjectSchema.safeParse(json);
  if (r.success) return { project: r.data, errors: [] };
  return { errors: r.error.issues.map((i) => `${i.path.join('.') || '(root)'}: ${i.message}`) };
}
