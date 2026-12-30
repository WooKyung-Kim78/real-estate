import { describe, expect, it } from 'vitest';
import { sampleProject } from '../samples';
import type { Photo, Project } from '../schema';
import { applyAllDrafts, applyDraftLabel, imageVersionOf, makeDraft, selectBatchTargets } from './guard';
import { applyIntakeToProject, buildIntakePreview, extractAmountsManwon, IntakeResultSchema, parseKoreanMoneyManwon, pyeongToM2, redactForAi, type IntakeResult } from './intake';

const NOTE = `엠베시애비뉴빌 동빙고동1-70 302호
전용 68평
방4화3
주차2대
( 렌트가능)3천3백/1200년 2년선납
(월세: 보증금2억/1200)/즉시입주
관리비 50만원`;

/** 모델이 낼 법한 응답 (모의) */
const raw = (over: Partial<IntakeResult> = {}): IntakeResult => ({
  propertyType: 'UNKNOWN',
  sido: '서울특별시',
  sigungu: '용산구',
  legalDong: '동빙고동',
  jibun: '1-70',
  complexName: '엠베시애비뉴빌',
  buildingDong: null,
  addressInferred: true,
  area: { text: '전용 68평', value: 68, unit: '평', isExclusive: true },
  rooms: 4,
  bathrooms: 3,
  parkingSpaces: 2,
  offers: [
    { kind: 'OTHER', text: '( 렌트가능)3천3백/1200년 2년선납', priceManwon: null, depositManwon: 3300, monthlyRentManwon: 1200 },
    { kind: 'MONTHLY_RENT', text: '(월세: 보증금2억/1200)', priceManwon: null, depositManwon: 20000, monthlyRentManwon: 1200 },
  ],
  maintenanceFee: { text: '관리비 50만원', monthlyKrw: 500000 },
  moveIn: { text: '즉시입주', kind: 'IMMEDIATE', date: null },
  photoFacts: [],
  notes: [],
  ...over,
});
const field = (p: ReturnType<typeof buildIntakePreview>, path: string) => p.fields.find((f) => f.path === path);

describe('한국어 금액 파서', () => {
  it('억·천·백·만 표기를 만원 단위로 바꾼다', () => {
    expect(parseKoreanMoneyManwon('3천3백')).toBe(3300);
    expect(parseKoreanMoneyManwon('2억')).toBe(20000);
    expect(parseKoreanMoneyManwon('1억2천')).toBe(12000);
    expect(parseKoreanMoneyManwon('12억5천만원')).toBe(125000);
    expect(parseKoreanMoneyManwon('1,200만원')).toBe(1200);
    expect(parseKoreanMoneyManwon('50만원')).toBe(50);
    expect(parseKoreanMoneyManwon('1.5억')).toBe(15000);
    expect(parseKoreanMoneyManwon('금액미정')).toBeNull();
  });

  it('문장에서 금액 후보를 모두 뽑는다', () => {
    expect(extractAmountsManwon('(월세: 보증금2억/1200)')).toEqual(expect.arrayContaining([20000, 1200]));
    expect(extractAmountsManwon('3천3백/1200년 2년선납')).toEqual(expect.arrayContaining([3300, 1200]));
  });

  it('평 → ㎡ 환산은 1평=400/121㎡ 로 한다', () => {
    expect(pyeongToM2(68)).toBe(224.79);
    expect(pyeongToM2(25)).toBe(82.64);
  });
});

describe('외부 전송 전 정리', () => {
  it('전화번호·이메일은 지우고 주소·금액은 남긴다', () => {
    const r = redactForAi('동빙고동1-70 302호 월세 1200 문의 010-1234-5678 / 02.123.4567 / a.b@c.com');
    expect(r.redacted).toBe(true);
    expect(r.text).toContain('동빙고동1-70');
    expect(r.text).not.toMatch(/010-1234|02\.123|a\.b@c/);
    expect(redactForAi('전용 68평').redacted).toBe(false);
  });
});

