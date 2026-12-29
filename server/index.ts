import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { invalidateApprovalIfChanged } from '../src/lib/approval';
import { planRender, type ExportMode } from '../src/lib/exportGuard';
import { parseProject, type Project } from '../src/lib/schema';
import { AiService, errorBody } from './ai/service';
import { createDefaultRegistry } from './ai/registry';
import { FileSettingsStore } from './ai/settings';

/**
 * 로컬 전용 API 서버 (127.0.0.1). 로그인·클라우드 DB 없음.
 * 프로젝트 JSON 은 data/projects, 사진은 public/local-media 에 저장되며 둘 다 Git 에서 제외된다.
 * 서버는 외부 URL 을 조회·파싱하지 않고, 사진·매물 자료를 외부 API 로 보내지 않는다.
 */

const ROOT = process.cwd();
const PORT = Number(process.env.PORT ?? 8787);
const DATA = path.join(ROOT, 'data', 'projects');
const MEDIA = path.join(ROOT, 'public', 'local-media');
const OUT = path.join(ROOT, 'out');
const SAMPLES = path.join(ROOT, 'samples');
for (const d of [DATA, MEDIA, OUT]) fs.mkdirSync(d, { recursive: true });

const ID_RE = /^[a-zA-Z0-9_-]{1,64}$/;
const MAX_PHOTO_BYTES = 25 * 1024 * 1024;

interface Job {
  id: string;
  status: 'running' | 'done' | 'failed';
  progress: number;
  mode: ExportMode;
  file?: string;
  error?: string;
}
const jobs = new Map<string, Job>();

function send(res: http.ServerResponse, status: number, body: unknown) {
  const data = JSON.stringify(body);
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
  res.end(data);
}

function readBody(req: http.IncomingMessage, limit: number): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let size = 0;
    req.on('data', (c: Buffer) => {
      size += c.length;
      if (size > limit) {
        reject(new Error('요청 본문이 너무 큽니다'));
        req.destroy();
      } else chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

/** 로컬 브라우저 페이지에서 온 요청만 허용 (다른 사이트가 127.0.0.1 서버를 호출하지 못하게 한다) */
function originAllowed(req: http.IncomingMessage): boolean {
  const host = (req.headers.host ?? '').split(':')[0];
  if (host !== '127.0.0.1' && host !== 'localhost') return false;
  const origin = req.headers.origin;
  if (!origin) return true;
  try {
    const h = new URL(origin).hostname;
    return h === '127.0.0.1' || h === 'localhost';
  } catch {
    return false;
  }
}

function imageInfo(buf: Buffer): { ext: 'png' | 'jpg'; width?: number; height?: number } | null {
  if (buf.length > 24 && buf.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))) return { ext: 'png', width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) };
  if (buf.length > 4 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
    let i = 2;
    while (i + 9 < buf.length) {
      if (buf[i] !== 0xff) { i++; continue; }
      const m = buf[i + 1];
      if (m >= 0xc0 && m <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(m)) return { ext: 'jpg', height: buf.readUInt16BE(i + 5), width: buf.readUInt16BE(i + 7) };
      i += 2 + buf.readUInt16BE(i + 2);
    }
    return { ext: 'jpg' };
  }
  return null;
}

const projectFile = (id: string) => path.join(DATA, `${id}.json`);

const registry = createDefaultRegistry(process.env);
const ai = new AiService({
  registry,
  store: new FileSettingsStore(path.join(ROOT, 'data', 'settings.json'), registry),
  env: process.env,
  readProject: (id): Project | null => {
    if (!ID_RE.test(id) || !fs.existsSync(projectFile(id))) return null;
    return parseProject(JSON.parse(fs.readFileSync(projectFile(id), 'utf8'))).project ?? null;
  },
  readPhotoFile: async (src) => {
    // 업로드·샘플 폴더의 JPG/PNG 만 읽는다 (경로 탈출 방지). 원본은 읽기만 한다.
    if (!/^(local-media|sample-media)\/[\w.-]+\.(png|jpe?g)$/i.test(src)) return null;
    const f = path.join(ROOT, 'public', ...src.split('/'));
    return fs.existsSync(f) ? new Uint8Array(fs.readFileSync(f)) : null;
  },
});

