import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { parseAskingCsv } from '../src/lib/compare/asking';
import { mergeImportedRows, parseMolitCsv } from '../src/lib/compare/molit';
import { ASKING_CSV_HEADERS } from '../src/lib/compare/asking';
import { ProjectSchema, type Project } from '../src/lib/schema';
import { sampleProject, SAMPLE_QUERY_DATE } from '../src/lib/samples';

/**
 * 개발용 가상 샘플 생성: 직접 그린 단색 도형 이미지(사용 권한 문제 없음), 가상 CSV, 샘플 프로젝트 JSON.
 * 실제 매물·사진·사무소 정보가 아니다. 사용법: npm run samples
 */

const root = process.cwd();
const mediaDir = path.join(root, 'public', 'sample-media');
const samplesDir = path.join(root, 'samples');
fs.mkdirSync(mediaDir, { recursive: true });
fs.mkdirSync(samplesDir, { recursive: true });

type RGB = [number, number, number];
function png(w: number, h: number, draw: (px: (x: number, y: number, c: RGB) => void, rect: (x: number, y: number, rw: number, rh: number, c: RGB) => void) => void): Buffer {
  const buf = Buffer.alloc(w * h * 3);
  const px = (x: number, y: number, c: RGB) => {
    if (x < 0 || y < 0 || x >= w || y >= h) return;
    const i = (y * w + x) * 3;
    buf[i] = c[0]; buf[i + 1] = c[1]; buf[i + 2] = c[2];
  };
  const rect = (x: number, y: number, rw: number, rh: number, c: RGB) => {
    for (let yy = Math.max(0, y); yy < Math.min(h, y + rh); yy++) for (let xx = Math.max(0, x); xx < Math.min(w, x + rw); xx++) px(xx, yy, c);
  };
  draw(px, rect);
  const raw = Buffer.alloc((w * 3 + 1) * h);
  for (let y = 0; y < h; y++) {
    raw[y * (w * 3 + 1)] = 0;
    buf.copy(raw, y * (w * 3 + 1) + 1, y * w * 3, (y + 1) * w * 3);
  }
  const chunk = (type: string, data: Buffer) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type), data]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(zlib.crc32(td) >>> 0);
    return Buffer.concat([len, td, crc]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw, { level: 9 })), chunk('IEND', Buffer.alloc(0))]);
}

const rooms: { name: string; w: number; h: number; wall: RGB; floor: RGB; items: (rect: (x: number, y: number, rw: number, rh: number, c: RGB) => void, w: number, h: number) => void }[] = [
  { name: 'room-1', w: 1200, h: 900, wall: [233, 224, 205], floor: [170, 130, 90], items: (r, w, h) => { r(w * 0.1, h * 0.12, w * 0.35, h * 0.35, [150, 200, 235]); r(w * 0.2, h * 0.6, w * 0.5, h * 0.18, [110, 120, 135]); r(w * 0.72, h * 0.55, w * 0.18, h * 0.25, [190, 150, 110]); } },
  { name: 'room-2', w: 1200, h: 900, wall: [245, 245, 240], floor: [200, 195, 185], items: (r, w, h) => { r(0, h * 0.3, w, h * 0.12, [130, 110, 90]); r(w * 0.05, h * 0.42, w * 0.9, h * 0.1, [90, 90, 95]); r(w * 0.6, h * 0.1, w * 0.3, h * 0.15, [225, 225, 225]); } },
  { name: 'room-3', w: 900, h: 1200, wall: [215, 225, 235], floor: [160, 120, 85], items: (r, w, h) => { r(w * 0.15, h * 0.5, w * 0.7, h * 0.22, [245, 245, 245]); r(w * 0.15, h * 0.42, w * 0.7, h * 0.1, [120, 150, 190]); r(w * 0.7, h * 0.1, w * 0.2, h * 0.25, [160, 205, 240]); } },
  { name: 'room-4', w: 1280, h: 720, wall: [210, 230, 232], floor: [150, 170, 175], items: (r, w, h) => { r(w * 0.1, h * 0.4, w * 0.25, h * 0.3, [250, 250, 250]); r(w * 0.6, h * 0.15, w * 0.3, h * 0.35, [190, 210, 220]); r(w * 0.45, h * 0.65, w * 0.12, h * 0.12, [235, 235, 235]); } },
  { name: 'room-5', w: 900, h: 1200, wall: [235, 230, 222], floor: [120, 105, 95], items: (r, w, h) => { r(w * 0.2, h * 0.1, w * 0.6, h * 0.55, [140, 100, 70]); r(w * 0.05, h * 0.7, w * 0.3, h * 0.08, [90, 70, 55]); } },
  { name: 'room-6', w: 1200, h: 900, wall: [200, 225, 245], floor: [130, 150, 120], items: (r, w, h) => { r(0, h * 0.1, w, h * 0.45, [165, 210, 245]); r(w * 0.1, h * 0.55, w * 0.8, h * 0.05, [120, 120, 120]); r(w * 0.5, h * 0.65, w * 0.2, h * 0.2, [190, 150, 90]); } },
];

