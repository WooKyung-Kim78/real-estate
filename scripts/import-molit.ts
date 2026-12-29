import fs from 'node:fs';
import path from 'node:path';
import { parseAskingCsv } from '../src/lib/compare/asking';
import { mergeImportedRows, parseMolitCsv, type ImportResult } from '../src/lib/compare/molit';
import { parseProject } from '../src/lib/schema';
import { todayKst } from '../src/lib/format';

/**
 * 국토교통부 실거래가 CSV / 호가 CSV 가져오기.
 * 사용법:
 *   npm run import:molit -- --csv samples/molit-apt-sale.csv                       (요약만 출력)
 *   npm run import:molit -- --csv <file> --project <project.json> [--out <project.json>] [--kind reported|asking] [--date YYYY-MM-DD]
 * 읽을 수 없는 행은 줄 번호와 사유를 출력하며, 누락 값은 0원으로 바꾸지 않는다.
 */
const arg = (n: string) => {
  const i = process.argv.indexOf(`--${n}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
};

const csv = arg('csv');
if (!csv) {
  console.error('사용법: npm run import:molit -- --csv <file.csv> [--project <project.json>] [--out <project.json>] [--kind reported|asking] [--date YYYY-MM-DD]');
  process.exit(1);
}
const kind = arg('kind') ?? 'reported';
const date = arg('date') ?? todayKst();
const bytes = new Uint8Array(fs.readFileSync(csv));
const result: ImportResult =
  kind === 'asking' ? parseAskingCsv({ fileName: path.basename(csv), bytes }) : parseMolitCsv({ fileName: path.basename(csv), bytes, verifiedAt: date });

console.log(`파일: ${csv} (${result.encoding}${result.detected ? `, ${result.detected === 'SALE' ? '매매' : '전월세'}` : ''})`);
for (const e of result.fileErrors) console.error(`파일 오류: ${e}`);
console.log(`읽은 행 ${result.rows.length}건, 읽을 수 없는 행 ${result.errors.length}건`);
for (const e of result.errors) console.log(`  줄 ${e.lineNumber}: ${e.reason}`);
if (result.fileErrors.length) process.exit(2);

const projectFile = arg('project');
if (projectFile) {
  const parsed = parseProject(JSON.parse(fs.readFileSync(projectFile, 'utf8')));
  if (!parsed.project) {
    console.error(parsed.errors.join('\n'));
    process.exit(1);
  }
  const p = parsed.project;
  const key = kind === 'asking' ? 'askingRows' : 'reportedRows';
  const merged = mergeImportedRows(p.comparison[key], result);
  if (merged.skipped) console.log('이미 가져온 파일(같은 내용)이라 건너뛰었습니다.');
  p.comparison[key] = merged.rows;
  p.comparison.queryDate ??= date;
  // 비교 자료가 바뀌므로 기존 승인은 무효이다 (validate 가 다시 차단한다)
  const out = arg('out') ?? projectFile;
  fs.writeFileSync(out, JSON.stringify(p, null, 2) + '\n');
  console.log(`저장: ${out} (${key} ${merged.rows.length}건)`);
}
