import { describe, expect, it } from 'vitest';
import { buildComparisonCards } from './compare/cards';
import { planRender } from './exportGuard';
import { sampleProject } from './samples';
import { buildStoryboard, FPS } from './storyboard';
import { generateYoutubeCopy } from './youtube';
import { scanAdText } from './adPhrases';
import { parseAllowedExternalUrl } from './links';
import { formatManwon } from './format';
import { sha256, stableStringify } from './hash';

describe('영상 구성', () => {
  for (const photos of [5, 6, 8, 10]) {
    for (const reportedCount of [5, 0]) {
      it(`사진 ${photos}장, 비교 카드 ${reportedCount ? '있음' : '없음'}: 45~55초, 인트로 3초`, () => {
        const p = sampleProject({ photos, reportedCount });
        const sb = planRender(p, 'review').storyboard;
        expect(sb.seconds).toBeGreaterThanOrEqual(45);
        expect(sb.seconds).toBeLessThanOrEqual(55);
        expect(sb.scenes[0]).toMatchObject({ type: 'intro', from: 0, duration: 3 * FPS });
        const compare = sb.scenes.filter((s) => s.type === 'compare');
        expect(compare).toHaveLength(reportedCount ? 1 : 0);
        for (const c of compare) expect(c.duration / FPS).toBeGreaterThanOrEqual(6), expect(c.duration / FPS).toBeLessThanOrEqual(8);
        expect(sb.scenes.at(-1)?.type).toBe('office');
        expect(sb.scenes.some((s) => s.type === 'conditions')).toBe(true);
        expect(sb.scenes.some((s) => s.type === 'details')).toBe(true);
      });
    }
  }

  it('사진을 사용자 지정 순서대로 소개하고 사용 안 함 사진은 뺀다', () => {
    const p = sampleProject({ photos: 6 });
    const photos = p.photos.map((x, i) => ({ ...x, order: 6 - i, useInVideo: i !== 1 }));
    const sb = buildStoryboard({ ...p, photos }, []);
    const ids = sb.scenes.flatMap((s) => (s.type === 'intro' || s.type === 'photo' ? [s.photo.photoId] : []));
    expect(ids).toEqual(['p6', 'p5', 'p4', 'p3', 'p1']);
  });

  it('정보가 많으면 글씨를 줄이지 않고 카드를 나눈다', () => {
    const sb = buildStoryboard(sampleProject(), []);
    const parts = sb.scenes.filter((s) => s.type === 'details');
    expect(parts.length).toBeGreaterThan(1);
    expect(parts.every((s) => s.type === 'details' && s.rows.length <= 5)).toBe(true);
  });

  it('위반건축물·미등기는 상세 카드에 자동 표시된다', () => {
    const p = sampleProject();
    const q = { ...p, listing: { ...p.listing, buildingRegistry: { violationBuilding: 'YES' as const, unregistered: 'YES' as const } } };
    const rows = buildStoryboard(q, []).scenes.flatMap((s) => (s.type === 'details' ? s.rows : []));
    expect(rows).toContainEqual(['표시 사항', '위반건축물, 미등기건물']);
  });

  it('관리비 미확인은 ‘확인 불가’로 표시하고 0원으로 표시하지 않는다', () => {
    const p = sampleProject();
    const q = { ...p, listing: { ...p.listing, maintenanceFee: { ...p.listing.maintenanceFee, status: 'UNKNOWN' as const, monthlyKrw: undefined, items: [] } } };
    const rows = buildStoryboard(q, []).scenes.flatMap((s) => (s.type === 'conditions' ? s.rows : []));
    expect(rows.find(([k]) => k === '관리비')?.[1]).toBe('확인 불가');
  });

  it('중개사무소 필수 표시는 비교 카드가 없어도 유지된다', () => {
    const sb = buildStoryboard(sampleProject({ reportedCount: 0 }), []);
    const office = sb.scenes.find((s) => s.type === 'office');
    expect(office && office.type === 'office' ? office.rows.map(([k]) => k) : []).toEqual(['중개사무소', '소재지', '연락처', '등록번호', '개업공인중개사']);
  });
});

describe('YouTube 제목·설명란 초안', () => {
  it('승인 데이터에서 비교 범위·기간·유효 건수·조회일·출처를 설명란에 넣는다', () => {
    const p = sampleProject();
    const y = generateYoutubeCopy(p);
    expect(y.title.length).toBeLessThanOrEqual(100);
    expect(y.title).toContain('가상한빛아파트');
    for (const s of ['이 매물 호가', '최근 신고 실거래 참고', '유효 5건', '전용 84.97㎡ ±5㎡', '최근 90일', '조회일 2026년 12월 29일', '국토교통부 실거래가 공개시스템 CSV', '등록번호: 11000-2026-00001', '개업공인중개사: 김가상', '남향 (거실·안방 등 주실 기준)'])
      expect(y.description).toContain(s);
    expect(y.warnings).toEqual([]);
  });

  it('비교 카드가 빠져도 매물·중개사무소 정보는 유지하고 비교 블록은 없다', () => {
    const y = generateYoutubeCopy(sampleProject({ reportedCount: 2 }));
    expect(y.description).not.toContain('주변 비교 참고');
    expect(y.description).toContain('[중개사무소]');
    expect(y.description).toContain('02-000-0000');
  });

  it('우위 문구가 자동 생성되지 않는다', () => {
    const y = generateYoutubeCopy(sampleProject());
    expect(scanAdText(`${y.title}\n${y.description}`)).toEqual([]);
    expect(y.description).toContain('보증하지 않습니다');
  });

  it('카드의 라벨은 호가와 실거래가 서로 다르다', () => {
    const { cards } = buildComparisonCards(sampleProject());
    expect(cards[0].subjectLabel).toBe('이 매물 호가');
    expect(cards[0].title).toBe('최근 신고 실거래 참고');
  });
});

describe('보조 규칙', () => {
  it('네이버 링크는 허용 도메인의 HTTPS 만 연다', () => {
    expect(parseAllowedExternalUrl('https://new.land.naver.com/complexes/1').ok).toBe(true);
    expect(parseAllowedExternalUrl('http://new.land.naver.com/x').ok).toBe(false);
    expect(parseAllowedExternalUrl('https://evil.example.com/x').ok).toBe(false);
    expect(parseAllowedExternalUrl('https://new.land.naver.com.evil.com/x').ok).toBe(false);
    expect(parseAllowedExternalUrl('https://user:pw@new.land.naver.com/x').ok).toBe(false);
    expect(parseAllowedExternalUrl('javascript:alert(1)').ok).toBe(false);
  });

  it('금액 표시: 누락은 확인 불가이며 0원이 아니다', () => {
    expect(formatManwon(125000)).toBe('12억 5,000만원');
    expect(formatManwon(120000)).toBe('12억원');
    expect(formatManwon(9500)).toBe('9,500만원');
    expect(formatManwon(undefined)).toBe('확인 불가');
  });

  it('SHA-256 과 안정 직렬화', () => {
    expect(sha256('abc')).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
    expect(stableStringify({ b: 1, a: [2, undefined] })).toBe(stableStringify({ a: [2, undefined], b: 1 }));
  });
});
