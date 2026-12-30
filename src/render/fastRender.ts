import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import sharp from 'sharp';
import { openBrowser, renderFrames, selectComposition, RenderInternals } from '@remotion/renderer';
import { ExportBlockedError, planRender, type ExportMode } from '../lib/exportGuard';
import { audioPlan, BG_RGB, buildAudioFilter, cropWindow, isPhotoScene, layersAt, overlayFrames, overlayIndexAt, overlayManifest, photoGeometry, baseSize, sceneTotal, type StillRef } from '../lib/fastPlan';
import { isUserMedia, USER_MEDIA_FILE_RE, userMediaFile } from '../lib/media';
import type { Project } from '../lib/schema';
import { FPS, HEIGHT, WIDTH } from '../lib/storyboard';
import { OVERLAY_COMPOSITION_ID } from '../remotion/constants';
import { findBrowserExecutable, getBundle, sanitizeAudioForRender, type RenderOutput } from './renderVideo';

/**
 * 빠른 렌더: Chrome 으로 프레임마다 그리지 않는다.
 *  1) Remotion(Chrome)이 장면마다 글씨·카드를 투명 PNG 정지 화면으로 그린다 (카드 행 등장만 몇 프레임 간격으로)
 *  2) sharp 가 원본 사진을 줄여 둔 뒤 프레임마다 확대·이동(소수점 보간)하고, 글씨 PNG 를 얹고, 장면 전환을 섞는다
 *  3) Remotion 에 들어 있는 FFmpeg 가 프레임(PNG)과 음악·음성을 받아 H.264/AAC MP4 로 만든다
 * 게시 검증(planRender)은 기존 렌더와 같은 진입점에서 먼저 통과해야 한다. 렌더 중 외부 API 는 호출하지 않는다.
 */

export interface FastRenderOptions {
  root?: string;
  onProgress?: (p: number) => void;
  now?: Date;
  /** 사용자가 올린 사진·음성(user-media) 폴더 */
  mediaDir?: string;
  /** x264 CRF (낮을수록 고화질). 기본 18 */
  crf?: number;
  /** x264 preset. 기본 medium */
  preset?: string;
  /** 동시에 만드는 프레임 수. 기본: CPU 수 - 1 (1~2). 늘리면 빨라지지만 스레드 경쟁으로 CPU 를 더 쓴다 */
  frameConcurrency?: number;
  /** 음량을 -16 LUFS 로 맞춘다. 기본 true */
  loudnorm?: boolean;
  /** 정지 화면을 그릴 때 Chrome 탭 수. 기본 1 (메모리 절약) */
  stillConcurrency?: number;
  /** 단계별 소요 시간 등 진단 메시지 */
  log?: (message: string) => void;
  /** 사진 이동 보간. bicubic(기본, 선명) 또는 bilinear(CPU 를 약 절반만 쓰지만 약간 부드러움) */
  interpolator?: 'bicubic' | 'bilinear';
  /** x264/FFmpeg 스레드 수. 기본: 자동(CPU 수). 작은 서버에서는 메모리를 줄이려고 낮춘다 */
  encodeThreads?: number;
}

type Raw = { data: Buffer; width: number; height: number; channels: 3 | 4 };
interface PhotoBase {
  data: Buffer;
  /** 작업 해상도(원본 × 여유 배율) 크기 */
  bw: number;
  bh: number;
  /** EXIF 회전을 반영한 원본 크기 */
  iw: number;
  ih: number;
}

export function findFfmpeg(): string {
  return process.env.FFMPEG_BIN || RenderInternals.getExecutablePath({ type: 'ffmpeg', indent: false, logLevel: 'error', binariesDirectory: null });
}

