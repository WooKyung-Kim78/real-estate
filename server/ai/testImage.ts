import sharp from 'sharp';

/** 연결 테스트용 이미지: 파란 배경 위의 빨간 사각형과 노란 원. 매물 사진이 아니며 개인정보가 없다. */
export async function makeConnectionTestImage(): Promise<{ mimeType: 'image/png'; bytes: Uint8Array }> {
  const size = 256;
  const raw = Buffer.alloc(size * size * 3);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      let c: [number, number, number] = [30, 91, 216];
      if (x > 30 && x < 120 && y > 40 && y < 130) c = [220, 40, 40];
      if ((x - 180) ** 2 + (y - 170) ** 2 < 45 ** 2) c = [250, 210, 40];
      raw.set(c, (y * size + x) * 3);
    }
  }
  const png = await sharp(raw, { raw: { width: size, height: size, channels: 3 } }).png().toBuffer();
  return { mimeType: 'image/png', bytes: png };
}
