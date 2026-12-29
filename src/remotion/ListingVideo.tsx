import React, { useMemo } from 'react';
import { AbsoluteFill, Img, Sequence, interpolate, staticFile, useCurrentFrame } from 'remotion';
import type { ComparisonCard } from '../lib/compare/cards';
import type { FactRow } from '../lib/facts';
import { planRender, type ExportMode, type RenderPlan } from '../lib/exportGuard';
import type { Photo, Project } from '../lib/schema';
import type { TimedScene } from '../lib/storyboard';

/** 한글 로컬(시스템) 폰트만 사용한다. 외부 웹폰트를 내려받지 않는다. */
export const FONT = '"Malgun Gothic", "맑은 고딕", "Noto Sans KR", "Apple SD Gothic Neo", sans-serif';

export type ListingVideoProps = {
  project: Project;
  requestedMode: ExportMode;
};

const C = { bg: '#0b1220', panel: '#16213a', text: '#ffffff', muted: '#a9b6d0', accent: '#ffd166', warn: '#ff8a8a' };
// 쇼츠 하단·우측 UI 와 겹치지 않도록 내용은 이 안전 영역 안에 둔다
const SAFE = { left: 64, right: 130, top: 150 };

export const ListingVideo: React.FC<ListingVideoProps> = ({ project, requestedMode }) => {
  const plan = useMemo(() => planRender(project, requestedMode), [project, requestedMode]);
  return <VideoFromPlan project={project} plan={plan} />;
};

const VideoFromPlan: React.FC<{ project: Project; plan: RenderPlan }> = ({ project, plan }) => (
  <AbsoluteFill style={{ background: C.bg, fontFamily: FONT, color: C.text }}>
    {plan.storyboard.scenes.map((s, i) => (
      <Sequence key={i} from={s.from} durationInFrames={s.duration} layout="none">
        <SceneView scene={s} project={project} />
      </Sequence>
    ))}
    {plan.watermark ? <Watermark text={plan.watermark} /> : null}
  </AbsoluteFill>
);

