/**
 * 사진 장면 모션(켄 번스 효과). 사진마다 확대·축소·좌우·상하·대각 이동 중 하나를 랜덤으로 고른다.
 * Remotion 은 같은 프레임이 항상 같은 화면이어야 하므로 Math.random() 대신 photoId 기반의 고정된 난수를 쓴다
 * (미리보기와 MP4 렌더 결과가 같다). 인접한 사진은 같은 모션을 반복하지 않는다.
 *
 * 화면을 항상 꽉 채우도록(object-fit: cover) 배율이 이동 허용량보다 크게 유지된다:
 *   scale(p) >= 1 + 2 * max(|tx|, |ty|) / 100   (tx, ty 는 화면 크기 대비 %)
 */

export type MotionKind = 'zoomIn' | 'zoomOut' | 'panLeft' | 'panRight' | 'panUp' | 'panDown' | 'driftDown' | 'driftUp';

export const MOTION_KINDS: MotionKind[] = ['zoomIn', 'zoomOut', 'panLeft', 'panRight', 'panUp', 'panDown', 'driftDown', 'driftUp'];

export interface PhotoMotion {
  kind: MotionKind;
  scale: [number, number];
  /** object-position 퍼센트 (0=왼쪽/위, 100=오른쪽/아래). 사진이 화면보다 클 때 보이는 영역을 옮긴다 */
  posX: [number, number];
  posY: [number, number];
  /** 화면 크기 대비 % 이동 (배율 여유 안에서만) */
  tx: [number, number];
  ty: [number, number];
}

export function hashString(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const T = 3; // 이동 % (배율 1.08 이상이면 화면 밖이 드러나지 않는다)

export function motionFor(kind: MotionKind, rnd: () => number): PhotoMotion {
  const fx = 40 + rnd() * 20; // 확대·축소의 초점(사진 중심 부근에서 약간 랜덤)
  const fy = 40 + rnd() * 20;
  const hi = 1.14 + rnd() * 0.06; // 1.14~1.20
  switch (kind) {
    case 'zoomIn':
      return { kind, scale: [1.02, hi], posX: [fx, fx], posY: [fy, fy], tx: [0, 0], ty: [0, 0] };
    case 'zoomOut':
      return { kind, scale: [hi, 1.02], posX: [fx, fx], posY: [fy, fy], tx: [0, 0], ty: [0, 0] };
    case 'panRight': // 시점이 오른쪽으로: 내용은 왼쪽으로 흐른다
      return { kind, scale: [1.08, 1.14], posX: [15, 85], posY: [fy, fy], tx: [T, -T], ty: [0, 0] };
    case 'panLeft':
      return { kind, scale: [1.08, 1.14], posX: [85, 15], posY: [fy, fy], tx: [-T, T], ty: [0, 0] };
    case 'panDown':
      return { kind, scale: [1.08, 1.14], posX: [fx, fx], posY: [15, 85], tx: [0, 0], ty: [T, -T] };
    case 'panUp':
      return { kind, scale: [1.08, 1.14], posX: [fx, fx], posY: [85, 15], tx: [0, 0], ty: [-T, T] };
    case 'driftDown': // 대각선 이동 + 확대
      return { kind, scale: [1.08, 1.18], posX: [30, 70], posY: [25, 75], tx: [T, -T], ty: [T, -T] };
    case 'driftUp':
      return { kind, scale: [1.18, 1.08], posX: [70, 30], posY: [75, 25], tx: [-T, T], ty: [-T, T] };
  }
}

/** 사진 ID 순서대로 모션을 정한다. 같은 사진 구성이면 항상 같은 결과이며 인접 모션은 반복되지 않는다. */
export function motionSequence(photoIds: string[]): PhotoMotion[] {
  const out: PhotoMotion[] = [];
  let prev: MotionKind | undefined;
  photoIds.forEach((id, i) => {
    const rnd = mulberry32(hashString(`${id}#${i}`));
    const candidates = MOTION_KINDS.filter((k) => k !== prev);
    const kind = candidates[Math.floor(rnd() * candidates.length)];
    out.push(motionFor(kind, rnd));
    prev = kind;
  });
  return out;
}

const ease = (p: number) => 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, p))); // easeInOutSine
const lerp = (a: [number, number], p: number) => a[0] + (a[1] - a[0]) * ease(p);

export function motionAt(m: PhotoMotion, p: number) {
  return { scale: lerp(m.scale, p), posX: lerp(m.posX, p), posY: lerp(m.posY, p), tx: lerp(m.tx, p), ty: lerp(m.ty, p) };
}
