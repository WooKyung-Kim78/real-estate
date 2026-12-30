import type { AdminUser, ConnectionState, MusicTrack, NarrationResult, ProjectCounts, ProjectEnvelope, ProjectSummary, PublicAiSettings, Role, SessionUser, VoiceInfo, WorkflowStatus, YoutubeProjectState, YoutubeStatus, YoutubeUpload } from '../lib/app-types';
import type { GenerateResult } from '../../server/ai/service';
import type { ExportMode } from '../lib/exportGuard';
import type { IntakeField, IntakePhotoFact, IntakePreview } from '../lib/ai/intake';
import type { Issue } from '../lib/validate';

export type { PublicAiSettings, ConnectionState, SessionUser, AdminUser, ProjectSummary, ProjectCounts, WorkflowStatus, Role };
export type CaptionResponse = GenerateResult;
export type ApiIssue = Issue;
export type IntakeAnalysis = { preview: IntakePreview; provider: string; model: string; analyzedAt: string };
export type { IntakePreview, IntakeField, IntakePhotoFact };

/** 서버 오류: { error: { code, message } } (구형 { error: '문자열' } 도 허용) */
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
    public body?: unknown,
  ) {
    super(message);
  }
}

/** 로그인이 필요하거나 세션이 만료되었을 때 화면이 로그인 페이지로 돌아가도록 알린다 */
let onUnauthorized: (() => void) | undefined;
export const setUnauthorizedHandler = (fn: (() => void) | undefined) => (onUnauthorized = fn);

async function json<T>(r: Response): Promise<T> {
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = body?.error;
    const err = new ApiError(typeof e === 'string' ? e : (e?.message ?? `HTTP ${r.status}`), r.status, typeof e === 'object' ? e?.code : undefined, body);
    if (r.status === 401 && err.code !== 'INVALID_CREDENTIALS') onUnauthorized?.();
    throw err;
  }
  return body as T;
}

/** 상태를 바꾸는 요청에는 X-Requested-With 헤더를 붙인다 (서버가 CSRF 방어로 요구한다). 쿠키는 같은 출처에서만 전송된다. */
const send = (method: string, body?: unknown, extra: Record<string, string> = {}): RequestInit => ({
  method,
  credentials: 'same-origin',
  headers: { 'x-requested-with': 'fetch', ...(body !== undefined ? { 'content-type': 'application/json' } : {}), ...extra },
  body: body !== undefined ? JSON.stringify(body) : undefined,
});
const get = (url: string) => fetch(url, { credentials: 'same-origin' });

