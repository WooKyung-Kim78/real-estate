import type { Scene } from './storyboard';
import { hashOf } from './hash';
import { propertyShortLabel } from './property';
import type { Project } from './schema';

/**
 * 아나운서 음성 낭독문. 화면에 나오는 사실(거래 조건·매물 상세·승인된 비교 카드·사진 자막·중개사무소)만 읽고,
 * 새로운 문구(우위·확정 표현 등)를 만들지 않는다. 장면마다 한 문단이며, 문장이 바뀌면 해시가 달라져 이전에 만든 음성 클립은 쓰이지 않는다.
 */

/** 음성 합성기가 읽기 좋게 기호·단위를 풀어 쓴다 */
export function speakable(s: string): string {
  return s
    .replace(/(\d{4})-(\d{2})-(\d{2})/g, (_m, y, mo, d) => `${y}년 ${Number(mo)}월 ${Number(d)}일`)
    .replace(/㎡/g, '제곱미터')
    .replace(/±/g, '플러스 마이너스 ')
    .replace(/(\d),(?=\d{3})/g, '$1')
    .replace(/\s*~\s*/g, ' 에서 ')
    .replace(/\s*[·•]\s*/g, ', ')
    .replace(/\s*\/\s*/g, ', ')
    .replace(/\n+/g, '. ')
    .replace(/[“”"’‘]/g, '')
    .replace(/\s+/g, ' ')
    .replace(/\.\s*\./g, '.')
    .trim();
}

const sentence = (s: string) => {
  const t = speakable(s).replace(/[.,\s]+$/, '');
  return t ? `${t}.` : '';
};
const firstLine = (v: string) => v.split('\n')[0];
/** 낭독에서는 괄호 보충 설명을 뺀다 (화면에는 그대로 나온다). 예: ‘월 150000원 (정액)’ → ‘월 150000원’ */
const noParen = (s: string) => s.replace(/\s*\([^)]*\)/g, '');
/** 화면 카드에 이미 크게 보이는 긴 항목은 읽지 않는다 (소재지는 인트로에서 읽고, 사용승인일 등은 화면으로 확인) */
const SKIP_LABELS = new Set(['소재지', '사용승인일', '거래 형태']);

/**
 * 장면 하나의 낭독문. 읽을 내용이 없으면 빈 문자열.
 * 합성음은 문장 사이 쉼이 길어 영상이 늘어지므로, 장면마다 한두 문장으로 짧게 잇는다.
 */
export function sceneNarrationText(scene: Scene, project: Project): string {
  switch (scene.type) {
    case 'intro':
      return sentence(`${propertyShortLabel(project.listing.propertyType)} ${scene.headline} ${scene.subline}`);
    case 'photo': {
      const label = scene.photo.spaceLabel === '기타 실내' ? '' : scene.photo.spaceLabel;
      return sentence([label, scene.photo.caption].filter(Boolean).join(' ')) || sentence('실내');
    }
    case 'conditions':
    case 'details': {
      const rows = scene.rows.filter(([k]) => !SKIP_LABELS.has(k)).map(([k, v]) => (k === '방 / 욕실' ? v.replace(/^\s*(\S+)\s*\/\s*(\S+)\s*$/, '방 $1, 욕실 $2') : `${k} ${noParen(firstLine(v))}`));
      return sentence(rows.join(', '));
    }
    case 'compare': {
      const c = scene.card;
      const groups = c.groups.map((g) => `${g.label} ${g.lead ? `${g.lead} ` : ''}${g.rangeText}, ${g.countText}`);
      return [sentence(c.title), sentence(`${c.subjectLabel} ${c.subjectValue}`), ...groups.map(sentence), sentence(c.disclaimer)].join(' ').trim();
    }
    case 'office': {
      const o = project.office;
      const phone = speakable(o.phone).replace(/-/g, ', ');
      return sentence(`문의는 ${o.name}${phone ? `, 전화 ${phone}` : ''}, 개업공인중개사 ${o.brokerName}`);
    }
  }
}

/** 낭독문 + 목소리로 만든 클립 식별자 */
export const narrationHash = (text: string, voice: string): string => hashOf({ text, voice });

export interface SceneClip {
  src: string;
  seconds: number;
}

/** 현재 목소리·낭독문과 일치하는 저장된 클립 (문장이나 목소리가 바뀌었으면 null) */
export function findClip(project: Project, text: string): SceneClip | null {
  const n = project.audio.narration;
  if (!n.enabled || !n.voice || !text) return null;
  const h = narrationHash(text, n.voice);
  const c = n.clips.find((x) => x.textHash === h);
  return c ? { src: c.src, seconds: c.seconds } : null;
}
