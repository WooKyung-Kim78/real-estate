import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import sharp from 'sharp';

// 두 MP4 의 같은 시각 프레임을 뽑아 평균 절대 차이(0~255)와 PSNR 을 계산한다
const [a, b] = process.argv.slice(2, 4);
const times = (process.argv[4] ?? '1,2.5,4,6,9,12,18,24,26,30,35,40,45,49').split(',').map(Number);
const ffmpeg = 'C:/Temp/real-estate/node_modules/@remotion/compositor-win32-x64-msvc/ffmpeg.exe';
fs.mkdirSync('out/cmp', { recursive: true });
const grab = (file, t, tag) => {
  const out = `out/cmp/${tag}-${t}.png`;
  spawnSync(ffmpeg, ['-y', '-loglevel', 'error', '-ss', String(t), '-i', file, '-frames:v', '1', out]);
  return out;
};
let worst = 0;
for (const t of times) {
  const fa = grab(a, t, 'a'), fb = grab(b, t, 'b');
  const A = await sharp(fa).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const B = await sharp(fb).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  let sad = 0, sse = 0;
  for (let i = 0; i < A.data.length; i++) { const d = A.data[i] - B.data[i]; sad += Math.abs(d); sse += d * d; }
  const mad = sad / A.data.length, mse = sse / A.data.length;
  const psnr = mse === 0 ? Infinity : 10 * Math.log10((255 * 255) / mse);
  worst = Math.max(worst, mad);
  console.log(`t=${String(t).padEnd(4)} MAD=${mad.toFixed(2)} PSNR=${psnr.toFixed(1)}dB`);
}
console.log(`worst MAD=${worst.toFixed(2)}`);
