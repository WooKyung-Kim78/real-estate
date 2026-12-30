import { describe, expect, it } from 'vitest';
import { audioPlan, baseSize, BASE_HEADROOM, buildAudioFilter, cropWindow, layersAt, LAST_FADE_OUT, OVERLAP, overlayFrames, overlayIndexAt, overlayManifest, photoGeometry, sceneTotal } from './fastPlan';
import { motionAt, motionSequence } from './motion';
import { planRender } from './exportGuard';
import { sampleProject } from './samples';

const W = 1080;
const H = 1920;
const plan = () => planRender({ ...sampleProject({ approved: false }) }, 'review');

describe('빠른 렌더: 사진 움직임 계산이 CSS(Remotion 화면)와 같다', () => {
  // ListingVideo 의 PhotoFrame 과 같은 식을 독립적으로 다시 적는다 (object-fit: cover → object-position → translate/scale)
  const cssMap = (m: ReturnType<typeof motionAt>, iw: number, ih: number, x: number, y: number) => {
    const c = Math.max(W / iw, H / ih);
    const left = ((W - iw * c) * m.posX) / 100;
    const top = ((H - ih * c) * m.posY) / 100;
    const X0 = left + c * x;
    const Y0 = top + c * y;
    return [m.scale * (X0 - W / 2) + W / 2 + (m.tx * W) / 100, m.scale * (Y0 - H / 2) + H / 2 + (m.ty * H) / 100];
  };

  it('모든 모션 종류·진행도에서 작업 해상도 좌표 → 출력 좌표 변환이 CSS 계산과 일치한다', () => {
    const motions = motionSequence(Array.from({ length: 16 }, (_, i) => `p${i}`));
    for (const [iw, ih] of [[4000, 3000], [3000, 4000], [1920, 1080], [1000, 1000]]) {
      for (const mo of motions) {
        for (const p of [0, 0.3, 0.77, 1]) {
          const g = photoGeometry(mo, p, iw, ih, W, H);
          const { b } = baseSize(iw, ih, W, H);
          for (const [x, y] of [[0, 0], [iw / 2, ih / 2], [iw * 0.9, ih * 0.2]]) {
            const [ex, ey] = cssMap(motionAt(mo, p), iw, ih, x, y);
            expect(g.r * (x * b) + g.ox).toBeCloseTo(ex, 6);
            expect(g.r * (y * b) + g.oy).toBeCloseTo(ey, 6);
          }
        }
      }
    }
  });

  it('작업 해상도는 모션의 최대 확대보다 여유가 있어 항상 축소만 한다 (r < 1)', () => {
    for (const mo of motionSequence(Array.from({ length: 32 }, (_, i) => `q${i}`))) {
      for (const p of [0, 0.5, 1]) expect(photoGeometry(mo, p, 4000, 3000, W, H).r).toBeLessThan(1);
    }
    expect(BASE_HEADROOM).toBeGreaterThan(1.2);
  });

  it('잘라내는 정수 창은 출력 화면 전체를 덮고, 남는 소수 이동은 0 이하이며 한 칸(r)보다 작다', () => {
    const iw = 4000;
    const ih = 3000;
    const { width: bw, height: bh } = baseSize(iw, ih, W, H);
    for (const mo of motionSequence(Array.from({ length: 24 }, (_, i) => `w${i}`))) {
      for (const p of [0, 0.25, 0.5, 0.75, 1]) {
        const g = photoGeometry(mo, p, iw, ih, W, H);
        const win = cropWindow(g, W, H, bw, bh);
        expect(win.left).toBeGreaterThanOrEqual(0);
        expect(win.top).toBeGreaterThanOrEqual(0);
        expect(win.left + win.width).toBeLessThanOrEqual(bw);
        expect(win.top + win.height).toBeLessThanOrEqual(bh);
        expect(win.dx).toBeLessThanOrEqual(1e-9);
        expect(win.dx).toBeGreaterThan(-g.r - 1e-9);
        expect(win.dy).toBeLessThanOrEqual(1e-9);
        // 창을 r 배로 줄이고 (dx, dy) 만큼 옮긴 영역이 [0,W]×[0,H] 를 모두 덮는다
        expect(win.dx + win.width * g.r).toBeGreaterThanOrEqual(W - 1e-6);
        expect(win.dy + win.height * g.r).toBeGreaterThanOrEqual(H - 1e-6);
      }
    }
  });
});

