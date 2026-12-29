import type { Listing } from './schema';

/** 자동 생성·사용자 입력 문구 검사. 우위·확정 표현, 중개보조원 표시, 미확인 사실 문구를 걸러낸다. */

export type ClaimKind = 'IMMEDIATE_MOVE_IN' | 'WALK_TIME' | 'OPTIONS';

export interface PhraseHit {
  code: 'SUPERIORITY_CLAIM' | 'ASSISTANT_INFO' | 'UNVERIFIED_CLAIM';
  match: string;
  claim?: ClaimKind;
}

const SUPERIORITY = /(주변\s*)?최저가|최저\s*가격|시세\s*(보다|대비|이하)\s*(많이\s*)?(저렴|싸|낮)|저렴한\s*(가격|매물)|급매(물)?(\s*확정)?|급처분?|초급|확정\s*(수익|급매)|저평가|무조건|반드시|100\s*%|역대급|최고의?\s*(가격|조건|매물)|전국\s*1위|가장\s*(싼|저렴)/g;
const ASSISTANT = /중개\s*보조원|보조원|실장|팀장|부장|상담\s*실장|직원\s*(연락|전화)/g;
const UNVERIFIED: { re: RegExp; claim: ClaimKind }[] = [
  { re: /즉시\s*입주|바로\s*입주|공실/g, claim: 'IMMEDIATE_MOVE_IN' },
  { re: /도보\s*\d+\s*분|역\s*도보|초?역세권|역\s*인접/g, claim: 'WALK_TIME' },
  { re: /풀\s*옵션|옵션\s*(포함|완비)|빌트인\s*가전/g, claim: 'OPTIONS' },
];

export function scanAdText(text: string, verified: Listing['verifiedClaims'] = []): PhraseHit[] {
  const hits: PhraseHit[] = [];
  for (const m of text.matchAll(SUPERIORITY)) hits.push({ code: 'SUPERIORITY_CLAIM', match: m[0] });
  for (const m of text.matchAll(ASSISTANT)) hits.push({ code: 'ASSISTANT_INFO', match: m[0] });
  for (const { re, claim } of UNVERIFIED)
    for (const m of text.matchAll(re)) if (!verified.includes(claim)) hits.push({ code: 'UNVERIFIED_CLAIM', match: m[0], claim });
  return hits;
}
