/** 브라우저·서버 공용 타입 (Node 의존성 없음). 화면과 API 의 계약이다. */

export type Role = 'admin' | 'user';

export interface SessionUser {
  id: string;
  username: string;
  displayName: string;
  role: Role;
  /** 관리자가 발급한 임시 비밀번호이면 true: 로그인 직후 비밀번호를 바꿔야 다른 기능을 쓸 수 있다 */
  mustChangePassword: boolean;
}

/** 매물 작업 상태 (DB 의 workflow_status). 거래 상태(listing.status: 거래 가능/계약 완료 등)와는 별개다. */
export const WORKFLOW_STATUSES = ['saved', 'in_progress', 'completed', 'deleted'] as const;
export type WorkflowStatus = (typeof WORKFLOW_STATUSES)[number];
export const WORKFLOW_LABEL: Record<WorkflowStatus, string> = { saved: '저장', in_progress: '진행중', completed: '완료', deleted: '삭제' };

export interface ProjectSummary {
  id: string;
  title: string;
  workflowStatus: WorkflowStatus;
  createdAt: string;
  updatedAt: string;
  dealType: 'SALE' | 'JEONSE' | 'MONTHLY_RENT';
  /** 예: "매매 12억 5,000만원" */
  priceText: string;
  photoCount: number;
  /** 대표 사진 src (photoUrl() 로 URL 변환) */
  thumbnail?: string;
  /** 담당 개업공인중개사 승인이 유효한지 */
  approved: boolean;
  isTestData: boolean;
}

export type ProjectCounts = Record<WorkflowStatus | 'all', number>;

export interface AdminUser {
  id: string;
  username: string;
  displayName: string;
  role: Role;
  disabled: boolean;
  createdAt: string;
  lastLoginAt?: string;
  /** 삭제 상태가 아닌 매물 수 (내용은 관리자도 볼 수 없다) */
  projectCount: number;
}

export interface ConnectionState {
  status: 'untested' | 'ok' | 'failed';
  testedAt?: string;
  provider?: string;
  model?: string;
  errorCode?: string;
  message?: string;
}

export interface PublicProvider {
  id: string;
  label: string;
  defaultModel: string;
  /** 사진이 전송되는 호스트 */
  destination: string;
  dataNotice: string;
  /** 이 사용자가 이 공급자의 키를 저장했는지 (키 원문은 어디에도 없다) */
  keyConfigured: boolean;
  /** 관리자만 선택·설정할 수 있는 공급자(OpenAI 호환 API) */
  adminOnly: boolean;
}

export interface CompatSettings {
  baseUrl: string;
  label: string;
  jsonMode: 'json_schema' | 'prompt';
}

export interface PublicAiSettings {
  enabled: boolean;
  provider: string;
  model: string;
  providers: PublicProvider[];
  /** 현재 선택한 공급자의 키가 저장되어 있는지 */
  keyConfigured: boolean;
  consentAcknowledged: boolean;
  /** 서버가 공급자를 호출하는 경로: direct | proxy | pac */
  network: 'direct' | 'proxy' | 'pac';
  connection: ConnectionState;
  /** 관리자에게만 내려간다: OpenAI 호환 API 설정 (키 제외) */
  compat?: CompatSettings | null;
}

export interface ProjectEnvelope<P = unknown> {
  id: string;
  project: P;
  workflowStatus: WorkflowStatus;
  updatedAt: string;
}

export const PASSWORD_MIN_LENGTH = 10;
export const USERNAME_RE = /^[a-z0-9][a-z0-9._-]{2,31}$/;

export function passwordProblem(pw: string): string | null {
  if (pw.length < PASSWORD_MIN_LENGTH) return `비밀번호는 ${PASSWORD_MIN_LENGTH}자 이상이어야 합니다`;
  if (pw.length > 128) return '비밀번호는 128자 이하여야 합니다';
  if (!/[A-Za-z]/.test(pw) || !/[0-9]/.test(pw)) return '비밀번호에는 영문과 숫자가 모두 포함되어야 합니다';
  return null;
}
