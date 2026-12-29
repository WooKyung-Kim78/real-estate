import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { parseAskingCsv } from './asking';
import { mergeImportedRows, parseMolitCsv } from './molit';
import { computeResults } from './cards';
import { parseProject } from '../schema';

const sample = (n: string) => new Uint8Array(fs.readFileSync(path.join(process.cwd(), 'samples', n)));
const enc = (s: string) => new TextEncoder().encode(s);

describe('국토교통부 CSV 가져오기', () => {
  it('안내 행 뒤의 헤더를 찾고 읽을 수 없는 행은 사유와 함께 보고한다', () => {
    const r = parseMolitCsv({ fileName: 'molit-apt-sale.csv', bytes: sample('molit-apt-sale.csv'), verifiedAt: '2026-12-29' });
    expect(r.fileErrors).toEqual([]);
    expect(r.detected).toBe('SALE');
    expect(r.rows).toHaveLength(10);
    expect(r.errors.map((e) => e.reason)).toEqual([expect.stringContaining('거래금액'), expect.stringContaining('계약')]);
    expect(r.errors.every((e) => e.lineNumber > 0 && e.raw)).toBe(true);
    const cancelled = r.rows.find((x) => x.cancelled === 'YES');
    expect(cancelled?.priceManwon).toBe(110000);
    expect(r.rows[0]).toMatchObject({ kind: 'REPORTED_TRANSACTION', dealType: 'SALE', priceManwon: 118500, contractDate: '2026-12-03', floor: 7 });
  });

  it('필수 열이 없거나 금액 단위가 만원이 아니면 파일 전체를 거부한다', () => {
    const noCol = parseMolitCsv({ fileName: 'a.csv', bytes: enc('시군구,단지명,거래금액(만원)\n서울특별시 마포구 상암동,가상,"100,000"\n'), verifiedAt: '2026-12-29' });
    expect(noCol.rows).toEqual([]);
    expect(noCol.fileErrors[0]).toContain('필수 열');
    const won = parseMolitCsv({
      fileName: 'a.csv',
      bytes: enc('시군구,번지,단지명,전용면적(㎡),계약년월,계약일,거래금액(원),층\n서울특별시 마포구 상암동,1-1,가상,84,202612,1,"1,000,000,000",3\n'),
      verifiedAt: '2026-12-29',
    });
    expect(won.rows).toEqual([]);
    expect(won.fileErrors[0]).toContain('만원이 아닙니다');
  });

  it('헤더가 없으면 오류를 돌려준다', () => {
    expect(parseMolitCsv({ fileName: 'x.csv', bytes: enc('a,b\n1,2\n'), verifiedAt: '2026-12-29' }).fileErrors[0]).toContain('헤더');
  });

  it('전월세 CSV: 전세는 월세금을 비우고(0 으로 두지 않음), 월세는 보증금·월세를 한 행에 쌍으로 보관한다', () => {
    const r = parseMolitCsv({ fileName: 'rent.csv', bytes: sample('molit-apt-rent.csv'), verifiedAt: '2026-12-29' });
    expect(r.errors).toEqual([]);
    const jeonse = r.rows.filter((x) => x.dealType === 'JEONSE');
    const monthly = r.rows.filter((x) => x.dealType === 'MONTHLY_RENT');
    expect(jeonse).toHaveLength(3);
    expect(jeonse.every((x) => x.monthlyRentManwon === undefined && x.depositManwon! > 0)).toBe(true);
    expect(monthly.map((x) => [x.depositManwon, x.monthlyRentManwon])).toEqual([[5000, 120], [5000, 125], [3000, 150]]);
    expect(r.rows.every((x) => x.cancelled === 'UNKNOWN')).toBe(true);
  });

  it('월세 거래의 월세금이 비면 행 오류로 보고한다', () => {
    const csv = '시군구,번지,단지명,전월세구분,전용면적(㎡),계약년월,계약일,보증금(만원),월세금(만원),층\n서울특별시 마포구 상암동,1-1,가상,월세,84,202612,1,"5,000",,3\n';
    const r = parseMolitCsv({ fileName: 'r.csv', bytes: enc(csv), verifiedAt: '2026-12-29' });
    expect(r.rows).toEqual([]);
    expect(r.errors[0].reason).toContain('월세금');
  });

  it('UTF-8 BOM 을 처리하고, 같은 파일을 다시 가져오면 건너뛴다', () => {
    const bytes = new Uint8Array([0xef, 0xbb, 0xbf, ...sample('molit-apt-sale.csv')]);
    const first = parseMolitCsv({ fileName: 's.csv', bytes, verifiedAt: '2026-12-29' });
    expect(first.rows).toHaveLength(10);
    const merged = mergeImportedRows([], first);
    expect(mergeImportedRows(merged.rows, first)).toMatchObject({ skipped: true });
  });

  it('샘플 CSV 로 같은 단지 ±5㎡ 90일 유효 표본 5건을 얻는다', () => {
    const parsed = parseProject(JSON.parse(fs.readFileSync(path.join(process.cwd(), 'samples', 'project-with-compare.json'), 'utf8')));
    expect(parsed.errors).toEqual([]);
    const { reported } = computeResults(parsed.project!);
    expect(reported!.same.included).toHaveLength(5);
    expect(reported!.same.summary).toMatchObject({ n: 5, minManwon: 117000, maxManwon: 122500 });
    const why = Object.fromEntries(reported!.excluded.map((e) => [e.row.sourceRowNumber, e.reason]));
    expect(Object.values(why).sort()).toEqual(['AREA_OUT_OF_RANGE', 'CANCELLED', 'DIFFERENT_COMPLEX', 'DIFFERENT_COMPLEX', 'OUT_OF_PERIOD']);
  });
});

describe('호가 CSV 가져오기', () => {
  it('앱 조회 허용과 영상 재사용 허용을 별도로 기록한다', () => {
    const csv = [
      '거래유형,단지명,시군구,법정동,전용면적,출처,확인일,앱조회허용,영상재사용허용,매매가(만원),보증금(만원),월차임(만원)',
      '매매,가상한빛아파트,마포구,상암동,84.97,제휴,2026-12-28,Y,N,"124,000",,',
      '월세,가상한빛아파트,마포구,상암동,84.97,제휴,2026-12-28,Y,Y,,"5,000",',
      '매매,가상한빛아파트,마포구,상암동,84.97,제휴,2026-12-28,Y,Y,12억,,',
    ].join('\n');
    const r = parseAskingCsv({ fileName: 'a.csv', bytes: enc(csv) });
    expect(r.rows).toHaveLength(1);
    expect(r.rows[0].usage).toMatchObject({ appViewAllowed: true, videoReuseAllowed: false });
    expect(r.errors).toHaveLength(2);
    expect(r.errors[0].reason).toContain('월차임');
  });

  it('샘플 호가 CSV 를 읽는다', () => {
    const r = parseAskingCsv({ fileName: 'asking.csv', bytes: sample('asking.csv') });
    expect(r.errors).toEqual([]);
    expect(r.rows).toHaveLength(4);
    expect(r.rows.at(-1)?.listingRef).toBe('sample-sale-001');
  });
});
