import React, { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Loader2Icon, Volume2Icon } from 'lucide-react';
import type { MusicTrack, VoiceInfo } from '../lib/app-types';
import type { Project } from '../lib/schema';
import { api, ApiError } from './api';
import { Alert, AlertDescription } from './components/ui/alert';
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './components/ui/alert-dialog';
import { Badge } from './components/ui/badge';
import { Button } from './components/ui/button';
import { Label } from './components/ui/label';
import { Select as SelectRoot, SelectContent, SelectItem, SelectTrigger, SelectValue } from './components/ui/select';
import { Switch } from './components/ui/switch';
import { errorMessage, formatDateTime } from './lib/messages';
import { Check, Section, Select } from './ui';

interface Props {
  project: Project;
  update: (path: string, value: unknown) => void;
  projectId: string;
  save: () => Promise<Project | null>;
}

/** 영상 소리: 배경 음악 선택과 아나운서 음성(미리 합성해 저장) */
export const AudioSection: React.FC<Props> = ({ project, update, projectId, save }) => {
  const audio = project.audio;
  const [tracks, setTracks] = useState<MusicTrack[] | null>(null);
  const [voices, setVoices] = useState<VoiceInfo[] | null>(null);
  const [openaiConsent, setOpenaiConsent] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [consentOpen, setConsentOpen] = useState(false);
  const [ack, setAck] = useState(false);
  const [consentBusy, setConsentBusy] = useState(false);
  const [needSave, setNeedSave] = useState(false);

  const saveRef = useRef(save);
  saveRef.current = save;

  useEffect(() => {
    let cancelled = false;
    api
      .listMusic()
      .then((r) => !cancelled && setTracks(r.tracks))
      .catch((e) => !cancelled && setLoadError(errorMessage(e)));
    api
      .listVoices()
      .then((r) => {
        if (cancelled) return;
        setVoices(r.voices);
        setOpenaiConsent(r.openaiConsent);
      })
      .catch((e) => !cancelled && setLoadError(errorMessage(e)));
    return () => {
      cancelled = true;
    };
  }, []);

  // 음성 결과를 화면 상태에 반영한 다음 렌더에서 저장해, 저장 상태(‘저장 안 됨’)를 맞춘다
  useEffect(() => {
    if (!needSave) return;
    setNeedSave(false);
    void saveRef.current();
  }, [needSave, project]);

  const musicId = audio.music.id;
  const musicOptions: [string, string][] = [['', '없음 (배경 음악 없이)'], ...(tracks ?? []).map((t) => [t.id, t.label] as [string, string])];
  if (musicId && tracks && !tracks.some((t) => t.id === musicId)) musicOptions.push([musicId, `${musicId} (서버 목록에 없음)`]);
  const volumePct = Math.round(audio.music.volume * 100);

  const narration = audio.narration;
  const voice = voices?.find((v) => v.id === narration.voice);
  const needsConsent = voice?.provider === 'openai' && !openaiConsent;

  const make = useCallback(async () => {
    if (!voice) return;
    setBusy(true);
    setError('');
    try {
      if (!(await saveRef.current())) return;
      const r = await api.createNarration(projectId, voice.id);
      update('audio.narration', r.narration);
      setNeedSave(true);
      toast.success(`장면 ${r.scenes}개의 아나운서 음성을 만들었습니다`);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'TEXT_CONSENT_REQUIRED') {
        setOpenaiConsent(false);
        setAck(false);
        setConsentOpen(true);
      } else {
        setError(errorMessage(e));
      }
    } finally {
      setBusy(false);
    }
  }, [voice, projectId, update]);

  const consentAndMake = async () => {
    setConsentBusy(true);
    try {
      await api.acknowledgeTtsConsent();
      setOpenaiConsent(true);
      setConsentOpen(false);
    } catch (e) {
      setError(errorMessage(e));
      setConsentOpen(false);
      return;
    } finally {
      setConsentBusy(false);
    }
    await make();
  };

  const onMake = () => {
    if (needsConsent) {
      setAck(false);
      setConsentOpen(true);
    } else void make();
  };

  return (
    <Section
      title="영상 소리 (배경 음악 · 아나운서 음성)"
      note="MP4 에는 AAC 소리가 포함됩니다. 배경 음악과 아나운서 음성은 선택 사항입니다."
    >
      <div className="flex flex-col gap-6">
        {loadError ? (
          <Alert variant="destructive">
            <AlertDescription>음악·음성 목록을 불러오지 못했습니다: {loadError}</AlertDescription>
          </Alert>
        ) : null}

        <div className="flex flex-col gap-3">
          <h4 className="!my-0">배경 음악</h4>
          <Select label="음악 선택" value={musicId ?? ''} options={musicOptions} onChange={(v) => update('audio.music.id', v ?? null)} />
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="audio-volume" className="justify-between">
              <span>음악 볼륨</span>
              <span className="tabular-nums">{volumePct}%</span>
            </Label>
            <input
              id="audio-volume"
              type="range"
              min={0}
              max={100}
              step={1}
              value={volumePct}
              disabled={!musicId}
              aria-valuetext={`${volumePct}퍼센트`}
              onChange={(e) => update('audio.music.volume', Number(e.target.value) / 100)}
              className="h-2 w-full cursor-pointer accent-[var(--primary)] disabled:cursor-not-allowed disabled:opacity-50"
            />
            <p className="text-xs text-muted-foreground">기본값은 18% 입니다. 아나운서 음성보다 작게 두는 것을 권장합니다.</p>
          </div>
          <p className="note">내장 음악은 코드로 직접 합성한 단순한 곡입니다. 더 좋은 음악을 쓰려면 사용 권한이 확인된 mp3/wav 를 서버의 public/music 폴더에 넣으세요.</p>
        </div>

        <div className="flex flex-col gap-3">
          <h4 className="!my-0">아나운서 음성</h4>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="audio-voice">목소리</Label>
            <SelectRoot value={narration.voice} onValueChange={(v) => update('audio.narration.voice', v)} disabled={!voices || busy}>
              <SelectTrigger id="audio-voice" className="w-full">
                <SelectValue placeholder={voices ? '목소리를 선택하세요' : '불러오는 중…'} />
              </SelectTrigger>
              <SelectContent>
                {(voices ?? []).map((v) => (
                  <SelectItem key={v.id} value={v.id} disabled={!v.available}>
                    {v.label}
                    {v.provider === 'openai' ? ' · OpenAI' : ' · 이 PC'}
                    {!v.available ? ' (사용 불가)' : ''}
                  </SelectItem>
                ))}
              </SelectContent>
            </SelectRoot>
            {voice?.note ? <p className={voice.available ? 'text-xs text-muted-foreground' : 'text-xs text-destructive'}>{voice.note}</p> : null}
            {narration.voice && voices && !voice ? <p className="text-xs text-destructive">저장된 목소리({narration.voice})를 지금은 쓸 수 없습니다. 다른 목소리를 고르세요.</p> : null}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={onMake} disabled={!voice || !voice.available || busy}>
              {busy ? <Loader2Icon className="animate-spin" /> : <Volume2Icon />} {busy ? '음성 만드는 중…' : '음성 만들기'}
            </Button>
            {busy ? <span className="text-xs text-muted-foreground" role="status">장면별로 합성하는 중입니다. 수십 초 걸릴 수 있습니다.</span> : null}
          </div>
          {error ? (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          ) : null}

          <div className="flex items-center gap-3">
            <Switch id="audio-narration-enabled" checked={narration.enabled} onCheckedChange={(v) => update('audio.narration.enabled', v)} />
            <Label htmlFor="audio-narration-enabled">음성 사용</Label>
            {narration.clips.length ? <Badge variant="success">음성 준비됨</Badge> : <Badge variant="muted">음성 없음</Badge>}
          </div>
          {narration.clips.length ? (
            <p className="text-sm">
              장면 {narration.clips.length}개 음성 준비됨 · {formatDateTime(narration.generatedAt)}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">아직 만든 음성이 없습니다. 목소리를 고르고 ‘음성 만들기’를 누르세요.</p>
          )}
          <p className="note">낭독문은 화면에 나오는 사실만 읽습니다. 음성은 미리 만들어 저장하며 미리보기·MP4 렌더 중에는 음성 합성을 호출하지 않습니다. 문장이나 목소리가 바뀌면 해당 장면은 소리 없이 나오니 다시 만드세요.</p>
        </div>
      </div>

      <AlertDialog open={consentOpen} onOpenChange={(o) => !consentBusy && setConsentOpen(o)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>낭독문을 OpenAI 로 전송합니다</AlertDialogTitle>
            <AlertDialogDescription>OpenAI 목소리를 쓰려면 처음 한 번 확인이 필요합니다.</AlertDialogDescription>
          </AlertDialogHeader>
          <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed">
            <li>
              전송처: <code>api.openai.com</code>
            </li>
            <li>전송 내용: 장면별 낭독문(주소·금액·중개사무소명·연락처 포함). 사진은 보내지 않습니다.</li>
            <li>음성은 만들어 저장해 두고, 미리보기·MP4 렌더 중에는 다시 전송하지 않습니다.</li>
          </ul>
          <Check label="낭독문(주소·금액·연락처 포함)을 OpenAI 에 보내는 것에 동의합니다" checked={ack} onChange={setAck} disabled={consentBusy} />
          <AlertDialogFooter>
            <AlertDialogCancel disabled={consentBusy}>취소</AlertDialogCancel>
            <Button disabled={!ack || consentBusy} onClick={() => void consentAndMake()}>
              {consentBusy ? <Loader2Icon className="animate-spin" /> : null} 동의하고 음성 만들기
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Section>
  );
};
