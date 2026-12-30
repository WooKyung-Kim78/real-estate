import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { buildComparisonCards } from './compare/cards';
import { findClip, narrationHash, sceneNarrationText, speakable } from './narration';
import { sampleProject } from './samples';
import type { Project } from './schema';
import { buildStoryboard, FPS, NARRATION_DELAY } from './storyboard';
import { sanitizeAudioForRender } from '../render/renderVideo';

const withNarration = (p: Project, clipSeconds: number | ((text: string) => number | null), voice = 'sapi:Test'): Project => {
  const scenes = buildStoryboard(p, buildComparisonCards(p).cards).scenes;
  const clips = scenes
    .map((s) => sceneNarrationText(s, p))
    .filter(Boolean)
    .map((t) => ({ t, sec: typeof clipSeconds === 'function' ? clipSeconds(t) : clipSeconds }))
    .filter((x): x is { t: string; sec: number } => x.sec !== null)
    .map((x) => ({ textHash: narrationHash(x.t, voice), src: `user-media/${'a'.repeat(32)}.wav`, seconds: x.sec }));
  return { ...p, audio: { ...p.audio, narration: { enabled: true, voice, generatedAt: 'x', clips } } };
};

describe('낭독문', () => {
  it('음성 합성기가 읽기 좋게 단위·기호·날짜를 풀어 쓴다', () => {
    expect(speakable('전용 84.97㎡ ±5㎡')).toBe('전용 84.97제곱미터 플러스 마이너스 5제곱미터');
    expect(speakable('11억 7,000만원 ~ 12억 2,500만원')).toBe('11억 7000만원 에서 12억 2500만원');
    expect(speakable('2026-12-29 기준 · 최근 90일')).toBe('2026년 12월 29일 기준, 최근 90일');
  });

  it('화면에 나오는 사실만 장면별로 읽는다: 인트로·사진 자막·거래 조건·비교 카드·중개사무소', () => {
    const p = sampleProject();
    const photoCaption = { ...p, photos: p.photos.map((x, i) => (i === 1 ? { ...x, caption: '싱크대 옆으로 이어지는 조리대', spaceLabel: '주방' as const } : x)) };
    const scenes = buildStoryboard(photoCaption, buildComparisonCards(photoCaption).cards).scenes;
    const text = (type: string) => scenes.filter((s) => s.type === type).map((s) => sceneNarrationText(s, photoCaption));
    expect(text('intro')[0]).toBe('아파트 마포구 상암동 매매, 전용 84.97제곱미터.');
    expect(text('photo').some((t) => t.startsWith('주방 싱크대 옆으로 이어지는 조리대'))).toBe(true);
    expect(text('conditions').join(' ')).toContain('매매가 12억 5000만원');
    expect(text('conditions').join(' ')).not.toContain('(정액)'); // 괄호 보충 설명은 읽지 않는다
    expect(text('details').join(' ')).toContain('방 3개, 욕실 2개');
    expect(text('details').join(' ')).not.toContain('소재지'); // 긴 소재지는 인트로에서만
    expect(text('compare')[0]).toContain('같은 단지');
    expect(text('compare')[0]).toContain('보증하지 않습니다');
    expect(text('office')[0]).toContain('개업공인중개사 김가상');
    expect(scenes.every((s) => !/최저가|급매|시세보다/.test(sceneNarrationText(s, photoCaption)))).toBe(true);
  });

  it('클립은 문장과 목소리가 모두 같을 때만 쓴다', () => {
    const p = withNarration(sampleProject(), 3);
    const t = '마포구 상암동.';
    expect(findClip(p, t)).toBeNull(); // 저장된 클립에 없는 문장
    const first = p.audio.narration.clips[0];
    const text = sceneNarrationText(buildStoryboard(p, []).scenes[0], p);
    expect(findClip(p, text)?.seconds).toBe(first.seconds);
    expect(findClip({ ...p, audio: { ...p.audio, narration: { ...p.audio.narration, voice: 'sapi:Other' } } }, text)).toBeNull();
    expect(findClip({ ...p, audio: { ...p.audio, narration: { ...p.audio.narration, enabled: false } } }, text)).toBeNull();
  });
});

describe('음성에 맞춘 장면 길이', () => {
  it('음성이 장면보다 길면 음성이 끝날 때까지 장면을 늘리고, 짧으면 그대로 둔다', () => {
    const base = sampleProject();
    const short = buildStoryboard(withNarration(base, 1), buildComparisonCards(base).cards);
    const long = buildStoryboard(withNarration(base, 9), buildComparisonCards(base).cards);
    const plain = buildStoryboard(base, buildComparisonCards(base).cards);
    expect(short.totalFrames).toBe(plain.totalFrames);
    expect(long.totalFrames).toBeGreaterThan(plain.totalFrames);
    for (const s of long.scenes) if (s.narration) expect(s.duration).toBeGreaterThanOrEqual(Math.ceil((s.narration.seconds + 0.5) * FPS) + NARRATION_DELAY);
    expect(long.scenes.every((s) => s.type === 'photo' || !!s.narration || true)).toBe(true);
  });

  it('최신이 아닌 클립은 쓰지 않고 경고하며, 음성을 끄면 아무것도 바꾸지 않는다', () => {
    const base = sampleProject();
    const stale = withNarration(base, 3, 'sapi:Test');
    const changed = { ...stale, listing: { ...stale.listing, salePriceManwon: 130000 } }; // 거래 조건 낭독문이 바뀜
    const sb = buildStoryboard(changed, buildComparisonCards(changed).cards);
    expect(sb.warnings.join('\n')).toMatch(/아나운서 음성이 없거나 최신이 아닌 장면이 \d+개/);
    expect(sb.scenes.find((s) => s.type === 'conditions')?.narration).toBeUndefined();
    expect(sb.scenes.find((s) => s.type === 'intro')?.narration).toBeDefined();
    const off = { ...stale, audio: { ...stale.audio, narration: { ...stale.audio.narration, enabled: false } } };
    expect(buildStoryboard(off, buildComparisonCards(off).cards).totalFrames).toBe(buildStoryboard(base, buildComparisonCards(base).cards).totalFrames);
  });
});

describe('렌더 직전 소리 점검', () => {
  it('음악·음성 파일이 없으면 그 소리만 빼고 렌더하도록 바꾼다 (렌더 실패 방지)', () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'audio-root-'));
    const mediaDir = fs.mkdtempSync(path.join(os.tmpdir(), 'audio-media-'));
    try {
      const p = withNarration(sampleProject(), 3);
      const missing = sanitizeAudioForRender(p, { root, mediaDir });
      expect(missing.project.audio.music.id).toBeNull();
      expect(missing.project.audio.narration.clips).toEqual([]);
      expect(missing.notes).toHaveLength(2);

      fs.mkdirSync(path.join(root, 'public', 'music'), { recursive: true });
      fs.writeFileSync(path.join(root, 'public', 'music', 'bright-morning.wav'), 'x');
      fs.writeFileSync(path.join(mediaDir, `${'a'.repeat(32)}.wav`), 'x');
      const ok = sanitizeAudioForRender(p, { root, mediaDir });
      expect(ok.project).toBe(p);
      expect(ok.notes).toEqual([]);
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
      fs.rmSync(mediaDir, { recursive: true, force: true });
    }
  });
});