describe('빠른 렌더: 장면 겹침·전환', () => {
  it('장면은 다음 장면과 OVERLAP 프레임 겹치고, 겹치는 구간에서 위 장면의 투명도가 0→1 로 오른다', () => {
    const sb = plan().storyboard;
    const second = sb.scenes[1];
    const before = layersAt(sb, second.from - 1);
    expect(before).toHaveLength(1);
    expect(before[0]).toMatchObject({ scene: 0, alpha: 1 });
    const start = layersAt(sb, second.from);
    expect(start.map((l) => l.scene)).toEqual([0, 1]);
    expect(start[1].alpha).toBe(0);
    const mid = layersAt(sb, second.from + OVERLAP / 2);
    expect(mid[1].alpha).toBeCloseTo(0.5, 6);
    expect(layersAt(sb, second.from + OVERLAP).map((l) => l.scene)).toEqual([1]);
  });

  it('첫 장면은 처음부터 보이고, 마지막 장면은 끝에서 페이드 아웃한다', () => {
    const sb = plan().storyboard;
    expect(layersAt(sb, 0)).toEqual([{ scene: 0, f: 0, alpha: 1 }]);
    const lastIdx = sb.scenes.length - 1;
    const total = sceneTotal(sb, lastIdx);
    expect(total).toBe(sb.scenes[lastIdx].duration);
    const near = layersAt(sb, sb.totalFrames - 1);
    expect(near).toHaveLength(1);
    expect(near[0].alpha).toBeCloseTo(1 / LAST_FADE_OUT, 6);
    expect(layersAt(sb, sb.totalFrames - LAST_FADE_OUT - 1)[0].alpha).toBe(1);
  });

  it('모든 프레임에 그릴 장면이 하나 이상 있다', () => {
    const sb = plan().storyboard;
    for (let g = 0; g < sb.totalFrames; g++) expect(layersAt(sb, g).length).toBeGreaterThan(0);
  });
});

describe('빠른 렌더: 정지 화면 목록', () => {
  it('사진·비교 카드는 정지 화면 1장, 행이 나타나는 카드는 페이드가 끝나는 프레임까지 간격을 두고 그린다', () => {
    const sb = plan().storyboard;
    for (const s of sb.scenes) {
      const frames = overlayFrames(s);
      expect(frames[0]).toBe(0);
      if (s.type === 'intro' || s.type === 'photo' || s.type === 'compare') expect(frames).toEqual([0]);
      else {
        const end = 20 + 6 * (s.rows.length - 1);
        expect(frames[frames.length - 1]).toBe(end);
        expect(end).toBeLessThan(s.duration);
      }
    }
  });

  it('프레임 f 는 f 이하에서 가장 가까운 정지 화면을 쓰고, 목록은 장면 순서대로 이어진다', () => {
    expect(overlayIndexAt([0, 2, 4, 6], 0)).toBe(0);
    expect(overlayIndexAt([0, 2, 4, 6], 3)).toBe(1);
    expect(overlayIndexAt([0, 2, 4, 6], 99)).toBe(3);
    const sb = plan().storyboard;
    const manifest = overlayManifest(sb);
    expect(manifest[0]).toEqual({ scene: 0, f: 0 });
    expect(manifest.every((m, i) => i === 0 || m.scene >= manifest[i - 1].scene)).toBe(true);
    expect(new Set(manifest.map((m) => m.scene)).size).toBe(sb.scenes.length);
  });
});

describe('빠른 렌더: 소리', () => {
  const withAudio = () => {
    const p = sampleProject({ approved: false });
    return { ...p, audio: { ...p.audio, music: { id: 'bright-morning.wav', volume: 0.2 }, narration: { enabled: false, voice: '', generatedAt: '', clips: [] } } };
  };

  it('음악만 있으면 반복·페이드 식이 들어가고 음성이 없으면 음량은 그대로다', () => {
    const p = withAudio();
    const sb = planRender(p, 'review').storyboard;
    const a = audioPlan(p, sb);
    expect(a.music).toEqual({ file: 'bright-morning.wav', volume: 0.2 });
    expect(a.clips).toEqual([]);
    const f = buildAudioFilter(a, { loudnorm: false })!;
    expect(f.graph).toContain('[1:a]atrim=duration=');
    expect(f.graph).toContain("volume='0.2*min(1,t/1)*min(1,max(0,(");
    expect(f.graph).toContain('[aout]');
    expect(f.graph).not.toContain('loudnorm');
  });

  it('음성이 있는 장면은 NARRATION_DELAY 프레임 뒤에 시작하고 음악은 0.6배로 낮아진다', () => {
    const p = withAudio();
    const sb = planRender(p, 'review').storyboard;
    const scene = { ...sb.scenes[1], narration: { textHash: 'x', src: 'user-media/aaaaaaaaaaaaaaaa.wav', seconds: 3 } } as never;
    const sb2 = { ...sb, scenes: sb.scenes.map((s, i) => (i === 1 ? scene : s)) };
    const a = audioPlan(p, sb2);
    expect(a.music!.volume).toBeCloseTo(0.12, 6);
    expect(a.clips).toEqual([{ src: 'user-media/aaaaaaaaaaaaaaaa.wav', startSec: (sb.scenes[1].from + 8) / 30 }]);
    const f = buildAudioFilter(a, { loudnorm: true })!;
    expect(f.graph).toContain('adelay=');
    expect(f.graph).toContain('amix=inputs=2:duration=longest:normalize=0');
    expect(f.graph).toContain('loudnorm=I=-16');
    expect(f.graph).toMatch(/\[2:a\].*adelay=\d+:all=1\[n0\]/);
  });

  it('소리가 전혀 없으면 필터를 만들지 않는다', () => {
    const p = sampleProject({ approved: false });
    const none = { ...p, audio: { ...p.audio, music: { id: null, volume: 0.18 } } };
    expect(buildAudioFilter(audioPlan(none, planRender(none, 'review').storyboard), { loudnorm: true })).toBeNull();
  });
});
