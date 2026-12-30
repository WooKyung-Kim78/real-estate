import { execFile } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { CaptionError } from '../src/lib/ai/types';
import { classifyOpenAiFailure } from './ai/openai';
import { toNetworkError, type FetchLike } from './ai/network';

/**
 * 아나운서 음성(TTS). 장면별 낭독문을 WAV 로 합성해 둔다 (렌더·미리보기 중에는 합성하지 않는다).
 *  - sapi: Windows 에 설치된 한국어 음성(예: Microsoft Heami). 로컬에서만 합성하며 어떤 데이터도 밖으로 나가지 않는다.
 *  - openai: 사용자 본인의 OpenAI 키로 낭독문(주소·금액 포함)을 OpenAI 에 보낸다. 사용자의 명시적 확인이 필요하다.
 */

export const OPENAI_SPEECH_URL = 'https://api.openai.com/v1/audio/speech';
export const OPENAI_TTS_MODEL = 'gpt-4o-mini-tts';
export const OPENAI_VOICES = ['alloy', 'ash', 'coral', 'echo', 'fable', 'nova', 'onyx', 'sage', 'shimmer'] as const;
const OPENAI_INSTRUCTIONS = '한국어 부동산 안내 방송의 아나운서처럼 차분하고 또렷하게, 약간 밝은 톤으로 읽어 주세요. 숫자와 단위는 정확하게 읽고 문장 사이에 짧게 쉬어 주세요.';

export interface Voice {
  id: string;
  label: string;
  provider: 'sapi' | 'openai';
  available: boolean;
  /** 쓸 수 없을 때의 이유 / 외부 전송 여부 안내 */
  note: string;
}

export type PowerShellRunner = (script: string, env: Record<string, string>) => Promise<string>;

const defaultRunner: PowerShellRunner = (script, env) =>
  new Promise((resolve, reject) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script], { env: { ...process.env, ...env }, timeout: 90_000, windowsHide: true, maxBuffer: 4 * 1024 * 1024 }, (err, stdout) => (err ? reject(err) : resolve(stdout)));
  });

/** WAV 헤더에서 재생 시간(초)을 구한다. data 크기 필드가 비정상(스트리밍)이어도 실제 바이트 수로 계산한다. */
export function wavSeconds(buf: Buffer): number | null {
  if (buf.length < 44 || buf.toString('ascii', 0, 4) !== 'RIFF' || buf.toString('ascii', 8, 12) !== 'WAVE') return null;
  let pos = 12;
  let byteRate = 0;
  while (pos + 8 <= buf.length) {
    const id = buf.toString('ascii', pos, pos + 4);
    const size = buf.readUInt32LE(pos + 4);
    if (id === 'fmt ') byteRate = buf.readUInt32LE(pos + 16);
    if (id === 'data') {
      const bytes = Math.min(buf.length - (pos + 8), size === 0 || size === 0xffffffff ? Number.MAX_SAFE_INTEGER : size);
      return byteRate > 0 ? bytes / byteRate : null;
    }
    pos += 8 + size + (size % 2);
  }
  return null;
}

export class NarrationService {
  private sapiVoices: Promise<string[]> | undefined;
  constructor(
    private readonly o: { fetch: FetchLike; run?: PowerShellRunner; platform?: NodeJS.Platform; speechUrl?: string },
  ) {}

  private get platform() {
    return this.o.platform ?? process.platform;
  }

  /** 설치된 한국어 SAPI 음성 이름 목록 (Windows 에서만) */
  private installedKorean(): Promise<string[]> {
    if (this.platform !== 'win32') return Promise.resolve([]);
    this.sapiVoices ??= (this.o.run ?? defaultRunner)(
      "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name }",
      {},
    )
      .then((out) =>
        out
          .split(/\r?\n/)
          .map((l) => l.trim().split('|'))
          .filter(([name, culture]) => name && /^ko/i.test(culture ?? ''))
          .map(([name]) => name),
      )
      .catch(() => []);
    return this.sapiVoices;
  }

