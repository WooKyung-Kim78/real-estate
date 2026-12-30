import React, { useEffect, useMemo, useState } from 'react';
import { AbsoluteFill, Audio, Img, Sequence, continueRender, delayRender, interpolate, staticFile, useCurrentFrame } from 'remotion';
import type { ComparisonCard } from '../lib/compare/cards';
import type { FactRow } from '../lib/facts';
import { planRender, type ExportMode, type RenderPlan } from '../lib/exportGuard';
import { fontOption, fontStack, SYSTEM_FONT_STACK, type FontId } from '../lib/fonts';
import { LAST_FADE_OUT, OVERLAP, overlayManifest } from '../lib/fastPlan';
import { motionAt, type PhotoMotion } from '../lib/motion';
import { isUserMedia, userMediaFile } from '../lib/media';
import { propertyShortLabel } from '../lib/property';
import type { Photo, Project } from '../lib/schema';
import { NARRATION_DELAY, type TimedScene } from '../lib/storyboard';

/** 시스템 한글 폰트 묶음 (글씨체를 고르지 않았거나 글꼴 파일이 없을 때의 대체) */
export const FONT = SYSTEM_FONT_STACK;

/**
 * 선택한 글씨체의 글꼴 파일(public/fonts)을 렌더·미리보기 전에 불러온다. 렌더 중에는 delayRender 로 첫 프레임 전에 끝낸다.
 * 파일이 없거나 불러오지 못해도 렌더를 막지 않고 시스템 한글 폰트로 이어진다.
 */
function useVideoFont(id: FontId | undefined) {
  const opt = fontOption(id);
  const [handle] = useState(() => (opt.files.length ? delayRender(`video-font:${opt.id}`) : null));
  useEffect(() => {
    let released = false;
    const release = () => {
      if (handle !== null && !released) {
        released = true;
        continueRender(handle);
      }
    };
    if (!opt.family || !opt.files.length) return release();
    Promise.all(
      opt.files.map(async (f) => {
        const face = new FontFace(opt.family!, `url(${staticFile(f.file)})`, { weight: String(f.weight) });
        await face.load();
        document.fonts.add(face);
      }),
    )
      .catch(() => undefined)
      .finally(release);
  }, [opt.id]);
}

export type ListingVideoProps = {
  project: Project;
  requestedMode: ExportMode;
  /** 사용자가 올린 사진(user-media/…)을 읽어 올 주소의 기준. 렌더 때는 로컬 임시 서버, 브라우저 미리보기는 /api/media */
  mediaBase?: string;
};

const MediaBaseContext = React.createContext<string | undefined>(undefined);
const useMediaSrc = (src: string) => {
  const base = React.useContext(MediaBaseContext);
  return isUserMedia(src) ? `${base ?? '/api/media'}/${userMediaFile(src)}` : staticFile(src);
};

const C = { bg: '#0b1220', panel: '#16213a', text: '#ffffff', muted: '#a9b6d0', accent: '#ffd166', warn: '#ff8a8a' };
// 쇼츠 하단·우측 UI 와 겹치지 않도록 내용은 이 안전 영역 안에 둔다
const SAFE = { left: 64, right: 130, top: 280 };
// 유튜브 숏츠는 상단(뒤로가기·검색·재생 위치), 하단(채널명·구독 버튼·제목), 우측(좋아요·공유)을 UI가 덮는다. 필수표시와 자막은 그 안쪽에 둔다
const BOTTOM = { footer: 600, caption: 760, card: 560 };

export const ListingVideo: React.FC<ListingVideoProps> = ({ project, requestedMode, mediaBase }) => {
  const plan = useMemo(() => planRender(project, requestedMode), [project, requestedMode]);
  return (
    <MediaBaseContext.Provider value={mediaBase}>
      <VideoFromPlan project={project} plan={plan} />
    </MediaBaseContext.Provider>
  );
};

/** 장면 전환: 다음 장면이 앞 장면 위로 이 프레임 수 동안 서서히 나타난다 (앞 장면은 그만큼 더 길게 유지) */
export { OVERLAP };

/**
 * 빠른 렌더용 ‘글씨만’ 모드. 사진·장면 전환·소리는 sharp/FFmpeg 가 처리하므로 여기서는
 * 사진을 그리지 않고(그라데이션만) 장면 불투명도도 1 로 둔다. 같은 컴포넌트를 쓰므로 글자 모양은 미리보기와 같다.
 */
const OverlayModeContext = React.createContext(false);

/** 장면 시작 직후(NARRATION_DELAY 프레임 뒤) 아나운서 음성을 재생한다 */
const NarrationAudio: React.FC<{ src: string }> = ({ src }) => {
  const url = useMediaSrc(src);
  return (
    <Sequence from={NARRATION_DELAY} layout="none">
      <Audio src={url} />
    </Sequence>
  );
};

