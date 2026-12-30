/**
 * 영상 글씨체 목록. 글꼴 파일은 public/fonts 에 두며(저장소에는 올리지 않음, README 참고) 파일이 없으면 시스템 한글 폰트로 대체된다.
 * 외부 웹폰트는 내려받지 않는다.
 */

export const FONT_IDS = ['binggrae', 'system'] as const;
export type FontId = (typeof FONT_IDS)[number];
export const DEFAULT_FONT: FontId = 'binggrae';

export const SYSTEM_FONT_STACK = '"Malgun Gothic", "맑은 고딕", "Noto Sans KR", "Apple SD Gothic Neo", sans-serif';

export interface FontOption {
  id: FontId;
  label: string;
  /** CSS font-family 이름 (null 이면 시스템 폰트) */
  family: string | null;
  /** public/ 기준 파일 경로와 굵기 */
  files: { file: string; weight: number }[];
}

export const FONT_OPTIONS: FontOption[] = [
  {
    id: 'binggrae',
    label: '빙그레 삼양체',
    family: 'BinggraeSamanco',
    files: [
      { file: 'fonts/BinggraeSamanco.ttf', weight: 400 },
      { file: 'fonts/BinggraeSamanco-Bold.ttf', weight: 700 },
    ],
  },
  { id: 'system', label: '시스템 고딕 (맑은 고딕 · Noto Sans KR)', family: null, files: [] },
];

export const fontOption = (id: FontId | undefined): FontOption => FONT_OPTIONS.find((o) => o.id === id) ?? FONT_OPTIONS.find((o) => o.id === DEFAULT_FONT)!;

/** 선택한 글씨체의 font-family 값. 글꼴을 불러오지 못해도 시스템 한글 폰트로 이어진다. */
export const fontStack = (id: FontId | undefined): string => {
  const o = fontOption(id);
  return o.family ? `"${o.family}", ${SYSTEM_FONT_STACK}` : SYSTEM_FONT_STACK;
};
