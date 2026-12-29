import React, { useMemo, useState } from 'react';
import { Player } from '@remotion/player';
import { buildComparisonCards } from '../lib/compare/cards';
import { planRender, type ExportMode } from '../lib/exportGuard';
import { FPS, HEIGHT, WIDTH } from '../lib/storyboard';
import { generateYoutubeCopy } from '../lib/youtube';
import { ListingVideo } from '../remotion/ListingVideo';
import { Section } from './ui';
import type { TabProps } from './ListingTab';

export const PreviewTab: React.FC<TabProps> = ({ project }) => {
  const [mode, setMode] = useState<ExportMode>('review');
  const plan = useMemo(() => planRender(project, mode, { now: new Date() }), [project, mode]);
  const copy = useMemo(() => generateYoutubeCopy(project), [project]);
  const { omitted } = useMemo(() => buildComparisonCards(project), [project]);
  const publishable = planRender(project, 'publish').allowed;
  const frames = Math.max(FPS, plan.storyboard.totalFrames);
  return (
    <div className="preview">
      <div>
        <div className="row">
          <button className={mode === 'review' ? 'active' : ''} onClick={() => setMode('review')}>검토용 미리보기</button>
          <button className={mode === 'publish' ? 'active' : ''} onClick={() => setMode('publish')}>게시용 미리보기</button>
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
          style={{ width: 360, height: 640, borderRadius: 12, overflow: 'hidden' }}
          acknowledgeRemotionLicense
        />
        <p className="note">{(frames / FPS).toFixed(1)}초 · {plan.storyboard.scenes.length}개 장면</p>
        {plan.storyboard.warnings.map((w) => <p key={w} className="warn-text">{w}</p>)}
        {omitted.filter((o) => o.reason !== 'NOT_SELECTED').map((o) => <p key={o.id} className="warn-text">{o.id === 'REPORTED' ? '실거래' : '호가'} 카드 생략: {o.message}</p>)}
      </div>
      <div className="yt">
        <Section title="YouTube 제목·설명란 초안" note={publishable ? '승인된 같은 데이터로 생성되었습니다.' : '승인·검증 전 초안입니다. 게시용으로 사용하지 마세요.'}>
          <label className="field wide"><span className="lbl">제목 ({copy.title.length}/100)</span><input readOnly value={copy.title} /></label>
          <label className="field wide"><span className="lbl">설명란</span><textarea readOnly rows={22} value={copy.description} /></label>
          {copy.warnings.map((w) => <p key={w} className="warn-text">{w}</p>)}
          <button disabled={!publishable} onClick={() => navigator.clipboard.writeText(`${copy.title}\n\n${copy.description}`)}>복사 (승인된 경우만)</button>
        </Section>
      </div>
    </div>
  );
};
