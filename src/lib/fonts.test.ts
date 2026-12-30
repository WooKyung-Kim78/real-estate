import { describe, expect, it } from 'vitest';
import { DEFAULT_FONT, FONT_OPTIONS, fontOption, fontStack, SYSTEM_FONT_STACK } from './fonts';
import { sampleProject } from './samples';
import { parseProject } from './schema';

describe('영상 글씨체', () => {
  it('기본은 빙그레 삼양체이고 글꼴을 못 불러와도 시스템 한글 폰트로 이어지는 font-family 를 만든다', () => {
    expect(DEFAULT_FONT).toBe('binggrae');
    expect(fontStack('binggrae')).toBe(`"BinggraeSamanco", ${SYSTEM_FONT_STACK}`);
    expect(fontStack('system')).toBe(SYSTEM_FONT_STACK);
    expect(fontStack(undefined)).toBe(fontStack('binggrae'));
    expect(fontOption('binggrae').files.map((f) => f.weight)).toEqual([400, 700]);
    expect(FONT_OPTIONS.map((o) => o.id)).toEqual(['binggrae', 'system']);
  });

  it('프로젝트에 글씨체가 없으면 기본값을 채우고, 알 수 없는 글씨체는 거부한다', () => {
    const { videoFont: _f, ...rest } = sampleProject() as Record<string, unknown>;
    expect(parseProject(rest).project?.videoFont).toBe('binggrae');
    expect(parseProject({ ...rest, videoFont: 'system' }).project?.videoFont).toBe('system');
    expect(parseProject({ ...rest, videoFont: 'comic' }).errors.join()).toContain('videoFont');
  });
});