  async voices(opts: { openaiKey: boolean }): Promise<Voice[]> {
    const out: Voice[] = [];
    const ko = await this.installedKorean();
    for (const n of ko) out.push({ id: `sapi:${n}`, label: `${n} (내 PC 한국어 음성)`, provider: 'sapi', available: true, note: '내 PC 에서만 합성합니다. 데이터가 밖으로 나가지 않습니다' });
    if (!ko.length) out.push({ id: 'sapi:none', label: 'Windows 한국어 음성', provider: 'sapi', available: false, note: this.platform === 'win32' ? '설치된 한국어 음성이 없습니다 (Windows 설정 > 시간 및 언어 > 음성에서 한국어 음성 설치)' : 'Windows 에서만 쓸 수 있습니다' });
    for (const v of OPENAI_VOICES)
      out.push({ id: `openai:${v}`, label: `OpenAI ${v}`, provider: 'openai', available: opts.openaiKey, note: opts.openaiKey ? '낭독문(주소·금액 포함)을 OpenAI 로 전송합니다' : '설정에서 OpenAI API 키를 저장해야 합니다' });
    return out;
  }

  /** 낭독문 하나를 WAV 로 합성한다. 목소리는 voices() 에 있는 것만 허용한다. */
  async synthesize(voiceId: string, text: string, opts: { apiKey?: string; timeoutMs?: number } = {}): Promise<Buffer> {
    const [provider, name] = voiceId.split(':', 2);
    if (!text.trim() || text.length > 900) throw new CaptionError('INVALID_RESPONSE', 'tts-text', '낭독문이 비어 있거나 너무 깁니다');
    if (provider === 'sapi') return this.sapi(name, text);
    if (provider === 'openai') return this.openai(name, text, opts.apiKey, opts.timeoutMs ?? 60_000);
    throw new CaptionError('PROVIDER_UNAVAILABLE', 'tts-voice', '선택할 수 없는 목소리입니다');
  }

  private async sapi(name: string, text: string): Promise<Buffer> {
    if (!(await this.installedKorean()).includes(name)) throw new CaptionError('PROVIDER_UNAVAILABLE', 'tts-sapi', '설치되지 않은 음성입니다');
    const id = crypto.randomBytes(8).toString('hex');
    const inFile = path.join(os.tmpdir(), `narr-${id}.txt`);
    const outFile = path.join(os.tmpdir(), `narr-${id}.wav`);
    fs.writeFileSync(inFile, text, 'utf8');
    try {
      await (this.o.run ?? defaultRunner)(
        "Add-Type -AssemblyName System.Speech; $t = [System.IO.File]::ReadAllText($env:NARR_IN, [System.Text.Encoding]::UTF8); $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoice($env:NARR_VOICE); $s.Rate = 3; $s.SetOutputToWaveFile($env:NARR_OUT); $s.Speak($t); $s.Dispose()",
        { NARR_IN: inFile, NARR_OUT: outFile, NARR_VOICE: name },
      );
      if (!fs.existsSync(outFile)) throw new CaptionError('PROVIDER_ERROR', 'tts-sapi-nofile', '음성 파일을 만들지 못했습니다');
      return fs.readFileSync(outFile);
    } catch (e) {
      if (e instanceof CaptionError) throw e;
      throw new CaptionError('PROVIDER_ERROR', 'tts-sapi', '내 PC 의 음성 합성에 실패했습니다');
    } finally {
      fs.rmSync(inFile, { force: true });
      fs.rmSync(outFile, { force: true });
    }
  }

  private async openai(voice: string, text: string, apiKey: string | undefined, timeoutMs: number): Promise<Buffer> {
    if (!(OPENAI_VOICES as readonly string[]).includes(voice)) throw new CaptionError('PROVIDER_UNAVAILABLE', 'tts-voice', '선택할 수 없는 목소리입니다');
    if (!apiKey) throw new CaptionError('NO_KEY');
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      let res: Response;
      try {
        res = await this.o.fetch(this.o.speechUrl ?? OPENAI_SPEECH_URL, {
          method: 'POST',
          headers: { 'content-type': 'application/json', authorization: `Bearer ${apiKey}` },
          body: JSON.stringify({ model: OPENAI_TTS_MODEL, voice, input: text, response_format: 'wav', instructions: OPENAI_INSTRUCTIONS }),
          signal: ctrl.signal,
        });
      } catch (e) {
        if (ctrl.signal.aborted || (e as Error)?.name === 'AbortError') throw new CaptionError('TIMEOUT');
        throw toNetworkError(e);
      }
      if (!res.ok) throw classifyOpenAiFailure(res.status, await res.json().catch(() => null));
      const buf = Buffer.from(await res.arrayBuffer());
      if (wavSeconds(buf) === null) throw new CaptionError('INVALID_RESPONSE', 'tts-not-wav', '음성 응답을 해석하지 못했습니다');
      return buf;
    } finally {
      clearTimeout(timer);
    }
  }
}


