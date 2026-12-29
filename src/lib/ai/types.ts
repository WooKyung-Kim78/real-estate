import { z } from 'zod';

/**
 * AI 사진 설명 공통 타입 (브라우저·서버 공용, Node 의존성 없음).
 * AI 는 사진별 자막 초안만 만든다. 매물 정보·비교 카드·법정 표시사항에는 접근하지 못한다.
 */

export const CAPTION_MAX_CHARS = 30;
export const DESCRIPTION_MAX_SENTENCES = 2;

const sentenceCount = (s: string) => s.trim().split(/(?<=[.!?。])\s+/).filter(Boolean).length;
const hasHangul = (s: string) => /[가-힣]/.test(s);

/** 모델 응답 구조. 서버에서 Zod 로 검증한다. */
export const PhotoCaptionResultSchema = z
  .object({
    caption: z
      .string()
      .trim()
      .min(1, '자막이 비어 있습니다')
      .refine((s) => Array.from(s).length <= CAPTION_MAX_CHARS, `자막은 공백 포함 ${CAPTION_MAX_CHARS}자 이하여야 합니다`)
      .refine((s) => sentenceCount(s) <= 1, '자막은 한 문장이어야 합니다')
      .refine(hasHangul, '자막은 한국어여야 합니다'),
    description: z
      .string()
      .trim()
      .min(1, '설명이 비어 있습니다')
      .refine((s) => sentenceCount(s) <= DESCRIPTION_MAX_SENTENCES, `설명은 최대 ${DESCRIPTION_MAX_SENTENCES}문장이어야 합니다`)
      .refine(hasHangul, '설명은 한국어여야 합니다'),
    needsReview: z.boolean(),
    reviewReason: z.string().nullable(),
  })
  .strict();
export type PhotoCaptionResult = z.infer<typeof PhotoCaptionResultSchema>;

/** 요청 당시의 photoId·이미지 버전에 연결된 초안 */
export const AiDraftSchema = z.object({
  caption: z.string(),
  description: z.string(),
  needsReview: z.boolean(),
  reviewReason: z.string().nullable(),
  provider: z.string(),
  model: z.string(),
  imageVersion: z.string(),
  generatedAt: z.string(),
  /** 사용자가 초안을 직접 편집했는지 */
  edited: z.boolean().default(false),
});
export type AiDraft = z.infer<typeof AiDraftSchema>;

export type CaptionErrorCode =
  | 'AI_DISABLED'
  | 'PROVIDER_UNAVAILABLE'
  | 'CONSENT_REQUIRED'
  | 'NO_KEY'
  | 'AUTH'
  | 'MODEL'
  | 'RATE_LIMIT'
  | 'NETWORK'
  | 'TIMEOUT'
  | 'PROVIDER_ERROR'
  | 'INVALID_RESPONSE'
  | 'PHOTO_NOT_FOUND'
  | 'PHOTO_NOT_ALLOWED'
  | 'IMAGE_ERROR';

/** 사용자에게 보여 줄 안내문. 공급자 원문 오류 메시지(키 조각이 섞일 수 있음)는 사용하지 않는다. */
export const ERROR_MESSAGE: Record<CaptionErrorCode, string> = {
  AI_DISABLED: 'AI 사진 설명이 꺼져 있습니다. 설정에서 켜세요.',
  PROVIDER_UNAVAILABLE: '선택한 AI 공급자를 사용할 수 없습니다. 설정을 확인하세요.',
  CONSENT_REQUIRED: '사진을 외부 AI 공급자에 전송하기 전에 안내 확인이 필요합니다.',
  NO_KEY: 'API 키가 저장되어 있지 않습니다. 설정 > AI 사진 설명에서 선택한 공급자의 API 키를 저장하세요.',
  AUTH: '인증에 실패했습니다. 저장한 API 키가 올바른지, 해당 계정·프로젝트에 모델 사용 권한이 있는지 확인하세요.',
  MODEL: '모델을 사용할 수 없습니다. 모델 ID 가 올바른지, 계정에서 사용 가능한 모델인지 확인하세요.',
  RATE_LIMIT: '사용량 제한(요청 한도 또는 결제 한도)에 도달했습니다. 잠시 후 다시 시도하거나 사용량·결제 설정을 확인하세요.',
  NETWORK: '네트워크 오류로 공급자에 연결하지 못했습니다. 인터넷·프록시·방화벽을 확인하세요.',
  TIMEOUT: '응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요.',
  PROVIDER_ERROR: '공급자 서비스에서 오류가 발생했습니다. 잠시 후 다시 시도하세요.',
  INVALID_RESPONSE: '모델 응답이 요구한 형식(자막 30자 이내 등)과 달라 사용할 수 없습니다. 다시 생성하거나 직접 작성하세요.',
  PHOTO_NOT_FOUND: '사진을 찾을 수 없습니다. 프로젝트를 저장했는지 확인하세요.',
  PHOTO_NOT_ALLOWED: '이 사진은 외부 전송 조건을 충족하지 않습니다.',
  IMAGE_ERROR: '사진을 처리하지 못했습니다. JPG/PNG 파일이 올바른지 확인하세요.',
};

export class CaptionError extends Error {
  constructor(
    public readonly code: CaptionErrorCode,
    /** 로그·진단용 안전한 보조 정보 (공급자 오류 코드 등, 키·본문 제외) */
    public readonly detail?: string,
    message?: string,
  ) {
    super(message ?? ERROR_MESSAGE[code]);
    this.name = 'CaptionError';
  }
  get retryable(): boolean {
    return ['NETWORK', 'TIMEOUT', 'RATE_LIMIT', 'PROVIDER_ERROR', 'INVALID_RESPONSE'].includes(this.code);
  }
}

export interface VisionCaptionInput {
  model: string;
  /** 메타데이터를 제거한 사본 */
  image: { mimeType: 'image/jpeg' | 'image/png'; bytes: Uint8Array };
  /** 사용자가 확인한 공간 라벨 (없으면 보내지 않음) */
  spaceLabel?: string;
  timeoutMs: number;
}

/**
 * 비전 자막 공급자. 새 공급자(예: Google Gemini)는 이 인터페이스를 구현해
 * server/ai/registry.ts 의 레지스트리에 등록하면 된다. 등록된 공급자만 설정 화면에 나타난다.
 */
export interface VisionCaptionProvider {
  readonly id: string;
  readonly label: string;
  readonly defaultModel: string;
  /** 자격 증명 맵에서 이 공급자의 키를 찾는 이름 (사용자별 암호화 보관소에서 복호화한 키를 서버 안에서만 이 이름으로 전달한다) */
  readonly keyEnvName: string;
  /** 외부 전송 안내에 표시하는 공급자별 데이터 취급 설명 (과장 없이 보관 가능성을 밝힌다) */
  readonly dataNotice: string;
  /** 사진이 전송되는 호스트 이름 (예: api.openai.com) */
  destination(): string;
  /** 키가 있는지만 알려 준다. 키 원문은 반환하지 않는다. */
  isKeyConfigured(env: Record<string, string | undefined>): boolean;
  /** 구조화된 JSON 텍스트를 돌려준다. 실패는 CaptionError 로 던진다. */
  generate(input: VisionCaptionInput, env: Record<string, string | undefined>): Promise<{ rawText: string }>;
}
