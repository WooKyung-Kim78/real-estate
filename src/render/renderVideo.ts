import path from 'node:path';
import fs from 'node:fs';
import { bundle } from '@remotion/bundler';
import { renderMedia, selectComposition } from '@remotion/renderer';
import { planRender, ExportBlockedError, type ExportMode, type RenderPlan } from '../lib/exportGuard';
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

export async function renderProject(
  project: Project,
  mode: ExportMode,
  outFile: string,
  opts: { root?: string; onProgress?: (p: number) => void; now?: Date } = {},
): Promise<RenderOutput> {
  const plan = planRender(project, mode, { now: opts.now ?? new Date() });
  if (!plan.allowed) throw new ExportBlockedError(plan);
  fs.mkdirSync(path.dirname(outFile), { recursive: true });
  const serveUrl = await getBundle(opts.root);
  const inputProps = { project, requestedMode: mode };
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
  return { plan, file: outFile };
}