function resolvePhotoFile(src: string, root: string, mediaDir?: string): string {
  if (isUserMedia(src)) {
    const name = userMediaFile(src);
    if (!mediaDir) throw new Error('업로드한 사진(user-media)을 쓰려면 mediaDir 가 필요합니다');
    if (!USER_MEDIA_FILE_RE.test(name)) throw new Error(`허용되지 않는 사진 파일명입니다: ${name}`);
    return path.join(mediaDir, name);
  }
  const pub = path.resolve(root, 'public');
  const file = path.resolve(pub, src);
  if (!file.startsWith(pub + path.sep)) throw new Error(`허용되지 않는 사진 경로입니다: ${src}`);
  return file;
}

async function loadPhoto(file: string): Promise<PhotoBase> {
  const meta = await sharp(file, { failOn: 'none', limitInputPixels: 200_000_000 }).metadata();
  const swap = (meta.orientation ?? 1) >= 5;
  const iw = swap ? meta.height! : meta.width!;
  const ih = swap ? meta.width! : meta.height!;
  const size = baseSize(iw, ih, WIDTH, HEIGHT);
  const { data, info } = await sharp(file, { failOn: 'none', limitInputPixels: 200_000_000 })
    .rotate()
    .flatten({ background: '#000000' })
    .resize(size.width, size.height, { kernel: 'lanczos3', fit: 'fill' })
    .toColourspace('srgb')
    .removeAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  return { data, bw: info.width, bh: info.height, iw, ih };
}

/**
 * 글씨·카드 정지 화면(투명 PNG)을 Chrome 으로 한 번에 그린다. 컴포지션이 프레임 번호 k 를 overlayManifest 의 k 번째 정지 화면으로 해석하므로
 * 페이지를 한 번만 열고(탭 1개), 목록의 모든 장(마지막은 워터마크)을 연속으로 그린다.
 */
async function renderOverlayStills(project: Project, mode: ExportMode, manifest: StillRef[], withWatermark: boolean, opts: { serveUrl: string; stillConcurrency: number; onFrame: (done: number, total: number) => void }) {
  const browserExecutable = findBrowserExecutable();
  const browser = await openBrowser('chrome', { browserExecutable, chromiumOptions: {} });
  const out = new Map<number, Buffer>();
  try {
    const inputProps = { project, requestedMode: mode };
    const composition = await selectComposition({ serveUrl: opts.serveUrl, id: OVERLAY_COMPOSITION_ID, inputProps, puppeteerInstance: browser, browserExecutable });
    const frames = Array.from({ length: manifest.length + (withWatermark ? 1 : 0) }, (_, k) => k);
    await renderFrames({
      composition,
      serveUrl: opts.serveUrl,
      inputProps,
      imageFormat: 'png',
      frames,
      outputDir: null,
      puppeteerInstance: browser,
      browserExecutable,
      concurrency: opts.stillConcurrency,
      timeoutInMilliseconds: 120_000,
      onStart: () => undefined,
      onFrameUpdate: (done) => opts.onFrame(done, frames.length),
      onFrameBuffer: (buf, frame) => void out.set(frame, buf),
    });
  } finally {
    await browser.close({ silent: true });
  }
  const stills: Map<number, Buffer>[] = [];
  manifest.forEach((ref, k) => {
    (stills[ref.scene] ??= new Map()).set(ref.f, out.get(k)!);
  });
  return { stills, watermark: withWatermark ? out.get(manifest.length) : undefined };
}

const rgb = (r: Raw) => ({ raw: { width: r.width, height: r.height, channels: r.channels } });