async function handle(req: http.IncomingMessage, res: http.ServerResponse) {
  if (!originAllowed(req)) return send(res, 403, { error: '허용되지 않은 출처입니다' });
  const url = new URL(req.url ?? '/', 'http://127.0.0.1');
  const parts = url.pathname.split('/').filter(Boolean);
  const method = req.method ?? 'GET';

  if (parts[0] === 'out' && parts[1] && method === 'GET') {
    const f = path.join(OUT, path.basename(parts[1]));
    if (!fs.existsSync(f)) return send(res, 404, { error: '파일이 없습니다' });
    const stat = fs.statSync(f);
    res.writeHead(200, { 'content-type': 'video/mp4', 'content-length': stat.size, 'content-disposition': `inline; filename="${path.basename(f)}"` });
    return fs.createReadStream(f).pipe(res);
  }
  if (parts[0] !== 'api') return send(res, 404, { error: 'not found' });

  if (parts[1] === 'health') return send(res, 200, { ok: true });

  // AI 사진 설명 설정 (API 키는 환경 변수에서만 읽으며 어떤 응답에도 키 원문을 담지 않는다)
  if (parts[1] === 'settings' && parts[2] === 'ai') {
    try {
      if (!parts[3] && method === 'GET') return send(res, 200, ai.publicSettings());
      if (!parts[3] && method === 'PUT') return send(res, 200, ai.updateSettings(JSON.parse((await readBody(req, 10_000)).toString('utf8') || '{}')));
      if (parts[3] === 'consent' && method === 'POST') return send(res, 200, ai.acknowledgeConsent(JSON.parse((await readBody(req, 10_000)).toString('utf8') || '{}').provider));
      if (parts[3] === 'test' && method === 'POST') return send(res, 200, await ai.testConnection());
    } catch (e) {
      const r = errorBody(e);
      return send(res, r.status, r.body);
    }
  }

  if (parts[1] === 'samples' && method === 'GET') {
    if (!parts[2]) return send(res, 200, fs.readdirSync(SAMPLES).filter((f) => /^project-.*\.json$/.test(f)));
    const f = path.join(SAMPLES, path.basename(parts[2]));
    if (!/^project-.*\.json$/.test(path.basename(f)) || !fs.existsSync(f)) return send(res, 404, { error: '샘플이 없습니다' });
    return send(res, 200, JSON.parse(fs.readFileSync(f, 'utf8')));
  }

  if (parts[1] === 'projects') {
    if (!parts[2] && method === 'GET') {
      const list = fs.readdirSync(DATA).filter((f) => f.endsWith('.json')).map((f) => ({ id: f.slice(0, -5), updatedAt: fs.statSync(path.join(DATA, f)).mtime.toISOString() }));
      return send(res, 200, list);
    }
    const id = parts[2];
    if (!ID_RE.test(id)) return send(res, 400, { error: '프로젝트 ID 는 영문·숫자·-·_ 64자 이하여야 합니다' });

    if (!parts[3] && method === 'GET') {
      if (!fs.existsSync(projectFile(id))) return send(res, 404, { error: '프로젝트가 없습니다' });
      return send(res, 200, JSON.parse(fs.readFileSync(projectFile(id), 'utf8')));
    }
    if (!parts[3] && method === 'PUT') {
      const parsed = parseProject(JSON.parse((await readBody(req, 5_000_000)).toString('utf8')));
      if (!parsed.project) return send(res, 400, { error: '프로젝트 형식 오류', details: parsed.errors });
      // 승인 이후 대상 데이터가 바뀌었으면 기존 승인을 무효화하여 저장한다
      const saved = invalidateApprovalIfChanged(parsed.project);
      fs.writeFileSync(projectFile(id), JSON.stringify(saved, null, 2));
      return send(res, 200, { project: saved, approvalInvalidated: !!parsed.project.approval && !saved.approval });
    }
    if (parts[3] === 'photos' && !parts[4] && method === 'POST') {
      const body = await readBody(req, MAX_PHOTO_BYTES);
      const info = imageInfo(body);
      if (!info) return send(res, 400, { error: 'JPG 또는 PNG 파일만 올릴 수 있습니다' });
      const sha256 = crypto.createHash('sha256').update(body).digest('hex');
      const photoId = `ph-${sha256.slice(0, 10)}`;
      const file = `${photoId}.${info.ext}`;
      fs.writeFileSync(path.join(MEDIA, file), body);
      return send(res, 200, { photoId, src: `local-media/${file}`, width: info.width, height: info.height, sha256 });
    }
    if (parts[3] === 'photos' && parts[4] && parts[5] === 'caption' && method === 'POST') {
      try {
        const body = JSON.parse((await readBody(req, 10_000)).toString('utf8') || '{}');
        return send(res, 200, await ai.generateCaption(id, parts[4], typeof body.imageVersion === 'string' ? body.imageVersion : undefined));
      } catch (e) {
        const r = errorBody(e);
        return send(res, r.status, r.body);
      }
    }
    if (parts[3] === 'render' && method === 'POST') {
      const mode = (JSON.parse((await readBody(req, 10_000)).toString('utf8') || '{}').mode ?? 'review') as ExportMode;
      if (mode !== 'review' && mode !== 'publish') return send(res, 400, { error: 'mode 는 review 또는 publish' });
      if (!fs.existsSync(projectFile(id))) return send(res, 404, { error: '먼저 프로젝트를 저장하세요' });
      const parsed = parseProject(JSON.parse(fs.readFileSync(projectFile(id), 'utf8')));
      if (!parsed.project) return send(res, 400, { error: '저장된 프로젝트 형식 오류', details: parsed.errors });
      // CLI 와 같은 검증(planRender → validateListingForExport)
      const plan = planRender(parsed.project, mode, { now: new Date() });
      if (!plan.allowed) return send(res, 422, { error: plan.blockedReason, blockingErrors: plan.validation.blockingErrors, warnings: plan.validation.warnings });
      const job: Job = { id: crypto.randomUUID(), status: 'running', progress: 0, mode };
      jobs.set(job.id, job);
      const out = path.join(OUT, `${id}-${plan.effectiveMode}-${Date.now()}.mp4`);
      // 번들링·렌더링은 CPU 를 오래 쓰므로 CLI 와 같은 진입점을 별도 프로세스로 실행한다
      // (게시용 검증도 CLI 안에서 다시 실행되므로 앱과 CLI 의 검증이 항상 동일하다)
      const child = spawn(process.execPath, ['--import', 'tsx', 'scripts/render.ts', '--project', projectFile(id), '--mode', mode, '--out', out], { cwd: ROOT });
      let tail = '';
      child.stdout.on('data', (d: Buffer) => {
        const m = [...d.toString().matchAll(/렌더링 (\d+)%/g)].pop();
        if (m) job.progress = Number(m[1]) / 100;
      });
      child.stderr.on('data', (d: Buffer) => (tail = (tail + d.toString()).slice(-1500)));
      child.on('error', (e) => Object.assign(job, { status: 'failed', error: String(e.message) }));
      child.on('close', (code) => {
        if (code === 0 && fs.existsSync(out)) Object.assign(job, { status: 'done', progress: 1, file: path.basename(out) });
        else Object.assign(job, { status: 'failed', error: code === 2 ? '검증 실패로 렌더가 차단되었습니다' : tail.trim().split('\n').slice(-6).join('\n') || `종료 코드 ${code}` });
      });
      return send(res, 202, { jobId: job.id });
    }
  }
  if (parts[1] === 'jobs' && parts[2] && method === 'GET') {
    const job = jobs.get(parts[2]);
    return job ? send(res, 200, job) : send(res, 404, { error: '작업이 없습니다' });
  }
  return send(res, 404, { error: 'not found' });
}

http
  .createServer((req, res) => {
    handle(req, res).catch((e) => send(res, 500, { error: String(e?.message ?? e) }));
  })
  .listen(PORT, '127.0.0.1', () => console.log(`API 서버: http://127.0.0.1:${PORT}`));
