import fs from 'node:fs';
import path from 'node:path';
import { ExportBlockedError, planRender, type ExportMode } from '../src/lib/exportGuard';
import { parseProject } from '../src/lib/schema';

/**
 * 사용법: npm run render -- --project <project.json> [--mode review|publish] [--out out/file.mp4]
 * 기본은 워터마크가 있는 검토용(review). publish 는 앱과 동일한 검증을 통과해야 하며, 실패하면 렌더하지 않고 종료 코드 2 를 반환한다.
 */
function arg(name: string): string | undefined {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
}

function printIssues(label: string, issues: { code: string; message: string }[]) {
  if (!issues.length) return;
  console.error(`\n${label} (${issues.length})`);
  for (const i of issues) console.error(`  - [${i.code}] ${i.message}`);
}

async function main() {
  const file = arg('project');
  const mode = (arg('mode') ?? 'review') as ExportMode;
  if (!file || (mode !== 'review' && mode !== 'publish')) {
    console.error('사용법: npm run render -- --project <project.json> [--mode review|publish] [--out out/file.mp4]');
    process.exit(1);
  }
  const parsed = parseProject(JSON.parse(fs.readFileSync(file, 'utf8')));
  if (!parsed.project) {
    console.error('프로젝트 JSON 형식 오류:\n' + parsed.errors.map((e) => `  - ${e}`).join('\n'));
    process.exit(1);
  }
  const project = parsed.project;
  const plan = planRender(project, mode, { now: new Date() });
  printIssues('차단 사유', plan.validation.blockingErrors);
  printIssues('경고', plan.validation.warnings);
  if (!plan.allowed) {
    console.error(`\n렌더를 중단했습니다: ${plan.blockedReason}`);
    process.exit(2);
  }
  const suffix = plan.effectiveMode === 'publish' ? 'publish' : 'review';
  const out = arg('out') ?? path.join('out', `${project.listing.listingId}-${suffix}.mp4`);
  // 렌더 모듈은 게시 가드를 통과한 뒤에만 불러온다 (Remotion 번들러는 무거움)
  const { renderProject } = await import('../src/render/renderVideo');
  let last = -1;
  try {
    await renderProject(project, mode, out, {
      onProgress: (p) => {
        const pct = Math.floor(p * 10) * 10;
        if (pct !== last) console.log(`렌더링 ${pct}%`), (last = pct);
      },
    });
  } catch (e) {
    if (e instanceof ExportBlockedError) {
      console.error(e.message);
      process.exit(2);
    }
    throw e;
  }
  console.log(`\n완료: ${out}${plan.watermark ? `  (워터마크: ${plan.watermark})` : '  (게시용, 워터마크 없음)'}`);
  console.log(`영상 길이 ${plan.storyboard.seconds.toFixed(1)}초`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