/** 배경 음악: 영상 전체 길이에 걸쳐 반복 재생하고 처음·끝은 부드럽게 줄인다. 음성이 있는 영상은 음악을 한 단계 낮춘다. */
const Music: React.FC<{ file: string; volume: number; frames: number; underNarration: boolean }> = ({ file, volume, frames, underNarration }) => {
  const base = underNarration ? volume * 0.6 : volume;
  return (
    <Audio
      src={staticFile(`music/${file}`)}
      loop
      volume={(f) => base * interpolate(f, [0, 30, Math.max(31, frames - 45), Math.max(32, frames)], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })}
    />
  );
};

const VideoFromPlan: React.FC<{ project: Project; plan: RenderPlan }> = ({ project, plan }) => {
  const scenes = plan.storyboard.scenes;
  useVideoFont(project.videoFont);
  const music = project.audio.music;
  return (
    <AbsoluteFill style={{ background: C.bg, fontFamily: fontStack(project.videoFont), color: C.text }}>
      {music.id && music.volume > 0 ? <Music file={music.id} volume={music.volume} frames={plan.storyboard.totalFrames} underNarration={scenes.some((s) => s.narration)} /> : null}
      {scenes.map((s, i) => {
        const last = i === scenes.length - 1;
        const total = s.duration + (last ? 0 : OVERLAP);
        return (
          <Sequence key={i} from={s.from} durationInFrames={total} layout="none">
            <SceneView scene={s} project={project} total={total} first={i === 0} last={last} />
          </Sequence>
        );
      })}
      {plan.watermark ? <Watermark text={plan.watermark} /> : null}
    </AbsoluteFill>
  );
};

const SceneView: React.FC<{ scene: TimedScene; project: Project; total: number; first: boolean; last: boolean }> = ({ scene, project, total, first, last }) => {
  const f = useCurrentFrame();
  const overlayMode = React.useContext(OverlayModeContext);
  const fadeIn = overlayMode || first ? 1 : interpolate(f, [0, OVERLAP], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const fadeOut = !overlayMode && last ? interpolate(f, [total - LAST_FADE_OUT, total], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }) : 1;
  return (
    <AbsoluteFill style={{ opacity: fadeIn * fadeOut }}>
      {scene.narration && !overlayMode ? <NarrationAudio src={scene.narration.src} /> : null}
      {scene.type === 'intro' && <IntroScene scene={scene} project={project} total={total} />}
      {scene.type === 'photo' && <PhotoScene scene={scene} project={project} total={total} />}
      {scene.type === 'conditions' && <InfoScene title="거래 조건" rows={scene.rows} part={scene.part} parts={scene.parts} />}
      {scene.type === 'details' && <InfoScene title="매물 상세" rows={scene.rows} part={scene.part} parts={scene.parts} />}
      {scene.type === 'compare' && <CompareScene card={scene.card} />}
      {scene.type === 'office' && <OfficeScene rows={scene.rows} />}
    </AbsoluteFill>
  );
};

/**
 * 사진을 화면 전체에 꽉 채운다(object-fit: cover, 가로 사진은 좌우가 잘림). 사진마다 랜덤(고정 시드) 모션이 적용된다:
 * 확대·축소·좌우·상하·대각 이동. 배율이 항상 이동 허용량보다 커서 가장자리가 비지 않는다.
 * 글자가 읽히도록 위·아래에 어두운 그라데이션을 깐다 (사진 자체는 보정하지 않는다).
 */
const PhotoFrame: React.FC<{ photo: Photo; motion: PhotoMotion; total: number }> = ({ photo, motion, total }) => {
  const f = useCurrentFrame();
  const overlayMode = React.useContext(OverlayModeContext);
  const m = motionAt(motion, f / Math.max(1, total - 1));
  const src = useMediaSrc(photo.src);
  return (
    <AbsoluteFill style={{ background: overlayMode ? 'transparent' : '#000', overflow: 'hidden' }}>
      {overlayMode ? null : (
        <Img
          src={src}
          style={{
            position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover',
            objectPosition: `${m.posX}% ${m.posY}%`,
            transform: `translate(${m.tx}%, ${m.ty}%) scale(${m.scale})`,
            transformOrigin: '50% 50%', willChange: 'transform',
          }}
        />
      )}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, height: 520, background: 'linear-gradient(to bottom, rgba(0,0,0,0.55), rgba(0,0,0,0))' }} />
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: 980, background: 'linear-gradient(to bottom, rgba(0,0,0,0), rgba(0,0,0,0.78))' }} />
    </AbsoluteFill>
  );
};

const Chip: React.FC<{ children: React.ReactNode; size?: number; bg?: string; color?: string }> = ({ children, size = 52, bg = 'rgba(11,18,32,0.82)', color = C.text }) => (
  <div style={{ display: 'inline-block', padding: '14px 30px', borderRadius: 18, background: bg, color, fontSize: size, fontWeight: 700, lineHeight: 1.2 }}>{children}</div>
);