const useFade = (duration: number) => {
  const f = useCurrentFrame();
  return interpolate(f, [0, 8, duration - 6, duration], [0, 1, 1, 0.0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
};

const SceneView: React.FC<{ scene: TimedScene; project: Project }> = ({ scene, project }) => {
  const opacity = useFade(scene.duration);
  return (
    <AbsoluteFill style={{ opacity }}>
      {scene.type === 'intro' && <IntroScene scene={scene} project={project} />}
      {scene.type === 'photo' && <PhotoScene scene={scene} project={project} />}
      {scene.type === 'conditions' && <InfoScene title="거래 조건" rows={scene.rows} part={scene.part} parts={scene.parts} />}
      {scene.type === 'details' && <InfoScene title="매물 상세" rows={scene.rows} part={scene.part} parts={scene.parts} />}
      {scene.type === 'compare' && <CompareScene card={scene.card} />}
      {scene.type === 'office' && <OfficeScene rows={scene.rows} />}
    </AbsoluteFill>
  );
};

/** 사진을 자르거나 늘리지 않는다: 전경은 contain, 배경만 흐리게 채운다 */
const PhotoFrame: React.FC<{ photo: Photo }> = ({ photo }) => (
  <AbsoluteFill style={{ background: '#000' }}>
    <Img src={staticFile(photo.src)} style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', filter: 'blur(48px) brightness(0.45)', transform: 'scale(1.15)' }} />
    <Img src={staticFile(photo.src)} style={{ position: 'absolute', left: 0, top: 0, width: '100%', height: '100%', objectFit: 'contain' }} />
  </AbsoluteFill>
);

const Chip: React.FC<{ children: React.ReactNode; size?: number; bg?: string; color?: string }> = ({ children, size = 52, bg = 'rgba(11,18,32,0.82)', color = C.text }) => (
  <div style={{ display: 'inline-block', padding: '14px 30px', borderRadius: 18, background: bg, color, fontSize: size, fontWeight: 700, lineHeight: 1.2 }}>{children}</div>
);

const Footer: React.FC<{ project: Project }> = ({ project }) => (
  <div style={{ position: 'absolute', left: 0, right: 0, bottom: 330, padding: `18px ${SAFE.right}px 18px ${SAFE.left}px`, background: 'rgba(11,18,32,0.88)', fontSize: 34, fontWeight: 600, lineHeight: 1.35 }}>
    {project.office.name}
    <br />
    <span style={{ color: C.muted }}>등록번호 {project.office.registrationNumber} · 개업공인중개사 {project.office.brokerName}</span>
  </div>
);

const IntroScene: React.FC<{ scene: Extract<TimedScene, { type: 'intro' }>; project: Project }> = ({ scene, project }) => (
  <AbsoluteFill>
    <PhotoFrame photo={scene.photo} />
    <div style={{ position: 'absolute', left: SAFE.left, right: SAFE.right, top: 190 }}>
      <Chip size={44} bg={C.accent} color="#1a1a1a">{project.listing.propertyType === 'APARTMENT' ? '아파트' : '매물'}</Chip>
      <div style={{ marginTop: 24, fontSize: 92, fontWeight: 800, lineHeight: 1.15, textShadow: '0 4px 24px rgba(0,0,0,0.9)' }}>{scene.headline}</div>
      <div style={{ marginTop: 14, fontSize: 64, fontWeight: 700, textShadow: '0 4px 24px rgba(0,0,0,0.9)' }}>{scene.subline}</div>
    </div>
    <Footer project={project} />
  </AbsoluteFill>
);

const PhotoScene: React.FC<{ scene: Extract<TimedScene, { type: 'photo' }>; project: Project }> = ({ scene, project }) => (
  <AbsoluteFill>
    <PhotoFrame photo={scene.photo} />
    <div style={{ position: 'absolute', left: SAFE.left, top: SAFE.top }}>
      <Chip size={60}>{scene.photo.spaceLabel}</Chip>
    </div>
    <div style={{ position: 'absolute', right: SAFE.right - 40, top: SAFE.top + 8 }}>
      <Chip size={40}>{scene.index} / {scene.total}</Chip>
    </div>
    {scene.photo.caption ? (
      <div style={{ position: 'absolute', left: SAFE.left, right: SAFE.right, bottom: 520 }}>
        <Chip size={46}>{scene.photo.caption}</Chip>
      </div>
    ) : null}
    <Footer project={project} />
  </AbsoluteFill>
);

const Card: React.FC<{ title: string; sub?: string; children: React.ReactNode }> = ({ title, sub, children }) => (
  <AbsoluteFill style={{ background: `linear-gradient(180deg, ${C.bg} 0%, ${C.panel} 100%)`, padding: `${SAFE.top}px ${SAFE.right}px 330px ${SAFE.left}px`, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
    <div style={{ display: 'flex', alignItems: 'baseline', gap: 24, marginBottom: 44 }}>
      <div style={{ fontSize: 68, fontWeight: 800, color: C.accent }}>{title}</div>
      {sub ? <div style={{ fontSize: 40, color: C.muted }}>{sub}</div> : null}
    </div>
    <div>{children}</div>
  </AbsoluteFill>
);

const Row: React.FC<{ row: FactRow; i: number }> = ({ row: [label, value], i }) => {
  const f = useCurrentFrame();
  const o = interpolate(f, [10 + i * 6, 20 + i * 6], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const danger = label === '표시 사항';
  const [main, ...rest] = value.split('\n');
  return (
    <div style={{ opacity: o, marginBottom: 34, paddingBottom: 26, borderBottom: '2px solid rgba(255,255,255,0.12)' }}>
      <div style={{ fontSize: 38, color: C.muted, fontWeight: 600 }}>{label}</div>
      <div style={{ fontSize: 60, fontWeight: 800, lineHeight: 1.25, color: danger ? C.warn : C.text }}>
        {main.split(' ').map((t, k) => (
          <React.Fragment key={k}>
            <span style={{ whiteSpace: 'nowrap' }}>{t}</span>{' '}
          </React.Fragment>
        ))}
      </div>
      {rest.map((r, k) => (
        <div key={k} style={{ fontSize: 38, color: C.muted, lineHeight: 1.4, marginTop: 6, wordBreak: 'keep-all' }}>{r}</div>
      ))}
    </div>
  );
};

const InfoScene: React.FC<{ title: string; rows: FactRow[]; part: number; parts: number }> = ({ title, rows, part, parts }) => (
  <Card title={title} sub={parts > 1 ? `${part}/${parts}` : undefined}>
    {rows.map((r, i) => (
      <Row key={r[0] + i} row={r} i={i} />
    ))}
  </Card>
);

const Small: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div style={{ fontSize: 36, lineHeight: 1.4, color: C.muted, marginTop: 10, wordBreak: 'keep-all' }}>{children}</div>
);

const CompareScene: React.FC<{ card: ComparisonCard }> = ({ card }) => (
  <Card title={card.title}>
    <div style={{ background: 'rgba(255,255,255,0.08)', borderRadius: 24, padding: '26px 34px' }}>
      <div style={{ fontSize: 40, color: C.accent, fontWeight: 700 }}>{card.subjectLabel}</div>
      <div style={{ fontSize: 68, fontWeight: 800, lineHeight: 1.2 }}>{card.subjectValue}</div>
    </div>
    {card.groups.map((g) => (
      <div key={g.label} style={{ marginTop: 26, background: 'rgba(255,209,102,0.12)', borderRadius: 24, padding: '26px 34px' }}>
        <div style={{ fontSize: 40, color: C.accent, fontWeight: 700 }}>
          {card.kind === 'ASKING' ? '유사 매물 호가' : '신고 실거래'} · {g.label} · {g.countText}
        </div>
        {g.lead ? <div style={{ fontSize: 38, color: C.muted, marginTop: 4 }}>{g.lead}</div> : null}
        <div style={{ fontSize: 50, fontWeight: 800, lineHeight: 1.3, wordBreak: 'keep-all' }}>{g.rangeText}</div>
        {g.note ? <Small>{g.note}</Small> : null}
      </div>
    ))}
    <div style={{ marginTop: 22 }}>
      <Small>비교 범위: {card.scopeText}</Small>
      <Small>비교 기간: {card.periodText}</Small>
      <Small>{card.queryDateText}</Small>
      <Small>{card.sourceText}</Small>
      <Small>{card.disclaimer}</Small>
    </div>
  </Card>
);

const OfficeScene: React.FC<{ rows: FactRow[] }> = ({ rows }) => (
  <Card title="중개사무소 · 문의">
    {rows.map((r, i) => (
      <Row key={r[0]} row={r} i={i} />
    ))}
  </Card>
);

const Watermark: React.FC<{ text: string }> = ({ text }) => (
  <AbsoluteFill style={{ pointerEvents: 'none' }}>
    <div style={{ position: 'absolute', top: 0, left: 0, right: 0, padding: '20px 0', textAlign: 'center', background: 'rgba(200,30,30,0.92)', fontSize: 52, fontWeight: 800 }}>{text}</div>
    <div style={{ position: 'absolute', left: 0, right: 0, top: '46%', textAlign: 'center', whiteSpace: 'nowrap', fontSize: 100, fontWeight: 900, color: 'rgba(255,60,60,0.55)', transform: 'rotate(-18deg)', textShadow: '0 0 12px rgba(0,0,0,0.6)' }}>{text}</div>
  </AbsoluteFill>
);