export const api = {
  // ---- 인증 ----
  login: (username: string, password: string) => fetch('/api/auth/login', send('POST', { username, password })).then((r) => json<{ user: SessionUser }>(r)),
  logout: () => fetch('/api/auth/logout', send('POST')).then((r) => json<{ ok: true }>(r)),
  me: () => get('/api/auth/me').then((r) => json<{ user: SessionUser }>(r)),
  changePassword: (currentPassword: string, newPassword: string) => fetch('/api/auth/change-password', send('POST', { currentPassword, newPassword })).then((r) => json<{ user: SessionUser }>(r)),

  // ---- 관리자: 사용자 관리 ----
  listUsers: () => get('/api/admin/users').then((r) => json<{ users: AdminUser[] }>(r)),
  createUser: (input: { username: string; displayName: string; password: string; role: Role }) => fetch('/api/admin/users', send('POST', input)).then((r) => json<{ user: AdminUser }>(r)),
  updateUser: (id: string, patch: { displayName?: string; role?: Role; disabled?: boolean; password?: string }) =>
    fetch(`/api/admin/users/${id}`, send('PATCH', patch)).then((r) => json<{ user: AdminUser }>(r)),
  deleteUser: (id: string) => fetch(`/api/admin/users/${id}`, send('DELETE')).then((r) => json<{ ok: true }>(r)),

  // ---- 내 매물 ----
  listProjects: (status?: WorkflowStatus) => get(`/api/projects${status ? `?status=${status}` : ''}`).then((r) => json<{ projects: ProjectSummary[]; counts: ProjectCounts }>(r)),
  /** sample 을 주면 가상 샘플로 시작, 없으면 빈 매물 */
  createProject: (sample?: string) => fetch('/api/projects', send('POST', sample ? { sample } : {})).then((r) => json<ProjectEnvelope>(r)),
  loadProject: (id: string) => get(`/api/projects/${id}`).then((r) => json<ProjectEnvelope>(r)),
  saveProject: (id: string, project: unknown) => fetch(`/api/projects/${id}`, send('PUT', project)).then((r) => json<{ project: unknown; approvalInvalidated: boolean; summary: ProjectSummary }>(r)),
  setProjectStatus: (id: string, status: WorkflowStatus) => fetch(`/api/projects/${id}/status`, send('PATCH', { status })).then((r) => json<{ summary: ProjectSummary }>(r)),
  /** 삭제 상태인 매물만 영구 삭제할 수 있다 */
  purgeProject: (id: string) => fetch(`/api/projects/${id}`, send('DELETE')).then((r) => json<{ ok: true }>(r)),
  listSamples: () => get('/api/samples').then((r) => json<string[]>(r)),

  // ---- 사진·렌더 ----
  /** 응답의 src 는 'user-media/<파일명>' 이며 photoUrl() 로 표시용 URL 을 만든다 */
  uploadPhoto: (id: string, file: File) =>
    fetch(`/api/projects/${id}/photos`, { method: 'POST', credentials: 'same-origin', headers: { 'x-requested-with': 'fetch' }, body: file }).then((r) =>
      json<{ photoId: string; src: string; width?: number; height?: number; sha256: string }>(r),
    ),
  startRender: (id: string, mode: ExportMode) => fetch(`/api/projects/${id}/render`, send('POST', { mode })).then((r) => json<{ jobId: string }>(r)),
  job: (jobId: string) => get(`/api/jobs/${jobId}`).then((r) => json<{ status: 'queued' | 'running' | 'done' | 'failed'; progress: number; file?: string; error?: string }>(r)),
  /** 렌더 결과 파일 주소 (소유자만 접근 가능) */
  outputUrl: (file: string) => `/api/out/${file}`,

  // ---- AI 사진 설명 (사용자별 설정·키. 키 원문을 돌려주는 API 는 없다) ----
  getAiSettings: () => get('/api/settings/ai').then((r) => json<PublicAiSettings>(r)),
  putAiSettings: (patch: { enabled?: boolean; provider?: string; model?: string }) => fetch('/api/settings/ai', send('PUT', patch)).then((r) => json<PublicAiSettings>(r)),
  /** 키는 저장만 가능하고 다시 읽을 수 없다. 서버가 암호화해 보관한다. */
  setAiKey: (provider: string, apiKey: string) => fetch(`/api/settings/ai/keys/${provider}`, send('PUT', { apiKey })).then((r) => json<PublicAiSettings>(r)),
  deleteAiKey: (provider: string) => fetch(`/api/settings/ai/keys/${provider}`, send('DELETE')).then((r) => json<PublicAiSettings>(r)),
  /** 관리자 전용 */
  putCompatSettings: (cfg: { baseUrl: string; label: string; jsonMode: 'json_schema' | 'prompt' }) => fetch('/api/settings/ai/compat', send('PUT', cfg)).then((r) => json<PublicAiSettings>(r)),
  acknowledgeAiConsent: (provider: string, kind: 'photo' | 'text' = 'photo') => fetch('/api/settings/ai/consent', send('POST', { provider, kind })).then((r) => json<PublicAiSettings>(r)),
  /** 매물 메모를 AI 가 읽고 기초 데이터 초안을 만든다 (저장하지 않음). 텍스트 전송 확인(kind:'text')이 먼저 필요하다 */
  analyzeIntake: (text: string) => fetch('/api/intake/analyze', send('POST', { text })).then((r) => json<IntakeAnalysis>(r)),
  /** 사용자가 확인해 체크한 항목만 새 매물로 만든다 */
  createProjectFromIntake: (intake: { fields: { path: string; value: unknown }[]; photoFacts: { space: string; text: string }[]; notes?: string[]; meta: { provider: string; model: string; analyzedAt: string } }) =>
    fetch('/api/projects', send('POST', { intake })).then((r) => json<ProjectEnvelope>(r)),
  testAiConnection: () => fetch('/api/settings/ai/test', send('POST')).then((r) => json<ConnectionState>(r)),
  generateCaption: (projectId: string, photoId: string, imageVersion: string) =>
    fetch(`/api/projects/${projectId}/photos/${photoId}/caption`, send('POST', { imageVersion })).then((r) => json<CaptionResponse>(r)),

  // ---- 영상 소리: 배경 음악 · 아나운서 음성 ----
  listMusic: () => get('/api/music').then((r) => json<{ tracks: MusicTrack[] }>(r)),
  listVoices: () => get('/api/narration/voices').then((r) => json<{ voices: VoiceInfo[]; openaiConsent: boolean }>(r)),
  /** 낭독문(주소·금액 포함)을 OpenAI 로 보내는 것에 대한 확인 */
  acknowledgeTtsConsent: () => fetch('/api/narration/consent', send('POST', { provider: 'openai' })).then((r) => json<{ openaiConsent: true }>(r)),
  /** 저장된 매물 기준으로 장면별 음성을 만들어 서버에 저장하고 결과를 돌려준다. 돌려받은 narration 을 화면의 project.audio.narration 에 반영해야 한다 */
  createNarration: (projectId: string, voice: string) => fetch(`/api/projects/${projectId}/narration`, send('POST', { voice })).then((r) => json<NarrationResult>(r)),

  // ---- YouTube (사용자별 채널 연결. 토큰은 서버에만 있다) ----
  youtubeStatus: () => get('/api/youtube/status').then((r) => json<YoutubeStatus>(r)),
  /** Google 동의 화면 주소를 받는다. 받은 url 로 window.location.assign() 하면 된다. 끝나면 /#/settings?youtube=connected|error 로 돌아온다 */
  youtubeConnect: () => fetch('/api/youtube/connect', send('POST')).then((r) => json<{ url: string }>(r)),
  youtubeDisconnect: () => fetch('/api/youtube/disconnect', send('POST')).then((r) => json<{ ok: true }>(r)),
  youtubeProject: (id: string) => get(`/api/projects/${id}/youtube`).then((r) => json<YoutubeProjectState>(r)),
  /** 승인·게시용 렌더가 있어야 한다. 비공개로 업로드하며 202 로 응답하고 진행은 youtubeProject() 를 폴링해 확인한다 */
  youtubeUpload: (id: string) => fetch(`/api/projects/${id}/youtube/upload`, send('POST', { confirm: true })).then((r) => json<{ upload: YoutubeUpload }>(r)),
  /** 이미 올린 영상을 비공개로 되돌린다 */
  youtubeMakePrivate: (id: string, uploadId: string) => fetch(`/api/projects/${id}/youtube/${uploadId}/private`, send('POST')).then((r) => json<{ upload: YoutubeUpload }>(r)),
  /** YouTube 에서 영상을 삭제한다 (되돌릴 수 없다) */
  youtubeRemove: (id: string, uploadId: string) => fetch(`/api/projects/${id}/youtube/${uploadId}`, send('DELETE')).then((r) => json<{ upload: YoutubeUpload }>(r)),
};
