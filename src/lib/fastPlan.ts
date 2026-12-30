import { motionAt, type PhotoMotion } from './motion';
import { FPS, NARRATION_DELAY, type Storyboard, type TimedScene } from './storyboard';
import type { Project } from './schema';

/**
 * 빠른 렌더(정지 화면 + 합성 방식)에 필요한 순수 계산. Chrome 으로 프레임마다 그리지 않고,
 *  - 글씨·카드는 Remotion 이 장면당 몇 장의 투명 PNG 로 그리고
 *  - 사진의 확대·이동, 장면 전환(크로스페이드), 소리 섞기는 sharp/FFmpeg 가 처리한다.
 * Remotion 화면(ListingVideo)과 같은 모양이 나오도록 아래 식은 CSS(object-fit: cover + transform)와 같은 계산을 한다.
 */

/** 장면 전환: 다음 장면이 앞 장면 위로 이 프레임 수 동안 나타난다 (ListingVideo 의 OVERLAP 과 같은 값) */
export const OVERLAP = 12;
/** 마지막 장면의 페이드 아웃 프레임 수 (ListingVideo 의 SceneView 와 같은 값) */
export const LAST_FADE_OUT = 8;
/** 사진 원본을 작업 해상도로 줄일 때의 여유 배율. 모션의 최대 확대(1.2)보다 커야 항상 축소만 한다 */
export const BASE_HEADROOM = 1.25;
/** 행 등장 애니메이션을 그리는 프레임 간격 (정지 화면을 몇 프레임마다 새로 그릴지) */
export const ANIM_STEP = 2;
/** 배경색 (ListingVideo 의 C.bg) */
export const BG_RGB = { r: 11, g: 18, b: 32 };

export const isPhotoScene = (s: TimedScene): s is Extract<TimedScene, { type: 'intro' | 'photo' }> => s.type === 'intro' || s.type === 'photo';

/** 장면이 화면에 나오는 프레임 수 (마지막이 아니면 다음 장면과 겹치는 만큼 더 길다) */
export const sceneTotal = (sb: Storyboard, i: number): number => sb.scenes[i].duration + (i === sb.scenes.length - 1 ? 0 : OVERLAP);

/** 행이 순서대로 나타나는 정보 카드. 이 장면만 시간에 따라 정지 화면이 바뀐다 (ListingVideo 의 Row) */
export function rowCount(s: TimedScene): number {
  return s.type === 'conditions' || s.type === 'details' || s.type === 'office' ? s.rows.length : 0;
}

/** 장면 안에서 Chrome 으로 그려야 하는 프레임(장면 시작 기준). 첫 번째는 항상 0 이다. */
export function overlayFrames(s: TimedScene): number[] {
  const n = rowCount(s);
  if (!n) return [0];
  const end = 20 + 6 * (n - 1); // 마지막 행의 페이드가 끝나는 프레임
  const out: number[] = [];
  for (let f = 0; f < end; f += ANIM_STEP) out.push(f);
  out.push(end);
  return out;
}

export interface StillRef {
  scene: number;
  /** 장면 시작 기준 프레임 */
  f: number;
}

/** Chrome 이 그릴 정지 화면 목록. 번호 k 가 곧 정지 화면 컴포지션의 프레임 번호이고, 마지막 다음 번호(k = 목록 길이)는 워터마크다. */
export function overlayManifest(sb: Storyboard): StillRef[] {
  return sb.scenes.flatMap((s, scene) => overlayFrames(s).map((f) => ({ scene, f })));
}

/** 장면 프레임 f 에서 쓸 정지 화면 번호(overlayFrames 의 인덱스). f 이하 중 가장 가까운 것을 쓴다. */
export function overlayIndexAt(frames: number[], f: number): number {
  let idx = 0;
  for (let i = 0; i < frames.length; i++) if (frames[i] <= f) idx = i;
  return idx;
}

export interface Layer {
  scene: number;
  /** 장면 시작 기준 프레임 */
  f: number;
  alpha: number;
}

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
const ramp = (f: number, a: number, b: number) => clamp01((f - a) / (b - a));

/** 전체 프레임 g 에서 겹쳐 그릴 장면들(아래→위 순서)과 투명도. ListingVideo 의 Sequence + SceneView 와 같다. */
export function layersAt(sb: Storyboard, g: number): Layer[] {
  const out: Layer[] = [];
  sb.scenes.forEach((s, i) => {
    const total = sceneTotal(sb, i);
    const f = g - s.from;
    if (f < 0 || f >= total) return;
    const last = i === sb.scenes.length - 1;
    const fadeIn = i === 0 ? 1 : ramp(f, 0, OVERLAP);
    const fadeOut = last ? 1 - ramp(f, total - LAST_FADE_OUT, total) : 1;
    out.push({ scene: i, f, alpha: fadeIn * fadeOut });
  });
  return out;
}

export interface PhotoGeometry {
  /** 작업 해상도(원본 × b)에서 출력으로의 배율 */
  r: number;
  /** 작업 해상도 (0,0) 이 출력 화면에서 놓이는 위치(px) */
  ox: number;
  oy: number;
}

