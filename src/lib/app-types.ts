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
  /** 매물 메모(주소·금액 등 텍스트)를 이 공급자에 보내도 된다는 확인. 사진 전송 확인과 별개이며 공급자가 바뀌면 다시 받는다 */
  textConsentAcknowledged: boolean;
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

// ---------- YouTube 연결·게시 ----------

/** GET /api/youtube/status — 사용자의 YouTube 채널 연결 상태 (토큰은 절대 내려가지 않는다) */
export interface YoutubeStatus {
  /** 서버에 Google OAuth 클라이언트(GOOGLE_CLIENT_ID/SECRET)가 설정되어 있는가 */
  configured: boolean;
  connected: boolean;
  channel?: { id: string; title: string };
  connectedAt?: string;
  /** Google Cloud 콘솔에 등록해야 하는 리디렉션 URI */
  redirectUri: string;
  /** 요청하는 권한(범위) 설명 */
  scopeNote: string;
}

export type YoutubeUploadStatus = 'uploading' | 'uploaded' | 'failed' | 'removed';

export interface YoutubeUpload {
  id: string;
  status: YoutubeUploadStatus;
  /** 업로드 당시 공개 범위 또는 이후 앱에서 바꾼 값. 사용자가 YouTube Studio 에서 공개로 바꿨는지는 앱이 알 수 없다 */
  privacy: 'private';
  videoId?: string;
  watchUrl?: string;
  file: string;
  title: string;
  createdAt: string;
  error?: string;
  /** 게시 이후 매물 정보(가격·사진·상태·비교·조건)가 바뀌었다 → 기존 영상 수정·삭제 확인 필요 */
  stale: boolean;
}

export interface YoutubeBlocker {
  code: 'NOT_CONFIGURED' | 'NOT_CONNECTED' | 'NO_RENDER' | 'STALE_RENDER' | 'EXPORT_BLOCKED' | 'COPY_WARNING' | 'DESCRIPTION_TOO_LONG' | 'ALREADY_UPLOADED' | 'UPLOAD_IN_PROGRESS' | 'PROJECT_DELETED';
  message: string;
}

/** GET /api/projects/:id/youtube */
export interface YoutubeProjectState {
  status: YoutubeStatus;
  uploads: YoutubeUpload[];
  /** 지금 업로드할 수 있는가. ok=false 이면 blockers 에 사유가 들어 있다 */
  publishable: { ok: boolean; blockers: YoutubeBlocker[]; file: string | null };
  /** 업로드될 제목·설명 (승인된 같은 데이터로 서버가 생성. 사용자가 고칠 수 없다) */
  copy: { title: string; description: string; descriptionBytes: number; descriptionMaxBytes: number };
  /** 계약 완료·의뢰 철회 상태에서 게시된 영상이 남아 있으면 담당자 확인 문구가 들어 있다 */
  attention: string | null;
}

// ---------- 영상 소리 (배경 음악·아나운서 음성) ----------
export interface MusicTrack {
  /** public/music 의 파일명 (project.audio.music.id 에 그대로 넣는다) */
  id: string;
  label: string;
}

export interface VoiceInfo {
  /** 'sapi:<Windows 음성 이름>' 또는 'openai:<목소리>' (project.audio.narration.voice 에 그대로 넣는다) */
  id: string;
  label: string;
  provider: 'sapi' | 'openai';
  available: boolean;
  /** 쓸 수 없는 이유 또는 데이터 취급 안내 (openai 는 낭독문이 외부로 전송됨) */
  note: string;
}

export interface NarrationClipInfo {
  textHash: string;
  src: string;
  seconds: number;
}

export interface NarrationResult {
  narration: { enabled: boolean; voice: string; generatedAt: string; clips: NarrationClipInfo[] };
  scenes: number;
}

export const PASSWORD_MIN_LENGTH = 10;
export const USERNAME_RE = /^[a-z0-9][a-z0-9._-]{2,31}$/;

export function passwordProblem(pw: string): string | null {
  if (pw.length < PASSWORD_MIN_LENGTH) return `비밀번호는 ${PASSWORD_MIN_LENGTH}자 이상이어야 합니다`;
  if (pw.length > 128) return '비밀번호는 128자 이하여야 합니다';
  if (!/[A-Za-z]/.test(pw) || !/[0-9]/.test(pw)) return '비밀번호에는 영문과 숫자가 모두 포함되어야 합니다';
  return null;
}