for (const rm of rooms) {
  const img = png(rm.w, rm.h, (px, rect) => {
    for (let y = 0; y < rm.h; y++) {
      const t = y / rm.h;
      const floor = t > 0.72;
      const base = floor ? rm.floor : rm.wall;
      const shade = floor ? 1 - (t - 0.72) * 0.4 : 1 - t * 0.12;
      for (let x = 0; x < rm.w; x++) px(x, y, [Math.round(base[0] * shade), Math.round(base[1] * shade), Math.round(base[2] * shade)]);
    }
    rm.items((x, y, w, h, c) => rect(Math.round(x), Math.round(y), Math.round(w), Math.round(h), c), rm.w, rm.h);
  });
  fs.writeFileSync(path.join(mediaDir, `${rm.name}.png`), img);
}

// ---- 가상 국토교통부 형식 CSV (안내 행 + 헤더 + 정상/예외 행) ----
const note = '"[조건] 아파트(매매) 계약일자 2026-09-30 ~ 2026-12-29 (가상 개발용 데이터, 실제 거래 아님)"\n"※ 이 파일은 테스트용 가상 데이터입니다."\n';
const saleHeader = 'NO,시군구,번지,본번,부번,단지명,전용면적(㎡),계약년월,계약일,거래금액(만원),동,층,매수자,매도자,건축년도,도로명,해제사유발생일,거래유형,중개사소재지,등기일자';
const mk = (no: number, region: string, bunji: string, name: string, area: string, ym: string, day: string, price: string, floor: string, cancel = '') =>
  `${no},${region},${bunji},${bunji.split('-')[0]},${bunji.split('-')[1] ?? ''},${name},${area},${ym},${day},"${price}",,${floor},,,2009,가상로 10,${cancel},중개거래,서울 마포구,`;