export async function renderProjectFast(rawProject: Project, mode: ExportMode, outFile: string, opts: FastRenderOptions = {}): Promise<RenderOutput> {
  const root = opts.root ?? process.cwd();
  const { project } = sanitizeAudioForRender(rawProject, { root, mediaDir: opts.mediaDir });
  const plan = planRender(project, mode, { now: opts.now ?? new Date() });
  if (!plan.allowed) throw new ExportBlockedError(plan);
  const sb = plan.storyboard;
  const W = WIDTH;
  const H = HEIGHT;
  fs.mkdirSync(path.dirname(outFile), { recursive: true });
  const progress = (p: number) => opts.onProgress?.(Math.min(1, Math.max(0, p)));
  progress(0);
  const interpolator = opts.interpolator ?? (process.env.RENDER_INTERPOLATOR === 'bilinear' ? 'bilinear' : 'bicubic');

  // 1) Chrome: 글씨·카드 정지 화면
  const t0 = Date.now();
  const manifest = overlayManifest(sb);
  const frameLists = sb.scenes.map((s) => ({ frames: overlayFrames(s) }));
  const serveUrl = await getBundle(root);
  const tBundle = Date.now();
  const { stills, watermark } = await renderOverlayStills(project, mode, manifest, !!plan.watermark, {
    serveUrl,
    stillConcurrency: opts.stillConcurrency ?? 1,
    onFrame: (done, total) => progress((done / total) * 0.15),
  });
  const tStills = Date.now();
  opts.log?.(`번들 ${((tBundle - t0) / 1000).toFixed(1)}초 · 정지 화면 ${manifest.length + (plan.watermark ? 1 : 0)}장 ${((tStills - tBundle) / 1000).toFixed(1)}초`);

  // 2) 프레임 합성
  const bg: Raw = { data: Buffer.alloc(W * H * 3), width: W, height: H, channels: 3 };
  for (let i = 0; i < W * H; i++) {
    bg.data[i * 3] = BG_RGB.r;
    bg.data[i * 3 + 1] = BG_RGB.g;
    bg.data[i * 3 + 2] = BG_RGB.b;
  }
  let wmRaw: Raw | undefined;
  if (watermark) {
    const r = await sharp(watermark).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
    wmRaw = { data: r.data, width: r.info.width, height: r.info.height, channels: 4 };
  }

  const photoCache = new Map<number, Promise<PhotoBase>>();
  const overlayCache = new Map<string, Promise<Raw>>();
  const photoOf = (i: number) => {
    let p = photoCache.get(i);
    if (!p) {
      const s = sb.scenes[i];
      if (!isPhotoScene(s)) throw new Error('사진 장면이 아닙니다');
      p = loadPhoto(resolvePhotoFile(s.photo.src, root, opts.mediaDir));
      photoCache.set(i, p);
    }
    return p;
  };
  const overlayOf = (i: number, idx: number, opaque: boolean) => {
    const key = `${i}:${idx}:${opaque ? 3 : 4}`;
    let p = overlayCache.get(key);
    if (!p) {
      const png = stills[i].get(frameLists[i].frames[idx]);
      if (!png) throw new Error(`장면 ${i} 의 정지 화면이 없습니다`);
      p = (async () => {
        const channels = (opaque ? 3 : 4) as 3 | 4;
        const base = opaque ? sharp(png).removeAlpha() : sharp(png).ensureAlpha();
        let { data, info } = await base.raw().toBuffer({ resolveWithObject: true });
        // 워터마크를 정지 화면에 미리 합쳐 두면 프레임마다 따로 얹지 않아도 된다 (‘over’ 합성은 결합법칙이 성립해 결과가 같다)
        if (wmRaw) {
          const merged = sharp(data, { raw: { width: info.width, height: info.height, channels } }).composite([{ input: wmRaw.data, ...rgb(wmRaw) }]);
          data = await (opaque ? merged.removeAlpha() : merged.ensureAlpha()).raw().toBuffer();
        }
        return { data, width: info.width, height: info.height, channels };
      })();
      overlayCache.set(key, p);
    }
    return p;
  };

  // 단계별 누적 시간(ms). 프레임을 하나씩 처리할 때(frameConcurrency=1)만 의미가 있는 진단용 값이다
  const timing: Record<string, number> = {};
  const tm = async <T,>(name: string, fn: () => Promise<T>): Promise<T> => {
    const s = Date.now();
    try {
      return await fn();
    } finally {
      timing[name] = (timing[name] ?? 0) + (Date.now() - s);
    }
  };

  const sceneFrame = async (i: number, f: number): Promise<Raw> => {
    const s = sb.scenes[i];
    const idx = overlayIndexAt(frameLists[i].frames, f);
    if (!isPhotoScene(s)) return overlayOf(i, idx, true);
    const [pb, overlay] = await tm('load', () => Promise.all([photoOf(i), overlayOf(i, idx, false)]));
    const total = sceneTotal(sb, i);
    const g = photoGeometry(s.motion, f / Math.max(1, total - 1), pb.iw, pb.ih, W, H);
    const win = cropWindow(g, W, H, pb.bw, pb.bh);
    const stage1 = await tm('affine', () =>
      sharp(pb.data, { raw: { width: pb.bw, height: pb.bh, channels: 3 } })
        .extract({ left: win.left, top: win.top, width: win.width, height: win.height })
        .affine([[g.r, 0], [0, g.r]], { idx: win.dx / g.r, idy: win.dy / g.r, interpolator, background: '#000000' })
        .raw()
        .toBuffer({ resolveWithObject: true }),
    );
    const data = await tm('overlay', () =>
      sharp(stage1.data, { raw: { width: stage1.info.width, height: stage1.info.height, channels: stage1.info.channels } })
        .extract({ left: 0, top: 0, width: W, height: H })
        .composite([{ input: overlay.data, ...rgb(overlay) }])
        .removeAlpha()
        .raw()
        .toBuffer(),
    );
    return { data, width: W, height: H, channels: 3 };
  };

  const blendOver = (base: Raw, top: Raw, alpha: number): Promise<Raw> =>
    tm('blend', async () => {
      const withAlpha = await sharp(top.data, rgb(top)).ensureAlpha(alpha).raw().toBuffer();
      const data = await sharp(base.data, rgb(base))
        .composite([{ input: withAlpha, raw: { width: W, height: H, channels: 4 } }])
        .removeAlpha()
        .raw()
        .toBuffer();
      return { data, width: W, height: H, channels: 3 };
    });

  // 움직임이 없는 카드가 계속 나오는 동안에는 같은 PNG 를 다시 쓴다
  let lastStatic: { key: string; png: Buffer } | undefined;
  const composeFrame = async (g: number): Promise<Buffer> => {
    const layers = layersAt(sb, g);
    const staticKey =
      layers.length === 1 && layers[0].alpha >= 0.999 && !isPhotoScene(sb.scenes[layers[0].scene]) ? `${layers[0].scene}:${overlayIndexAt(frameLists[layers[0].scene].frames, layers[0].f)}` : undefined;
    if (staticKey && lastStatic?.key === staticKey) return lastStatic.png;
    let acc: Raw | undefined;
    for (const layer of layers) {
      const sf = await sceneFrame(layer.scene, layer.f);
      acc = layer.alpha >= 0.999 ? sf : await blendOver(acc ?? bg, sf, layer.alpha);
    }
    const png = await tm('encode', () => {
      return sharp((acc ?? bg).data, rgb(acc ?? bg)).png({ compressionLevel: 1 }).toBuffer();
    });
    if (staticKey) lastStatic = { key: staticKey, png };
    return png;
  };

  // 3) FFmpeg: 프레임 + 소리 → MP4
  const audio = audioPlan(project, sb);
  const filter = buildAudioFilter(audio, { loudnorm: opts.loudnorm ?? true });
  const inputs: string[] = [];
  if (audio.music) inputs.push('-stream_loop', '-1', '-i', path.join(root, 'public', 'music', audio.music.file));
  for (const c of audio.clips) {
    if (!opts.mediaDir) throw new Error('음성 클립을 쓰려면 mediaDir 가 필요합니다');
    inputs.push('-i', path.join(opts.mediaDir, userMediaFile(c.src)));
  }
  const args = [
    '-y', '-hide_banner', '-loglevel', 'error',
    '-f', 'image2pipe', '-framerate', String(FPS), '-c:v', 'png', '-i', '-',
    ...inputs,
    ...(filter ? ['-filter_complex', filter.graph] : []),
    '-map', '0:v', ...(filter ? ['-map', '[aout]'] : []),
    '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p',
    '-c:v', 'libx264', '-preset', opts.preset ?? process.env.RENDER_PRESET ?? 'medium', '-crf', String(opts.crf ?? 18), '-profile:v', 'high', '-r', String(FPS),
    ...(opts.encodeThreads ?? Number(process.env.RENDER_ENCODE_THREADS || 0) ? ['-threads', String(opts.encodeThreads ?? Number(process.env.RENDER_ENCODE_THREADS))] : []),
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
    ...(filter ? ['-c:a', 'aac', '-b:a', '192k', '-ar', '48000'] : []),
    '-t', String(sb.totalFrames / FPS),
    '-movflags', '+faststart',
    outFile,
  ];
  const ff = spawn(findFfmpeg(), args, { stdio: ['pipe', 'ignore', 'pipe'] });
  let stderr = '';
  ff.stderr.on('data', (d: Buffer) => (stderr = (stderr + d.toString()).slice(-4000)));
  let spawnError: Error | undefined;
  const closed = new Promise<number>((resolve) => {
    ff.on('error', (e) => {
      spawnError = e;
      resolve(-1);
    });
    ff.on('close', (code) => resolve(code ?? -1));
  });
  let stdinError: Error | undefined;
  ff.stdin.on('error', (e) => (stdinError = e));

  const K = Math.max(1, opts.frameConcurrency ?? (Number(process.env.RENDER_FRAME_CONCURRENCY) || Math.min(2, Math.max(1, os.cpus().length - 1))));
  // 프레임을 동시에 K 장 만들 때는 sharp(libvips) 안의 스레드를 1개로 줄여야 스레드 경쟁으로 CPU 를 낭비하지 않는다
  const prevSharpThreads = sharp.concurrency();
  sharp.concurrency(1);
  try {
    for (let g = 0; g < sb.totalFrames; g += K) {
      // 지나간 장면의 사진·정지 화면은 메모리에서 내린다
      sb.scenes.forEach((s, i) => {
        if (s.from + sceneTotal(sb, i) < g) {
          photoCache.delete(i);
          for (const k of [...overlayCache.keys()]) if (k.startsWith(`${i}:`)) overlayCache.delete(k);
        }
      });
      const n = Math.min(K, sb.totalFrames - g);
      const pngs = await Promise.all(Array.from({ length: n }, (_, j) => composeFrame(g + j)));
      for (const png of pngs) {
        if (spawnError) throw new Error(`FFmpeg 를 실행하지 못했습니다: ${spawnError.message}`);
        if (stdinError) throw stdinError;
        if (!ff.stdin.write(png)) await new Promise<void>((r) => ff.stdin.once('drain', () => r()));
      }
      progress(0.15 + (0.85 * Math.min(sb.totalFrames, g + n)) / sb.totalFrames);
    }
    ff.stdin.end();
  } catch (e) {
    ff.kill();
    throw e;
  } finally {
    sharp.concurrency(prevSharpThreads);
  }
  const code = await closed;
  if (spawnError) throw new Error(`FFmpeg 를 실행하지 못했습니다: ${(spawnError as Error).message}`);
  if (code !== 0) throw new Error(`FFmpeg 가 실패했습니다 (코드 ${code}): ${stderr.trim()}`);
  opts.log?.(`프레임 합성·인코딩 ${sb.totalFrames}프레임 ${((Date.now() - tStills) / 1000).toFixed(1)}초 (단계별 ms: ${Object.entries(timing).map(([k, v]) => `${k}=${v}`).join(' ')})`);
  progress(1);
  return { plan, file: outFile };
}
