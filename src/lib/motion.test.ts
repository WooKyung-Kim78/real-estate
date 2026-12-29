import { describe, expect, it } from 'vitest';
import { MOTION_KINDS, hashString, motionAt, motionFor, motionSequence, mulberry32 } from './motion';
import { planRender } from './exportGuard';
import { sampleProject } from './samples';

const ids = (n: number, prefix = 'p') => Array.from({ length: n }, (_, i) => `${prefix}${i + 1}`);

describe('사진 모션 (랜덤이지만 고정 시드)', () => {
  it('같은 사진 구성이면 항상 같은 모션이다 (미리보기와 렌더가 일치)', () => {
    expect(motionSequence(ids(10))).toEqual(motionSequence(ids(10)));
    expect(motionSequence(['a', 'b', 'c'])).not.toEqual(motionSequence(['x', 'y', 'z']));
    expect(hashString('p1')).toBe(hashString('p1'));
    const r = mulberry32(42);
    const a = [r(), r(), r()];
    const r2 = mulberry32(42);
    expect([r2(), r2(), r2()]).toEqual(a);
  });

  it('인접한 사진은 같은 모션을 반복하지 않고, 여러 종류가 쓰인다', () => {
    for (const prefix of ['p', 'ph-', 'room']) {
      const seq = motionSequence(ids(10, prefix));
      for (let i = 1; i < seq.length; i++) expect(seq[i].kind, `${prefix}${i}`).not.toBe(seq[i - 1].kind);
      expect(new Set(seq.map((m) => m.kind)).size).toBeGreaterThanOrEqual(4);
    }
    expect(motionSequence([])).toEqual([]);
  });

  it('모든 모션에서 화면 가장자리가 드러나지 않는다 (배율 ≥ 1 + 2·이동량/100)', () => {
    for (const kind of MOTION_KINDS)
      for (let seed = 0; seed < 40; seed++) {
        const m = motionFor(kind, mulberry32(seed));
        for (let p = 0; p <= 1.0001; p += 0.05) {
          const v = motionAt(m, p);
          expect(v.scale, `${kind}@${p}`).toBeGreaterThanOrEqual(1 + (2 * Math.max(Math.abs(v.tx), Math.abs(v.ty))) / 100 - 1e-9);
          expect(v.scale).toBeLessThanOrEqual(1.21);
          for (const pos of [v.posX, v.posY]) expect(pos).toBeGreaterThanOrEqual(0), expect(pos).toBeLessThanOrEqual(100);
        }
      }
  });

  it('모든 모션은 실제로 움직이며(시작≠끝) 진행도 범위를 벗어나도 안전하다', () => {
    for (const kind of MOTION_KINDS) {
      const m = motionFor(kind, mulberry32(7));
      const a = motionAt(m, 0);
      const b = motionAt(m, 1);
      expect(JSON.stringify(a)).not.toBe(JSON.stringify(b));
      expect(motionAt(m, -1)).toEqual(a);
      expect(motionAt(m, 5)).toEqual(b);
    }
  });
});

describe('스토리보드에 모션이 연결된다', () => {
  it('인트로와 사진 장면마다 모션이 있고 길이 규칙(45~55초, 인트로 3초)은 그대로다', () => {
    for (const photos of [5, 8, 10]) {
      const sb = planRender(sampleProject({ photos }), 'review').storyboard;
      const withMotion = sb.scenes.filter((s) => s.type === 'intro' || s.type === 'photo');
      expect(withMotion).toHaveLength(photos);
      expect(withMotion.every((s) => 'motion' in s && !!s.motion)).toBe(true);
      expect(sb.seconds).toBeGreaterThanOrEqual(45);
      expect(sb.seconds).toBeLessThanOrEqual(55);
      expect(sb.scenes[0]).toMatchObject({ type: 'intro', from: 0, duration: 90 });
    }
  });
});