const Footer: React.FC<{ project: Project }> = ({ project }) => (
  <div style={{ position: 'absolute', left: 0, right: 0, bottom: BOTTOM.footer, padding: `18px ${SAFE.right}px 18px ${SAFE.left}px`, fontSize: 38, fontWeight: 700, lineHeight: 1.35, textShadow: '0 2px 14px rgba(0,0,0,0.95), 0 0 4px rgba(0,0,0,0.9)' }}>
    {project.office.name}
    <br />
    <span style={{ color: '#d6deef', fontSize: 34 }}>등록번호 {project.office.registrationNumber} · 개업공인중개사 {project.office.brokerName}</span>
  </div>
);

const IntroScene: React.FC<{ scene: Extract<TimedScene, { type: 'intro' }>; project: Project; total: number }> = ({ scene, project, total }) => (
  <AbsoluteFill>
    <PhotoFrame photo={scene.photo} motion={scene.motion} total={total} />
    <div style={{ position: 'absolute', left: SAFE.left, right: SAFE.right, top: 300 }}>
      <Chip size={44} bg={C.accent} color="#1a1a1a">{propertyShortLabel(project.listing.propertyType)}</Chip>
      <div style={{ marginTop: 24, fontSize: 92, fontWeight: 800, lineHeight: 1.15, textShadow: '0 4px 24px rgba(0,0,0,0.9)' }}>{scene.headline}</div>
      <div style={{ marginTop: 14, fontSize: 64, fontWeight: 700, textShadow: '0 4px 24px rgba(0,0,0,0.9)' }}>{scene.subline}</div>
    </div>
    <Footer project={project} />
  </AbsoluteFill>
);

const PhotoScene: React.FC<{ scene: Extract<TimedScene, { type: 'photo' }>; project: Project; total: number }> = ({ scene, project, total }) => (
  <AbsoluteFill>
    <PhotoFrame photo={scene.photo} motion={scene.motion} total={total} />
    <div style={{ position: 'absolute', left: SAFE.left, top: SAFE.top }}>
      <Chip size={60}>{scene.photo.spaceLabel}</Chip>
    </div>
    <div style={{ position: 'absolute', right: SAFE.right - 40, top: SAFE.top + 8 }}>
      <Chip size={40}>{scene.index} / {scene.total}</Chip>
    </div>
    {scene.photo.caption ? (
      // 배지 배경 없이 글씨만, 가운데 정렬. 숏츠 우측 버튼과 겹치지 않도록 좌우 같은 여백을 둔다
      <div style={{ position: 'absolute', left: 140, right: 140, bottom: BOTTOM.caption, textAlign: 'center', fontSize: 62, fontWeight: 800, lineHeight: 1.35, wordBreak: 'keep-all', textShadow: '0 3px 16px rgba(0,0,0,0.95), 0 0 6px rgba(0,0,0,0.9)' }}>
        {scene.photo.caption}
      </div>
    ) : null}
    <Footer project={project} />
  </AbsoluteFill>
);

const Card: React.FC<{ title: string; sub?: string; children: React.ReactNode }> = ({ title, sub, children }) => (
  <AbsoluteFill style={{ background: `linear-gradient(180deg, ${C.bg} 0%, ${C.panel} 100%)`, padding: `${SAFE.top}px ${SAFE.right}px ${BOTTOM.card}px ${SAFE.left}px`, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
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

export type ListingOverlayProps = ListingVideoProps;

/**
 * 빠른 렌더가 정지 화면(투명 PNG)을 한 번에 뽑을 때 쓰는 컴포지션. 프레임 번호 k 는 overlayManifest 의 k 번째 정지 화면
 * (장면 번호 + 장면 시작 기준 프레임)이고, 마지막 다음 번호는 워터마크다. 사진은 그리지 않는다 (sharp 가 원본 사진으로 처리한다).
 */
export const ListingOverlay: React.FC<ListingOverlayProps> = ({ project, requestedMode }) => {
  const plan = useMemo(() => planRender(project, requestedMode), [project, requestedMode]);
  useVideoFont(project.videoFont);
  const k = useCurrentFrame();
  const manifest = useMemo(() => overlayManifest(plan.storyboard), [plan]);
  const scenes = plan.storyboard.scenes;
  const ref = manifest[k];
  const s = ref ? scenes[ref.scene] : undefined;
  const last = ref ? ref.scene === scenes.length - 1 : false;
  const total = s ? s.duration + (last ? 0 : OVERLAP) : 0;
  return (
    <OverlayModeContext.Provider value>
      <AbsoluteFill style={{ fontFamily: fontStack(project.videoFont), color: C.text }}>
        {s && ref ? (
          // 장면 안의 시간(ref.f)으로 그리도록 Sequence 로 시간을 옮긴다
          <Sequence from={k - ref.f} layout="none">
            <SceneView scene={s} project={project} total={total} first={ref.scene === 0} last={last} />
          </Sequence>
        ) : plan.watermark ? (
          <Watermark text={plan.watermark} />
        ) : null}
      </AbsoluteFill>
    </OverlayModeContext.Provider>
  );
};