describe('메모 → 기초 데이터 미리보기', () => {
  it('예시 메모: 월세 보증금·월 차임을 쌍으로, 평수는 ㎡ 환산으로, 추정값은 기본 해제로 제안한다', () => {
    const p = buildIntakePreview(raw(), NOTE);
    expect(field(p, 'listing.dealType')).toMatchObject({ value: 'MONTHLY_RENT', defaultChecked: true });
    expect(field(p, 'listing.monthlyDepositManwon')).toMatchObject({ value: 20000, defaultChecked: true, review: null });
    expect(field(p, 'listing.monthlyRentManwon')).toMatchObject({ value: 1200, defaultChecked: true });
    expect(field(p, 'listing.salePriceManwon')).toBeUndefined();
    expect(field(p, 'listing.jeonseDepositManwon')).toBeUndefined();

    const area = field(p, 'listing.exclusiveAreaM2')!;
    expect(area).toMatchObject({ value: 224.79, basis: 'converted', defaultChecked: true });
    expect(area.review).toContain('공급면적');

    expect(field(p, 'listing.location.legalDong')).toMatchObject({ basis: 'explicit', defaultChecked: true });
    expect(field(p, 'listing.location.jibun')?.value).toBe('1-70');
    // 메모에 없는 시·도/시·군·구는 AI 추정이라 기본 해제
    expect(field(p, 'listing.location.sido')).toMatchObject({ basis: 'inferred', defaultChecked: false });
    expect(field(p, 'listing.location.sigungu')).toMatchObject({ basis: 'inferred', defaultChecked: false });

    expect(field(p, 'listing.rooms')?.value).toBe(4);
    expect(field(p, 'listing.bathrooms')?.value).toBe(3);
    expect(field(p, 'listing.parking')?.value).toEqual({ status: 'AVAILABLE', spaces: 2, note: '' });
    expect(field(p, 'listing.maintenanceFee')).toMatchObject({ value: { monthlyKrw: 500000 }, defaultChecked: true });
    expect(field(p, 'listing.maintenanceFee')?.review).toContain('비목별');
    // 즉시입주는 미확인이므로 기본 해제, 층·호수는 제안하지 않는다
    expect(field(p, 'listing.moveIn')).toMatchObject({ defaultChecked: false });
    expect(p.fields.some((f) => /floor|호/.test(f.path))).toBe(false);
    // 연세·렌트 조건은 항목에 넣지 않고 메모로 남긴다
    expect(p.notes.join('\n')).toContain('렌트가능');
    expect(p.photoFacts.map((f) => f.text)).toEqual(expect.arrayContaining(['욕실 3개', '방 4개']));
  });

  it('모델이 이미 notes 에 넣은 조건은 ‘다른 거래 조건’으로 중복해서 보여 주지 않는다', () => {
    const p = buildIntakePreview(raw({ notes: ['( 렌트가능)3천3백/1200년 2년선납'] }), NOTE);
    expect(p.notes.filter((n) => n.includes('렌트가능'))).toHaveLength(1);
    expect(buildIntakePreview(raw(), NOTE).notes.filter((n) => n.includes('렌트가능'))).toHaveLength(1);
  });

  it('모델이 계산한 금액이 원문의 숫자와 다르면 검토 대상으로 표시하고 기본 해제한다', () => {
    const wrong = raw({ offers: [{ kind: 'MONTHLY_RENT', text: '(월세: 보증금2억/1200)', priceManwon: null, depositManwon: 2000, monthlyRentManwon: 1200 }] });
    const f = field(buildIntakePreview(wrong, NOTE), 'listing.monthlyDepositManwon')!;
    expect(f.defaultChecked).toBe(false);
    expect(f.review).toContain('일치하지 않습니다');
  });

  it('‘전용’이라고 적히지 않은 평수는 전용면적으로 자동 선택하지 않는다', () => {
    const a = raw({ area: { text: '68평', value: 68, unit: '평', isExclusive: null } });
    expect(field(buildIntakePreview(a, '68평 방4'), 'listing.exclusiveAreaM2')?.defaultChecked).toBe(false);
  });

  it('원문에 없는 문구를 근거라고 주장한 사진 관련 사실은 기본 해제한다', () => {
    const p = buildIntakePreview(raw({ photoFacts: [{ space: '주방', text: '올화이트 주방', evidence: '올화이트 주방' }] }), NOTE);
    expect(p.photoFacts.find((f) => f.text === '올화이트 주방')).toMatchObject({ source: 'note', defaultChecked: false });
  });

  it('거래 조건이 없으면 경고하고, 빌라 등 아파트가 아닌 유형은 지원 유형으로 제안한다(유형 낱말이 메모에 있으면 기본 체크, 이름으로 짐작한 것이면 기본 해제)', () => {
    const p = buildIntakePreview(raw({ propertyType: 'VILLA', offers: [] }), NOTE);
    expect(p.warnings.join('\n')).toMatch(/조건을 찾지 못했습니다/);
    expect(field(p, 'listing.propertyType')).toMatchObject({ value: 'VILLA', display: '빌라·다세대', basis: 'inferred', defaultChecked: false });
    const explicit = buildIntakePreview(raw({ propertyType: 'VILLA' }), `${NOTE}\n신축 빌라`);
    expect(field(explicit, 'listing.propertyType')).toMatchObject({ value: 'VILLA', basis: 'explicit', defaultChecked: true, evidence: '빌라' });
    expect(field(buildIntakePreview(raw({ propertyType: 'APARTMENT' }), NOTE), 'listing.propertyType')).toBeUndefined();
  });

  it('모델 응답은 관대하게 읽는다: 문자열 숫자·알 수 없는 열거값·잘못된 일부 항목을 바로잡거나 버리고, 객체가 아니면 거부한다', () => {
    expect(IntakeResultSchema.safeParse(raw()).success).toBe(true);
    const messy = IntakeResultSchema.parse({
      ...raw(),
      extra: 1,
      propertyType: '빌라',
      rooms: '4',
      bathrooms: 'many',
      area: { text: '전용 68평', value: '68', unit: '평형', isExclusive: 'true' },
      offers: [{ kind: 'LEASE', text: '(월세: 보증금2억/1200)', depositManwon: '20,000', monthlyRentManwon: 1200 }, 'garbage'],
      photoFacts: [{ space: '주차장', text: 'x', evidence: 'x' }, { space: '욕실', text: '욕실 3개', evidence: '방4화3' }],
      notes: null,
    });
    expect(messy).toMatchObject({ propertyType: 'UNKNOWN', rooms: 4, bathrooms: null, area: { value: 68, unit: '평', isExclusive: true }, notes: [] });
    expect(messy.offers).toEqual([{ kind: 'OTHER', text: '(월세: 보증금2억/1200)', priceManwon: null, depositManwon: 20000, monthlyRentManwon: 1200 }]);
    expect(messy.photoFacts.map((f) => f.space)).toEqual(['욕실']);
    expect(IntakeResultSchema.safeParse([]).success).toBe(false);
    expect(IntakeResultSchema.safeParse('text').success).toBe(false);
  });
});