const goodRows = [
  mk(1, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202612', '3', '118,500', '7'),
  mk(2, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202612', '10', '121,000', '15'),
  mk(3, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.50', '202611', '21', '119,800', '9'),
  mk(4, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202611', '2', '122,500', '20'),
  mk(5, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202610', '14', '117,000', '4'),
];
const noiseRows = [
  mk(6, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202612', '1', '110,000', '11', '20261215'), // 취소
  mk(7, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '59.90', '202612', '5', '85,000', '8'), // 면적 범위 밖
  mk(8, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202506', '5', '105,000', '8'), // 90일 밖
  mk(9, '서울특별시 마포구 상암동', '200-1', '가상다온아파트', '84.97', '202612', '5', '126,000', '8'), // 다른 단지
  mk(10, '서울특별시 마포구 성산동', '55-1', '가상한빛아파트', '84.97', '202612', '6', '99,000', '8'), // 이름만 같은 다른 동
  mk(11, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202612', '7', '12억', '8'), // 금액 형식 오류
  mk(12, '서울특별시 마포구 상암동', '123-4', '가상한빛아파트', '84.97', '202613', '7', '120,000', '8'), // 잘못된 계약년월
];
fs.writeFileSync(path.join(samplesDir, 'molit-apt-sale.csv'), `${note}${saleHeader}\n${[...goodRows, ...noiseRows].join('\n')}\n`);
fs.writeFileSync(path.join(samplesDir, 'molit-apt-sale-few.csv'), `${note}${saleHeader}\n${[goodRows[0], goodRows[1], ...noiseRows.slice(0, 4)].join('\n')}\n`);

const rentHeader = 'NO,시군구,번지,본번,부번,단지명,전월세구분,전용면적(㎡),계약년월,계약일,보증금(만원),월세금(만원),층,건축년도,도로명,계약기간,계약구분,갱신요구권사용,종전계약보증금,종전계약월세';
const rent = (no: number, kind: string, dep: string, rentV: string, ym: string, day: string) =>
  `${no},서울특별시 마포구 상암동,123-4,123,4,가상한빛아파트,${kind},84.97,${ym},${day},"${dep}",${rentV},8,2009,가상로 10,202701~202901,신규,,,`;
fs.writeFileSync(
  path.join(samplesDir, 'molit-apt-rent.csv'),
  `"[조건] 아파트(전월세) (가상 개발용 데이터)"\n${rentHeader}\n${[
    rent(1, '월세', '5,000', '120', '202612', '4'),
    rent(2, '월세', '5,000', '125', '202612', '12'),
    rent(3, '월세', '3,000', '150', '202611', '9'),
    rent(4, '전세', '60,000', '0', '202611', '20'),
    rent(5, '전세', '62,000', '0', '202611', '25'),
    rent(6, '전세', '58,500', '0', '202610', '30'),
  ].join('\n')}\n`,
);

// 현재 매물 호가 CSV (자체/제휴 가상 데이터. 일부는 영상 재사용 불가)
const askLine = (id: string, floor: number, price: number, video: 'Y' | 'N', ref = '') =>
  [id, '매매', '가상한빛아파트', '서울특별시', '마포구', '상암동', '123-4', '84.97', floor, price, '', '', '제휴사 가상데이터', '제휴', SAMPLE_QUERY_DATE, 'Y', video, '제휴 계약서(가상)', ref].join(',');
fs.writeFileSync(
  path.join(samplesDir, 'asking.csv'),
  `${ASKING_CSV_HEADERS.join(',')}\n${[askLine('A-1', 3, 124000, 'Y'), askLine('A-2', 9, 126500, 'Y'), askLine('A-3', 17, 128000, 'Y'), askLine('A-4', 12, 125000, 'Y', 'sample-sale-001')].join('\n')}\n`,
);

// ---- 샘플 프로젝트 (모두 isTestData=true → 항상 ‘테스트용 · 게시 금지’) ----
function buildProject(csvName: string, withAsking: boolean, photos: number): Project {
  const base = sampleProject({ photos, approved: false, isTestData: true, reportedCount: 0 });
  const csv = parseMolitCsv({ fileName: csvName, bytes: fs.readFileSync(path.join(samplesDir, csvName)), verifiedAt: SAMPLE_QUERY_DATE });
  const merged = mergeImportedRows([], csv).rows;
  let askingRows = base.comparison.askingRows;
  if (withAsking) {
    askingRows = parseAskingCsv({ fileName: 'asking.csv', bytes: fs.readFileSync(path.join(samplesDir, 'asking.csv')) }).rows;
  }
  return ProjectSchema.parse({
    ...base,
    comparison: { ...base.comparison, reportedRows: merged, askingRows, cardSelection: { reported: true, asking: false, nearby: false } },
  });
}
const out = (name: string, p: Project) => fs.writeFileSync(path.join(samplesDir, name), JSON.stringify(p, null, 2) + '\n');
out('project-with-compare.json', buildProject('molit-apt-sale.csv', true, 8));
const few = buildProject('molit-apt-sale-few.csv', false, 6);
out('project-insufficient-compare.json', { ...few, listing: { ...few.listing, listingId: 'sample-sale-002' } });
console.log('샘플 생성 완료: public/sample-media/*.png, samples/*.csv, samples/project-*.json');
