import path from 'node:path';
import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { bundle } from '@remotion/bundler';
import { renderMedia, selectComposition } from '@remotion/renderer';
import { planRender, ExportBlockedError, type ExportMode, type RenderPlan } from '../lib/exportGuard';
import { USER_MEDIA_FILE_RE } from '../lib/media';
import type { Project } from '../lib/schema';
import { COMPOSITION_ID } from '../remotion/constants';

/**
 * 앱 서버와 CLI 가 공유하는 단일 렌더 진입점.
 * 게시용(publish) 요청은 항상 planRender()(= validateListingForExport) 를 먼저 통과해야 한다.
 */

export interface RenderOutput {
  plan: RenderPlan;
  file: string;
}

let bundleCache: Promise<string> | undefined;
export function getBundle(root = process.cwd()): Promise<string> {
  bundleCache ??= bundle({
    entryPoint: path.join(root, 'src', 'remotion', 'index.ts'),
    publicDir: path.join(root, 'public'),
  });
  return bundleCache;
}

/**
 * 브라우저 경로: BROWSER_EXECUTABLE 환경변수 → 설치된 Chrome/Edge → (없으면) Remotion 이 Chrome Headless Shell 을 내려받는다.
 * 사내망 인증서 등으로 다운로드가 막힌 환경에서는 설치된 Chrome 을 그대로 쓴다.
 */
export function findBrowserExecutable(): string | null {
  const candidates = [
    process.env.BROWSER_EXECUTABLE,
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  ];
  return candidates.find((c): c is string => !!c && fs.existsSync(c)) ?? null;
}

/**
 * 사용자가 올린 사진(user-media/…)을 렌더 중에만 제공하는 임시 로컬 서버. 127.0.0.1 의 임의 포트에서
 * 허용된 파일명(해시.jpg/png)만 읽기 전용으로 내보내고, 렌더가 끝나면 닫는다. 공개 폴더에 사진을 복사하지 않는다.
 */
export async function startMediaServer(dir: string): Promise<{ baseUrl: string; close: () => Promise<void> }> {
  const server = http.createServer((req, res) => {
    const name = decodeURIComponent((req.url ?? '').split('?')[0].replace(/^\/+/, ''));
    if (!USER_MEDIA_FILE_RE.test(name)) return void res.writeHead(404).end();
    const file = path.join(dir, name);
    if (!fs.existsSync(file)) return void res.writeHead(404).end();
    res.writeHead(200, { 'content-type': /\.png$/i.test(name) ? 'image/png' : 'image/jpeg', 'access-control-allow-origin': '*', 'cache-control': 'no-store' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const port = (server.address() as AddressInfo).port;
  return { baseUrl: `http://127.0.0.1:${port}`, close: () => new Promise<void>((resolve) => server.close(() => resolve())) };
}

export async function renderProject(
  project: Project,
  mode: ExportMode,
  outFile: string,
  opts: { root?: string; onProgress?: (p: number) => void; now?: Date; mediaDir?: string } = {},
): Promise<RenderOutput> {
  const plan = planRender(project, mode, { now: opts.now ?? new Date() });
  if (!plan.allowed) throw new ExportBlockedError(plan);
  fs.mkdirSync(path.dirname(outFile), { recursive: true });
  const serveUrl = await getBundle(opts.root);
  const media = opts.mediaDir ? await startMediaServer(opts.mediaDir) : undefined;
  try {
    const inputProps = { project, requestedMode: mode, ...(media ? { mediaBase: media.baseUrl } : {}) };
    const browserExecutable = findBrowserExecutable();
    const composition = await selectComposition({ serveUrl, id: COMPOSITION_ID, inputProps, browserExecutable });
    await renderMedia({
      composition,
      serveUrl,
      browserExecutable,
      codec: 'h264',
      outputLocation: outFile,
      inputProps,
      muted: true,
      pixelFormat: 'yuv420p',
      crf: 20,
      onProgress: ({ progress }) => opts.onProgress?.(progress),
    });
  } finally {
    await media?.close();
  }
  return { plan, file: outFile };
}