describe('새 매물에 적용', () => {
  const blank = (): Project => ({ ...sampleProject({ approved: false }), approval: undefined });
  const meta = { provider: 'openai', model: 'm', analyzedAt: '2026-12-30T00:00:00.000Z' };

  it('선택한 항목만 listing 에 넣고 중개의뢰·거래 상태·사무소·승인은 건드리지 않는다', () => {
    const base = blank();
    const p = buildIntakePreview(raw(), NOTE);
    const picked = p.fields.filter((f) => f.defaultChecked).map((f) => ({ path: f.path, value: f.value }));
    const r = applyIntakeToProject(base, { fields: picked, photoFacts: p.photoFacts.map((f) => ({ space: f.space, text: f.text })), notes: ['( 렌트가능)3천3백/1200년 2년선납', '  '], meta });
    expect(r.error).toBeUndefined();
    expect(r.project!.intake?.notes).toEqual(['( 렌트가능)3천3백/1200년 2년선납']); // 항목에 못 넣은 메모는 내부 메모로 보관 (listing·영상에는 들어가지 않음)
    expect(JSON.stringify(r.project!.listing)).not.toContain('렌트가능');
    const l = r.project!.listing;
    expect([l.dealType, l.monthlyDepositManwon, l.monthlyRentManwon, l.rooms, l.bathrooms, l.exclusiveAreaM2]).toEqual(['MONTHLY_RENT', 20000, 1200, 4, 3, 224.79]);
    expect(l.parking).toMatchObject({ status: 'AVAILABLE', spaces: 2 });
    expect(l.maintenanceFee).toMatchObject({ status: 'CONFIRMED', monthlyKrw: 500000 });
    expect(l.location.sido).toBe(base.listing.location.sido); // 해제된 추정값은 적용되지 않음
    expect(l.brokerageRequest).toEqual(base.listing.brokerageRequest);
    expect(l.status).toBe(base.listing.status);
    expect(r.project!.office).toEqual(base.office);
    expect(r.project!.approval).toBeUndefined();
    expect(r.project!.intake?.photoFacts.map((f) => f.text)).toEqual(expect.arrayContaining(['욕실 3개']));
  });

  it('허용되지 않은 경로나 잘못된 값은 거부한다', () => {
    expect(applyIntakeToProject(blank(), { fields: [{ path: 'listing.status', value: 'AVAILABLE' }], photoFacts: [], meta }).error).toContain('적용할 수 없는');
    expect(applyIntakeToProject(blank(), { fields: [{ path: 'listing.brokerageRequest', value: { confirmed: true } }], photoFacts: [], meta }).error).toBeTruthy();
    expect(applyIntakeToProject(blank(), { fields: [{ path: 'listing.rooms', value: 'many' }], photoFacts: [], meta }).error).toContain('값이 올바르지 않습니다');
  });
});

