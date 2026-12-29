import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { sampleProject } from '../src/lib/samples';

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'cli-guard-'));
afterAll(() => fs.rmSync(tmp, { recursive: true, force: true }));

function runCli(project: unknown, args: string[]) {
  const file = path.join(tmp, 'project.json');
  fs.writeFileSync(file, JSON.stringify(project));
  const out = path.join(tmp, 'out.mp4');
  const r = spawnSync(process.execPath, ['--import', 'tsx', 'scripts/render.ts', '--project', file, '--out', out, ...args], { encoding: 'utf8', cwd: process.cwd() });
  return { ...r, out };
}

describe('6) CLI 게시용 렌더 진입점도 같은 검증을 실행한다', () => {
  it('승인되지 않은 프로젝트의 publish 렌더를 차단한다 (종료 코드 2, 파일 미생성)', () => {
    const r = runCli(sampleProject({ approved: false }), ['--mode', 'publish']);
    expect(r.status).toBe(2);
    expect(r.stderr).toContain('NOT_APPROVED');
    expect(r.stderr).toContain('렌더를 중단');
    expect(fs.existsSync(r.out)).toBe(false);
  }, 60_000);

  it('승인 후 가격이 바뀐 프로젝트도 차단한다', () => {
    const p = sampleProject();
    const r = runCli({ ...p, listing: { ...p.listing, salePriceManwon: 130000 } }, ['--mode', 'publish']);
    expect(r.status).toBe(2);
    expect(r.stderr).toContain('APPROVAL_INVALIDATED');
  }, 60_000);

  it('테스트 데이터는 승인되어 있어도 publish 를 차단한다', () => {
    const r = runCli(sampleProject({ isTestData: true }), ['--mode', 'publish']);
    expect(r.status).toBe(2);
    expect(r.stderr).toContain('TEST_DATA');
    expect(fs.existsSync(r.out)).toBe(false);
  }, 60_000);

  it('잘못된 모드·형식 오류는 종료 코드 1 이다', () => {
    expect(runCli(sampleProject(), ['--mode', 'bogus']).status).toBe(1);
    expect(runCli({ listing: {} }, []).status).toBe(1);
  }, 60_000);
});
