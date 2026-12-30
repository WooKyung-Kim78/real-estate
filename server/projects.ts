import crypto from 'node:crypto';
import { WORKFLOW_STATUSES, type ProjectCounts, type ProjectSummary, type WorkflowStatus } from '../src/lib/app-types';
import { isUserMedia, userMediaFile } from '../src/lib/media';
import { projectTitle, summarizeProject } from '../src/lib/projectSummary';
import { parseProject, type Project } from '../src/lib/schema';
import type { Db } from './db';
import { nowIso } from './db';

export interface ProjectRecord {
  id: string;
  ownerId: string;
  workflowStatus: WorkflowStatus;
  createdAt: string;
  updatedAt: string;
  project: Project;
}

interface Row {
  id: string;
  owner_id: string;
  workflow_status: WorkflowStatus;
  title: string;
  created_at: string;
  updated_at: string;
  data: string;
}

export const isWorkflowStatus = (v: unknown): v is WorkflowStatus => typeof v === 'string' && (WORKFLOW_STATUSES as readonly string[]).includes(v);

/** 매물 저장소. 모든 조회·수정이 ownerId 를 조건으로 하므로 다른 사용자의 매물은 존재하지 않는 것처럼 보인다. */
export class ProjectRepo {
  constructor(private readonly db: Db) {}

  private toRecord(r: Row): ProjectRecord | null {
    const parsed = parseProject(JSON.parse(r.data));
    if (!parsed.project) return null;
    return { id: r.id, ownerId: r.owner_id, workflowStatus: r.workflow_status, createdAt: r.created_at, updatedAt: r.updated_at, project: parsed.project };
  }

  create(ownerId: string, project: Project, status: WorkflowStatus = 'saved'): ProjectRecord {
    const id = 'p_' + crypto.randomBytes(9).toString('hex');
    const now = nowIso();
    this.db.prepare('INSERT INTO projects (id, owner_id, workflow_status, title, created_at, updated_at, data) VALUES (?,?,?,?,?,?,?)').run(id, ownerId, status, projectTitle(project), now, now, JSON.stringify(project));
    return this.get(ownerId, id)!;
  }

  get(ownerId: string, id: string): ProjectRecord | null {
    const r = this.db.prepare('SELECT * FROM projects WHERE id = ? AND owner_id = ?').get(id, ownerId) as Row | undefined;
    return r ? this.toRecord(r) : null;
  }

  save(ownerId: string, id: string, project: Project): ProjectRecord | null {
    const res = this.db.prepare('UPDATE projects SET data = ?, title = ?, updated_at = ? WHERE id = ? AND owner_id = ?').run(JSON.stringify(project), projectTitle(project), nowIso(), id, ownerId);
    return Number(res.changes) ? this.get(ownerId, id) : null;
  }

  setStatus(ownerId: string, id: string, status: WorkflowStatus): ProjectRecord | null {
    const res = this.db.prepare('UPDATE projects SET workflow_status = ?, updated_at = ? WHERE id = ? AND owner_id = ?').run(status, nowIso(), id, ownerId);
    return Number(res.changes) ? this.get(ownerId, id) : null;
  }

  /** 영구 삭제는 ‘삭제’ 상태인 매물만 가능하다. 삭제한 매물이 참조하던 사진 파일 중 더 이상 쓰이지 않는 것의 이름을 돌려준다. */
  purge(ownerId: string, id: string): { ok: boolean; orphanFiles: string[]; reason?: 'NOT_FOUND' | 'NOT_DELETED' } {
    const rec = this.get(ownerId, id);
    if (!rec) return { ok: false, orphanFiles: [], reason: 'NOT_FOUND' };
    if (rec.workflowStatus !== 'deleted') return { ok: false, orphanFiles: [], reason: 'NOT_DELETED' };
    this.db.prepare('DELETE FROM projects WHERE id = ? AND owner_id = ?').run(id, ownerId);
    const still = this.referencedFiles(ownerId);
    return { ok: true, orphanFiles: [...mediaFilesOf(rec.project)].filter((f) => !still.has(f)) };
  }

  /** 사용자의 모든 매물이 참조하는 업로드 사진 파일 이름 */
  referencedFiles(ownerId: string): Set<string> {
    const out = new Set<string>();
    for (const r of this.db.prepare('SELECT data FROM projects WHERE owner_id = ?').all(ownerId) as { data: string }[]) {
      const p = parseProject(JSON.parse(r.data)).project;
      if (p) for (const f of mediaFilesOf(p)) out.add(f);
    }
    return out;
  }

  list(ownerId: string, status?: WorkflowStatus): ProjectSummary[] {
    const rows = (status
      ? this.db.prepare('SELECT * FROM projects WHERE owner_id = ? AND workflow_status = ? ORDER BY updated_at DESC').all(ownerId, status)
      : this.db.prepare("SELECT * FROM projects WHERE owner_id = ? AND workflow_status != 'deleted' ORDER BY updated_at DESC").all(ownerId)) as unknown as Row[];
    const out: ProjectSummary[] = [];
    for (const r of rows) {
      const rec = this.toRecord(r);
      if (rec) out.push(summarizeProject(rec.id, rec.project, rec));
    }
    return out;
  }

  /** all 은 삭제를 제외한 전체 */
  counts(ownerId: string): ProjectCounts {
    const c: ProjectCounts = { all: 0, saved: 0, in_progress: 0, completed: 0, deleted: 0 };
    for (const r of this.db.prepare('SELECT workflow_status AS s, COUNT(*) AS n FROM projects WHERE owner_id = ? GROUP BY workflow_status').all(ownerId) as { s: WorkflowStatus; n: number }[]) {
      c[r.s] = r.n;
      if (r.s !== 'deleted') c.all += r.n;
    }
    return c;
  }

  summary(ownerId: string, id: string): ProjectSummary | null {
    const rec = this.get(ownerId, id);
    return rec ? summarizeProject(rec.id, rec.project, rec) : null;
  }
}

export function mediaFilesOf(project: Project): Set<string> {
  const out = new Set<string>();
  for (const p of project.photos) {
    for (const src of [p.src, p.ai.maskedSrc]) if (src && isUserMedia(src)) out.add(userMediaFile(src));
  }
  for (const c of project.audio.narration.clips) if (isUserMedia(c.src)) out.add(userMediaFile(c.src));
  return out;
}
