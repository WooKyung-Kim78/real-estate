import type { GenerateResult, PublicAiSettings } from '../../server/ai/service';
import type { ConnectionState } from '../../server/ai/settings';
import type { ExportMode } from '../lib/exportGuard';
import type { Issue } from '../lib/validate';

export type { PublicAiSettings, ConnectionState };
export type CaptionResponse = GenerateResult;

/** 서버 오류: { error: '문자열' } 또는 { error: { code, message } } */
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

async function json<T>(r: Response): Promise<T> {
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = body?.error;
    throw new ApiError(typeof e === 'string' ? e : (e?.message ?? `HTTP ${r.status}`), r.status, typeof e === 'object' ? e?.code : undefined, body);
  }
  return body as T;
}

const jsonBody = (method: string, body: unknown): RequestInit => ({ method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });

export const api = {
  listProjects: () => fetch('/api/projects').then((r) => json<{ id: string; updatedAt: string }[]>(r)),
  loadProject: (id: string) => fetch(`/api/projects/${id}`).then((r) => json<unknown>(r)),
  saveProject: (id: string, project: unknown) =>
    fetch(`/api/projects/${id}`, { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify(project) }).then((r) =>
      json<{ project: unknown; approvalInvalidated: boolean }>(r),
    ),
  listSamples: () => fetch('/api/samples').then((r) => json<string[]>(r)),
  loadSample: (name: string) => fetch(`/api/samples/${name}`).then((r) => json<unknown>(r)),
  uploadPhoto: (id: string, file: File) =>
    fetch(`/api/projects/${id}/photos`, { method: 'POST', body: file }).then((r) => json<{ photoId: string; src: string; width?: number; height?: number; sha256: string }>(r)),
  startRender: (id: string, mode: ExportMode) =>
    fetch(`/api/projects/${id}/render`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ mode }) }).then((r) => json<{ jobId: string }>(r)),
  job: (jobId: string) => fetch(`/api/jobs/${jobId}`).then((r) => json<{ status: 'running' | 'done' | 'failed'; progress: number; file?: string; error?: string }>(r)),

  // AI 사진 설명 (키 원문을 읽거나 반환하는 API 는 없다)
  getAiSettings: () => fetch('/api/settings/ai').then((r) => json<PublicAiSettings>(r)),
  putAiSettings: (patch: { enabled?: boolean; provider?: string; model?: string }) => fetch('/api/settings/ai', jsonBody('PUT', patch)).then((r) => json<PublicAiSettings>(r)),
  acknowledgeAiConsent: (provider: string) => fetch('/api/settings/ai/consent', jsonBody('POST', { provider })).then((r) => json<PublicAiSettings>(r)),
  testAiConnection: () => fetch('/api/settings/ai/test', { method: 'POST' }).then((r) => json<ConnectionState>(r)),
  generateCaption: (projectId: string, photoId: string, imageVersion: string) =>
    fetch(`/api/projects/${projectId}/photos/${photoId}/caption`, jsonBody('POST', { imageVersion })).then((r) => json<CaptionResponse>(r)),
};

export type ApiIssue = Issue;
