import React, { useMemo, useState } from 'react';
import { Player } from '@remotion/player';
import { buildComparisonCards } from '../lib/compare/cards';
import { planRender, type ExportMode } from '../lib/exportGuard';
import { FONT_OPTIONS, type FontId } from '../lib/fonts';
import { FPS, HEIGHT, WIDTH } from '../lib/storyboard';
import { generateYoutubeCopy } from '../lib/youtube';
import { ListingVideo } from '../remotion/ListingVideo';
import type { Project } from '../lib/schema';
import { AudioSection } from './AudioSection';
import { Button } from './components/ui/button';
import { Input } from './components/ui/input';
import { Textarea } from './components/ui/textarea';
import { Field, Section, Select } from './ui';
import type { TabProps } from './ListingTab';

export const PreviewTab: React.FC<TabProps & { projectId: string; save: () => Promise<Project | null> }> = ({ project, update, projectId, save }) => {
  const [mode, setMode] = useState<ExportMode>('review');
  const plan = useMemo(() => planRender(project, mode, { now: new Date() }), [project, mode]);
  const copy = useMemo(() => generateYoutubeCopy(project), [project]);
  const { omitted } = useMemo(() => buildComparisonCards(project), [project]);
  const publishable = planRender(project, 'publish').allowed;
  const frames = Math.max(FPS, plan.storyboard.totalFrames);
  return (
    <div className="my-4 flex flex-col gap-6 lg:flex-row lg:items-start">
      <div className="w-full max-w-[360px] shrink-0">
        <Select label="영상 글씨체" value={project.videoFont} onChange={(v) => update('videoFont', v)} options={FONT_OPTIONS.map((o) => [o.id, o.label] as [FontId, string])} />
        <p className="note">글씨체는 영상(미리보기·MP4)에 적용됩니다. 글꼴 파일이 없으면 시스템 고딕으로 대체됩니다.</p>
        <div className="row">
          <Button variant={mode === 'review' ? 'default' : 'outline'} aria-pressed={mode === 'review'} onClick={() => setMode('review')}>검토용 미리보기</Button>
          <Button variant={mode === 'publish' ? 'default' : 'outline'} aria-pressed={mode === 'publish'} onClick={() => setMode('publish')}>게시용 미리보기</Button>
        </div>
        {mode === 'publish' && !plan.allowed ? <p className="warn-text">게시용 조건을 충족하지 못해 워터마크(‘{plan.watermark}’)가 표시됩니다.</p> : null}
        <Player
          component={ListingVideo}
          inputProps={{ project, requestedMode: mode }}
          durationInFrames={frames}
          compositionWidth={WIDTH}
          compositionHeight={HEIGHT}
          fps={FPS}
          controls
          style={{ width: '100%', borderRadius: 12, overflow: 'hidden' }}
          acknowledgeRemotionLicense
        />
        <p className="note">{(frames / FPS).toFixed(1)}초 · {plan.storyboard.scenes.length}개 장면</p>
        {plan.storyboard.warnings.map((w) => <p key={w} className="warn-text">{w}</p>)}
        {omitted.filter((o) => o.reason !== 'NOT_SELECTED').map((o) => <p key={o.id} className="warn-text">{o.id === 'REPORTED' ? '실거래' : '호가'} 카드 생략: {o.message}</p>)}
      </div>
      <div className="min-w-0 flex-1">
        <AudioSection project={project} update={update} projectId={projectId} save={save} />
        <Section title="YouTube 제목·설명란 초안" note={publishable ? '승인된 같은 데이터로 생성되었습니다.' : '승인·검증 전 초안입니다. 게시용으로 사용하지 마세요.'}>
          <div className="flex flex-col gap-4">
            <Field label={`제목 (${copy.title.length}/100)`}><Input readOnly value={copy.title} /></Field>
            <Field label="설명란"><Textarea readOnly rows={22} className="max-h-[60dvh] overflow-auto" value={copy.description} /></Field>
            {copy.warnings.map((w) => <p key={w} className="warn-text">{w}</p>)}
            <div><Button disabled={!publishable} onClick={() => navigator.clipboard.writeText(`${copy.title}\n\n${copy.description}`)}>복사 (승인된 경우만)</Button></div>
          </div>
        </Section>
      </div>
    </div>
  );
};
