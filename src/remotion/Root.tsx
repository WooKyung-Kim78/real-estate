import React from 'react';
import { Composition } from 'remotion';
import { z } from 'zod';
import { planRender } from '../lib/exportGuard';
import { overlayManifest } from '../lib/fastPlan';
import { ProjectSchema } from '../lib/schema';
import { sampleProject } from '../lib/samples';
import { FPS, HEIGHT, WIDTH } from '../lib/storyboard';
import { COMPOSITION_ID, OVERLAY_COMPOSITION_ID } from './constants';
import { ListingOverlay, ListingVideo, type ListingOverlayProps, type ListingVideoProps } from './ListingVideo';

export { COMPOSITION_ID, OVERLAY_COMPOSITION_ID };

const propsSchema = z.object({
  project: ProjectSchema,
  requestedMode: z.enum(['review', 'publish']),
  mediaBase: z.string().optional(),
});


// Studio 기본 미리보기는 가상 샘플(테스트 데이터)이므로 항상 ‘테스트용 · 게시 금지’ 워터마크가 붙는다
const defaultProps: ListingVideoProps = {
  project: { ...sampleProject({ approved: false }), listing: { ...sampleProject({ approved: false }).listing, isTestData: true } },
  requestedMode: 'review',
};

export const Root: React.FC = () => (
  <>
    <Composition<typeof propsSchema, ListingVideoProps>
      id={COMPOSITION_ID}
      component={ListingVideo}
      schema={propsSchema}
      defaultProps={defaultProps}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={FPS * 50}
      calculateMetadata={({ props }) => {
        const plan = planRender(props.project, props.requestedMode);
        return { durationInFrames: Math.max(FPS, plan.storyboard.totalFrames) };
      }}
    />
    <Composition<typeof propsSchema, ListingOverlayProps>
      id={OVERLAY_COMPOSITION_ID}
      component={ListingOverlay}
      schema={propsSchema}
      defaultProps={defaultProps}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={FPS * 50}
      calculateMetadata={({ props }) => {
        const plan = planRender(props.project, props.requestedMode);
        // 정지 화면 목록 + 워터마크 1장
        return { durationInFrames: Math.max(1, overlayManifest(plan.storyboard).length + 1) };
      }}
    />
  </>
);