describe('사진 공간 라벨·메모 사실 (초안)', () => {
  const sendable = (p: Photo): Photo => ({ ...p, sha256: `h-${p.photoId}`, spaceLabel: '기타 실내', caption: '', description: '', ai: { ...p.ai, sendAllowed: true } });
  const base = (): Project => {
    const p = sampleProject({ approved: false });
    return { ...p, photos: p.photos.slice(0, 3).map((x, i) => ({ ...sendable(x), order: i, privacy: { ...x.privacy, status: 'CLEARED' as const, checked: { faces: true, mail: true, vehiclePlate: true, doorLock: true } } })) };
  };
  const draftOf = (p: Project, i: number, over: Partial<Parameters<typeof makeDraft>[0]> = {}, allowedFacts: string[] = []) =>
    makeDraft({ caption: '욕실 세면대와 거울', description: '욕실에 세면대가 있습니다.', needsReview: false, reviewReason: null, spaceLabel: '욕실', noteFactsUsed: [], ...over }, { provider: 'openai', model: 'm', imageVersion: imageVersionOf(p.photos[i]), now: new Date('2026-12-30T00:00:00Z'), allowedFacts });
  const withDrafts = (p: Project, drafts: (ReturnType<typeof draftOf> | undefined)[]): Project => ({ ...p, photos: p.photos.map((x, i) => (drafts[i] ? { ...x, ai: { ...x.ai, draft: drafts[i] } } : x)) });

  it('일괄 분석 대상: 라벨이 정해지지 않은 사진은 자막이 있어도 포함하고, 초안이 있거나 라벨·자막이 다 있는 사진은 제외한다', () => {
    const p = base();
    const photos = [
      { ...p.photos[0], caption: '직접 쓴 자막', spaceLabel: '거실' as const }, // 제외
      { ...p.photos[1], caption: '자막만 있음' }, // 라벨 미정 → 포함
      { ...p.photos[2] }, // 아무것도 없음 → 포함
    ];
    expect(selectBatchTargets(photos).ids).toEqual([photos[1].photoId, photos[2].photoId]);
  });

  it('AI 라벨은 사용자가 정한 라벨을 덮어쓰지 않고, 적용 전에는 사진의 라벨을 바꾸지 않는다', () => {
    const p = withDrafts(base(), [draftOf(base(), 0), undefined, undefined]);
    expect(p.photos[0].spaceLabel).toBe('기타 실내'); // 초안만으로는 그대로
    expect(applyDraftLabel(p, p.photos[0].photoId).project.photos[0].spaceLabel).toBe('욕실');
    const manual = { ...p, photos: p.photos.map((x, i) => (i === 0 ? { ...x, spaceLabel: '거실' as const } : x)) };
    expect(applyDraftLabel(manual, manual.photos[0].photoId).error).toBe('EXISTING_LABEL');
    expect(applyDraftLabel(manual, manual.photos[0].photoId, { overwriteExisting: true }).project.photos[0].spaceLabel).toBe('욕실');
  });

  it('일괄 적용: 라벨·자막을 채우되 직접 쓴 자막과 확인 필요 초안은 건드리지 않는다', () => {
    const b = base();
    const p0 = withDrafts({ ...b, photos: b.photos.map((x, i) => (i === 1 ? { ...x, caption: '직접 쓴 자막' } : x)) }, [
      draftOf(b, 0), // 적용
      draftOf(b, 1, { caption: 'AI 자막입니다', spaceLabel: '침실' }), // 라벨만 (자막은 직접 쓴 것 보존)
      draftOf(b, 2, { needsReview: true, reviewReason: '불확실', spaceLabel: '주방' }), // 라벨만, 자막 보류
    ]);
    const { project, summary } = applyAllDrafts(p0);
    expect(project.photos.map((x) => x.spaceLabel)).toEqual(['욕실', '침실', '주방']);
    expect(project.photos.map((x) => x.caption)).toEqual(['욕실 세면대와 거울', '직접 쓴 자막', '']);
    expect(summary).toMatchObject({ labels: 3, captions: 1, needsReview: 1, existing: 1 });
  });

  it('확인 필요 초안은 사용자가 명시적으로 포함할 때만 일괄 적용에 들어간다', () => {
    const b = base();
    const p0 = withDrafts(b, [undefined, undefined, draftOf(b, 2, { needsReview: true, reviewReason: '불확실', spaceLabel: '주방' })]);
    expect(applyAllDrafts(p0).project.photos[2].caption).toBe('');
    const forced = applyAllDrafts(p0, { includeNeedsReview: true });
    expect(forced.project.photos[2]).toMatchObject({ caption: '욕실 세면대와 거울', spaceLabel: '주방' });
    expect(forced.summary).toMatchObject({ captions: 1, needsReview: 0 });
  });

  it('메모에서 가져온 사실이 쓰이면 확인 필요로 바꾸고, 제공하지 않은 문장은 버린다', () => {
    const b = base();
    const d = draftOf(b, 0, { noteFactsUsed: ['욕실 3개', '모델이 지어낸 문장'] }, ['욕실 3개', '방 4개']);
    expect(d.noteFactsUsed).toEqual(['욕실 3개']);
    expect(d.needsReview).toBe(true);
    expect(d.reviewReason).toContain('메모');
    expect(draftOf(b, 0, { noteFactsUsed: [] }, ['욕실 3개']).needsReview).toBe(false);
  });
});
