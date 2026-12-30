import type { ComparisonCard } from './compare/cards';
import { DEAL_LABEL, formatArea } from './format';
import { conditionRows, detailRows, officeRows, regionText, type FactRow } from './facts';
import { areaShort } from './property';
import { findClip, sceneNarrationText, type SceneClip } from './narration';
import { motionSequence, type PhotoMotion } from './motion';
import type { Photo, Project } from './schema';

export const FPS = 30;
export const WIDTH = 1080;
export const HEIGHT = 1920;
const TARGET = 50 * FPS;
const MIN_TOTAL = 45 * FPS;
const MAX_TOTAL = 55 * FPS;
const INTRO = 3 * FPS;
const INFO = 5 * FPS;
const COMPARE = 7 * FPS;
const OFFICE = 5 * FPS;
const MAX_ROWS_PER_CARD = 5;
/** 장면이 시작된 뒤 음성이 나오기까지의 여유(프레임) */
export const NARRATION_DELAY = 8;

export type Scene =
  | { type: 'intro'; photo: Photo; headline: string; subline: string; motion: PhotoMotion }
  | { type: 'photo'; photo: Photo; index: number; total: number; motion: PhotoMotion }
  | { type: 'conditions'; rows: FactRow[]; part: number; parts: number }
  | { type: 'details'; rows: FactRow[]; part: number; parts: number }
  | { type: 'compare'; card: ComparisonCard }
  | { type: 'office'; rows: FactRow[] };

export type TimedScene = Scene & { from: number; duration: number; narration?: SceneClip };

export interface Storyboard {
  scenes: TimedScene[];
  totalFrames: number;
  seconds: number;
  warnings: string[];
}

function chunk<T>(rows: T[], n: number): T[][] {
  const parts = Math.max(1, Math.ceil(rows.length / n));
  const size = Math.ceil(rows.length / parts);
  return Array.from({ length: parts }, (_, i) => rows.slice(i * size, (i + 1) * size));
}

/**
 * 영상 구성: 인트로 3초(대표 실사진) → 사용자 지정 순서의 실내 사진 → 거래조건 → 매물 상세
 * → 비교 카드(승인된 카드만, 카드당 7초) → 중개사무소·문의.
 * 정보가 많으면 글씨를 줄이지 않고 카드를 나누거나 길이를 늘린다.
 */
export function buildStoryboard(project: Project, cards: ComparisonCard[]): Storyboard {
  const warnings: string[] = [];
  const photos = project.photos.filter((p) => p.useInVideo).sort((a, b) => a.order - b.order);
  const l = project.listing;
  const scenes: { scene: Scene; duration: number; kind: 'fixed' | 'photo'; narration?: SceneClip }[] = [];
  // 사진마다 랜덤(고정 시드) 모션. 같은 사진 구성이면 항상 같은 결과라 미리보기와 렌더가 일치한다
  const motions = motionSequence(photos.map((p) => p.photoId));

  if (photos.length) {
    scenes.push({
      kind: 'fixed',
      duration: INTRO,
      scene: {
        type: 'intro',
        photo: photos[0],
        headline: regionText(l) || '소재지 확인 불가',
        subline: `${DEAL_LABEL[l.dealType]} · ${areaShort(l.propertyType)} ${formatArea(l.exclusiveAreaM2)}`,
        motion: motions[0],
      },
    });
  }
  const body = photos.length > 1 ? photos.slice(1) : [];
  body.forEach((photo, i) => scenes.push({ kind: 'photo', duration: 0, scene: { type: 'photo', photo, index: i + 1, total: body.length, motion: motions[i + 1] } }));

  const cond = chunk(conditionRows(l), MAX_ROWS_PER_CARD);
  cond.forEach((rows, i) => scenes.push({ kind: 'fixed', duration: INFO, scene: { type: 'conditions', rows, part: i + 1, parts: cond.length } }));
  const det = chunk(detailRows(l), MAX_ROWS_PER_CARD);
  det.forEach((rows, i) => scenes.push({ kind: 'fixed', duration: INFO, scene: { type: 'details', rows, part: i + 1, parts: det.length } }));
  for (const card of cards) scenes.push({ kind: 'fixed', duration: COMPARE, scene: { type: 'compare', card } });
  scenes.push({ kind: 'fixed', duration: OFFICE, scene: { type: 'office', rows: officeRows(project) } });

  const fixedTotal = () => scenes.filter((s) => s.kind === 'fixed').reduce((a, s) => a + s.duration, 0);
  const photoScenes = scenes.filter((s) => s.kind === 'photo');
  if (photoScenes.length) {
    const fit = (min: number, max: number) => Math.max(min, Math.min(max, Math.floor((TARGET - fixedTotal()) / photoScenes.length)));
    let per = fit(2.5 * FPS, 7 * FPS);
    if (fixedTotal() + per * photoScenes.length > MAX_TOTAL) per = fit(2 * FPS, 7 * FPS);
    if (fixedTotal() + per * photoScenes.length < MIN_TOTAL) per = fit(2.5 * FPS, 9 * FPS) || per;
    photoScenes.forEach((s) => (s.duration = per));
  }
  // 아나운서 음성: 현재 문장·목소리와 일치하는 클립이 있는 장면은 음성이 끝날 때까지(앞뒤 여유 포함) 길이를 늘린다
  if (project.audio.narration.enabled) {
    let missing = 0;
    for (const s of scenes) {
      const text = sceneNarrationText(s.scene, project);
      const clip = findClip(project, text);
      if (clip) {
        s.narration = clip;
        s.duration = Math.max(s.duration, Math.ceil((clip.seconds + 0.5) * FPS) + NARRATION_DELAY);
      } else if (text) missing++;
    }
    if (missing) warnings.push(`아나운서 음성이 없거나 최신이 아닌 장면이 ${missing}개 있습니다 (해당 장면은 음성 없이 나옵니다). 음성을 다시 만드세요.`);
  }
  // 아직 짧으면 정보 카드를 늘려 읽을 시간을 확보
  let total = scenes.reduce((a, s) => a + s.duration, 0);
  if (total < MIN_TOTAL) {
    const stretch = scenes.filter((s) => s.kind === 'fixed' && s.scene.type !== 'intro');
    const each = Math.min(3 * FPS, Math.ceil((MIN_TOTAL - total) / Math.max(1, stretch.length)));
    stretch.forEach((s) => (s.duration += each));
    total = scenes.reduce((a, s) => a + s.duration, 0);
  }
  if (total < MIN_TOTAL) warnings.push(`영상 길이가 ${(total / FPS).toFixed(1)}초로 권장 범위(45~55초)보다 짧습니다. 사진을 더 추가하세요.`);
  if (total > MAX_TOTAL) warnings.push(`영상 길이가 ${(total / FPS).toFixed(1)}초로 권장 범위(45~55초)보다 깁니다. 사진 수나 비교 카드를 줄이세요.`);

  let from = 0;
  const timed: TimedScene[] = scenes.map((s) => {
    const t = { ...s.scene, from, duration: s.duration, ...(s.narration ? { narration: s.narration } : {}) } as TimedScene;
    from += s.duration;
    return t;
  });
  return { scenes: timed, totalFrames: from, seconds: from / FPS, warnings };
}
