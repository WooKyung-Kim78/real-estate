import fs from 'node:fs';
import path from 'node:path';

/**
 * 영상 배경 음악 생성기. 저작권 문제가 없도록 코드로 직접 합성한 짧은 반복(루프) 곡을 public/music 에 만든다.
 * 사용: npm run music
 * 전문 작곡 음원이 아니라 단순한 코드 진행의 합성음이다. 더 좋은 음악을 쓰려면 사용 권한이 확인된 mp3/wav 를 public/music 에 넣으면 목록에 나타난다.
 */
const SR = 32000;
const midi = (n: number) => 440 * 2 ** ((n - 69) / 12);

interface Spec {
  file: string;
  bpm: number;
  /** 2마디마다 한 코드. root 는 MIDI 번호 */
  chords: { root: number; minor: boolean }[];
  pattern: number[];
  padGain: number;
  decay: number;
}

function synth(spec: Spec): Float32Array {
  const beat = 60 / spec.bpm;
  const bar = beat * 4;
  const loopSec = spec.chords.length * 2 * bar;
  const N = Math.round(loopSec * SR);
  const dry = new Float32Array(N + SR * 4);
  const add = (start: number, f: number, dur: number, gain: number, decay: number, harmonics = [1, 0.45, 0.2, 0.1]) => {
    const s0 = Math.round(start * SR);
    const len = Math.round((dur + 1.5) * SR);
    for (let i = 0; i < len && s0 + i < dry.length; i++) {
      const t = i / SR;
      const att = Math.min(1, t / 0.006);
      let v = 0;
      harmonics.forEach((a, h) => (v += a * Math.sin(2 * Math.PI * f * (h + 1) * t) * Math.exp(-t * decay * (1 + h * 0.5))));
      dry[s0 + i] += v * att * gain;
    }
  };
  const pad = (start: number, freqs: number[], dur: number, gain: number) => {
    const s0 = Math.round(start * SR);
    const len = Math.round((dur + 1.2) * SR);
    for (let i = 0; i < len && s0 + i < dry.length; i++) {
      const t = i / SR;
      const env = Math.min(1, t / 0.9) * Math.min(1, Math.max(0, (dur + 1.2 - t) / 1.2));
      let v = 0;
      for (const f of freqs) v += Math.sin(2 * Math.PI * f * t) + 0.3 * Math.sin(2 * Math.PI * f * 2 * t);
      dry[s0 + i] += (v / freqs.length) * env * gain;
    }
  };

  spec.chords.forEach((c, ci) => {
    const t0 = ci * 2 * bar;
    const tones = [0, c.minor ? 3 : 4, 7, 12];
    for (let b = 0; b < 2; b++) {
      const tb = t0 + b * bar;
      add(tb, midi(c.root - 12), beat * 3.5, 0.24, 1.1, [1, 0.3]); // 베이스
      spec.pattern.forEach((idx, k) => add(tb + k * (bar / spec.pattern.length), midi(c.root + tones[idx]), beat, 0.16, spec.decay));
    }
    pad(t0, [midi(c.root), midi(c.root + tones[1]), midi(c.root + 7)], 2 * bar, spec.padGain);
  });

  // 끝의 여운을 처음에 이어 붙여 끊김 없는 반복으로 만든다
  const loop = new Float32Array(N);
  for (let i = 0; i < dry.length; i++) loop[i % N] += dry[i];

  // 순환 지연으로 가벼운 울림(리버브)
  const out = new Float32Array(N);
  const taps: [number, number][] = [[0.047, 0.24], [0.073, 0.18], [0.113, 0.13], [0.167, 0.09]];
  for (let i = 0; i < N; i++) {
    let w = 0;
    for (const [d, g] of taps) w += g * loop[(i - Math.round(d * SR) + N) % N];
    out[i] = loop[i] + w;
  }
  let peak = 0;
  for (const v of out) peak = Math.max(peak, Math.abs(v));
  const k = 0.8 / (peak || 1);
  for (let i = 0; i < N; i++) out[i] *= k;
  return out;
}

function wav(samples: Float32Array): Buffer {
  const data = Buffer.alloc(samples.length * 2);
  samples.forEach((v, i) => data.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(v * 32767))), i * 2));
  const h = Buffer.alloc(44);
  h.write('RIFF', 0);
  h.writeUInt32LE(36 + data.length, 4);
  h.write('WAVEfmt ', 8);
  h.writeUInt32LE(16, 16);
  h.writeUInt16LE(1, 20);
  h.writeUInt16LE(1, 22);
  h.writeUInt32LE(SR, 24);
  h.writeUInt32LE(SR * 2, 28);
  h.writeUInt16LE(2, 32);
  h.writeUInt16LE(16, 34);
  h.write('data', 36);
  h.writeUInt32LE(data.length, 40);
  return Buffer.concat([h, data]);
}

const C4 = 60;
const specs: Spec[] = [
  // 밝은 장조, 빠른 아르페지오 (C - G - Am - F)
  { file: 'bright-morning.wav', bpm: 104, chords: [{ root: C4, minor: false }, { root: C4 + 7, minor: false }, { root: C4 + 9, minor: true }, { root: C4 + 5, minor: false }], pattern: [0, 1, 2, 3, 2, 1, 2, 3], padGain: 0.06, decay: 3.2 },
  // 차분한 느린 곡 (Am - F - C - G)
  { file: 'calm-evening.wav', bpm: 72, chords: [{ root: C4 + 9, minor: true }, { root: C4 + 5, minor: false }, { root: C4, minor: false }, { root: C4 + 7, minor: false }], pattern: [0, 2, 1, 3], padGain: 0.1, decay: 2.0 },
];

const dir = path.join(process.cwd(), 'public', 'music');
fs.mkdirSync(dir, { recursive: true });
for (const s of specs) {
  const buf = wav(synth(s));
  fs.writeFileSync(path.join(dir, s.file), buf);
  console.log(`${s.file}: ${(buf.length / 1024 / 1024).toFixed(2)}MB, ${((buf.length - 44) / (SR * 2)).toFixed(1)}초`);
}