/** 작업 해상도로 줄인 사진의 크기. cover 배율 c 에 여유를 곱한 크기다. */
export function baseSize(iw: number, ih: number, W: number, H: number) {
  const c = Math.max(W / iw, H / ih);
  const b = c * BASE_HEADROOM;
  return { c, b, width: Math.max(1, Math.round(iw * b)), height: Math.max(1, Math.round(ih * b)) };
}

/**
 * CSS 와 같은 계산: object-fit: cover + object-position(posX%, posY%) → transform: translate(tx%, ty%) scale(s) (중심 기준).
 *   out = s * (left + c*x - W/2) + W/2 + tx*W/100   (y 도 같은 식)
 * 작업 해상도 좌표 X_b = x*b 로 바꾸면 out = r * X_b + o 꼴이 된다.
 */
export function photoGeometry(motion: PhotoMotion, p: number, iw: number, ih: number, W: number, H: number): PhotoGeometry {
  const m = motionAt(motion, p);
  const { c } = baseSize(iw, ih, W, H);
  const dw = iw * c;
  const dh = ih * c;
  const left = ((W - dw) * m.posX) / 100;
  const top = ((H - dh) * m.posY) / 100;
  return {
    r: m.scale / BASE_HEADROOM,
    ox: m.scale * (left - W / 2) + W / 2 + (m.tx * W) / 100,
    oy: m.scale * (top - H / 2) + H / 2 + (m.ty * H) / 100,
  };
}

export interface CropWindow {
  left: number;
  top: number;
  width: number;
  height: number;
  /** 정수 창을 잘라낸 뒤 남는 소수 이동량(출력 px, 0 이하). sharp.affine 의 입력 이동은 이 값을 r 로 나눈 값이다. */
  dx: number;
  dy: number;
}

/** 출력 W×H 를 만들기 위해 작업 해상도 이미지(bw×bh)에서 잘라낼 정수 창. 소수 이동은 affine 으로 처리해 움직임이 부드럽다. */
export function cropWindow(g: PhotoGeometry, W: number, H: number, bw: number, bh: number): CropWindow {
  const axis = (o: number, size: number, full: number) => {
    const start = Math.min(Math.max(0, Math.floor(-o / g.r)), Math.max(0, full - 1));
    const end = Math.min(full, Math.ceil((size - o) / g.r) + 2);
    return { start, len: Math.max(1, end - start), d: o + g.r * start };
  };
  const x = axis(g.ox, W, bw);
  const y = axis(g.oy, H, bh);
  return { left: x.start, top: y.start, width: x.len, height: y.len, dx: x.d, dy: y.d };
}

// ---------------------------------------------------------------- 소리

export interface AudioPlan {
  seconds: number;
  music: { file: string; volume: number } | null;
  clips: { src: string; startSec: number }[];
}

/** 음악·음성 배치. ListingVideo 의 Music/NarrationAudio 와 같은 규칙: 음성이 있으면 음악은 0.6배, 음성은 장면 시작 NARRATION_DELAY 프레임 뒤. */
export function audioPlan(project: Project, sb: Storyboard): AudioPlan {
  const music = project.audio.music;
  const underNarration = sb.scenes.some((s) => s.narration);
  return {
    seconds: sb.totalFrames / FPS,
    music: music.id && music.volume > 0 ? { file: music.id, volume: underNarration ? music.volume * 0.6 : music.volume } : null,
    clips: sb.scenes.flatMap((s) => (s.narration ? [{ src: s.narration.src, startSec: (s.from + NARRATION_DELAY) / FPS }] : [])),
  };
}

const num = (v: number) => (Math.round(v * 1000) / 1000).toString();

/**
 * 음악(반복·페이드 인 1초·페이드 아웃 1.5초) + 음성 클립(지연)을 섞는 FFmpeg 필터 그래프.
 * 입력 번호: audioInputs 의 순서대로 [1:a], [2:a] … (0 번은 영상). 소리가 없으면 null.
 * Remotion 에 들어 있는 FFmpeg 는 필터가 적어(afade·sidechaincompress 없음) volume 식과 adelay/amix 만 쓴다.
 */
export function buildAudioFilter(plan: AudioPlan, opts: { loudnorm: boolean }): { graph: string; musicInput: boolean } | null {
  if (!plan.music && !plan.clips.length) return null;
  const T = num(plan.seconds);
  const parts: string[] = [];
  const labels: string[] = [];
  let input = 1;
  if (plan.music) {
    const v = num(plan.music.volume);
    parts.push(
      `[${input}:a]atrim=duration=${T},aformat=sample_rates=48000:channel_layouts=stereo,` +
        `volume='${v}*min(1,t/1)*min(1,max(0,(${T}-t)/1.5))':eval=frame[m]`,
    );
    labels.push('[m]');
    input++;
  }
  plan.clips.forEach((c, i) => {
    const ms = Math.max(0, Math.round(c.startSec * 1000));
    parts.push(`[${input}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=${ms}:all=1[n${i}]`);
    labels.push(`[n${i}]`);
    input++;
  });
  const mix = labels.length === 1 ? `${labels[0]}anull` : `${labels.join('')}amix=inputs=${labels.length}:duration=longest:normalize=0`;
  const tail = `atrim=duration=${T}${opts.loudnorm ? ',loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000' : ''}`;
  parts.push(`${mix},${tail}[aout]`);
  return { graph: parts.join(';'), musicInput: !!plan.music };
}
