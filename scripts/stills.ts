import fs from 'node:fs';
import path from 'node:path';
import { renderStill, selectComposition } from '@remotion/renderer';
import { planRender, type ExportMode } from '../src/lib/exportGuard';
import { parseProject } from '../src/lib/schema';
import { COMPOSITION_ID } from '../src/remotion/constants';
import { findBrowserExecutable, getBundle } from '../src/render/renderVideo';

/**
 * 확인용: 각 장면의 대표 프레임을 JPG 로 저장한다 (휴대폰 화면 가독성 점검용).
 * 사용법: npm run stills -- --project samples/project-with-compare.json [--mode review] [--outdir out/stills]
 */
const arg = (n: string) => {
  const i = process.argv.indexOf(`--${n}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
};

const file = arg('project');
if (!file) throw new Error('--project 가 필요합니다');
const mode = (arg('mode') ?? 'review') as ExportMode;
const outDir = arg('outdir') ?? 'out/stills';
const parsed = parseProject(JSON.parse(fs.readFileSync(file, 'utf8')));
if (!parsed.project) throw new Error(parsed.errors.join('\n'));
const project = parsed.project;
const plan = planRender(project, mode);
fs.mkdirSync(outDir, { recursive: true });
const serveUrl = await getBundle();
const browserExecutable = findBrowserExecutable();
const inputProps = { project, requestedMode: mode };
const composition = await selectComposition({ serveUrl, id: COMPOSITION_ID, inputProps, browserExecutable });
const base = path.basename(file, '.json');
let i = 0;
for (const s of plan.storyboard.scenes) {
  const frame = Math.min(s.from + Math.min(s.duration - 2, 45), composition.durationInFrames - 1);
  const output = path.join(outDir, `${base}-${String(i++).padStart(2, '0')}-${s.type}.jpg`);
  await renderStill({ composition, serveUrl, output, frame, inputProps, imageFormat: 'jpeg', jpegQuality: 90, browserExecutable });
}
console.log(`${i}장 저장: ${outDir}`);
