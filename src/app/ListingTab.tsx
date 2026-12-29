import React from 'react';
import { DEAL_LABEL } from '../lib/format';
import type { Project } from '../lib/schema';
import { Textarea } from './components/ui/textarea';
import { Check, Num, Section, Select, Text, getIn, setIn } from './ui';

export interface TabProps {
  project: Project;
  update: (path: string, value: unknown) => void;
  replace: (p: Project) => void;
  /** 최신 상태를 기준으로 갱신한다 (비동기 응답 처리용). 승인 대상이 바뀌면 승인이 무효화된다. */
  mutate: (fn: (p: Project) => Project) => void;
}

const DIRS = ['동', '서', '남', '북', '북동', '북서', '남동', '남서'] as const;

export const ListingTab: React.FC<TabProps> = ({ project: p, update }) => {
  const l = p.listing;
  const t = (label: string, path: string, extra: { hint?: string; placeholder?: string; wide?: boolean } = {}) => (
    <Text label={label} value={getIn(p, path)} onChange={(v) => update(path, v)} {...extra} />
  );
  const n = (label: string, path: string, extra: { hint?: string; step?: number } = {}) => (
    <Num label={label} value={getIn(p, path)} onChange={(v) => update(path, v)} {...extra} />
  );
  const c = (label: string, path: string) => <Check label={label} checked={!!getIn(p, path)} onChange={(v) => update(path, v)} />;
  const mf = l.maintenanceFee;
  return (
    <>
      <Section title="지원 범위·기본" note="이번 버전은 개업공인중개사가 의뢰받은 아파트 매매·전세·월세만 지원합니다. 오피스텔·상가·토지·직거래는 미지원입니다.">
        <div className="grid">
          {t('매물 ID', 'listing.listingId')}
          <Select label="매물 유형" value={l.propertyType} onChange={(v) => update('listing.propertyType', v)} options={[['APARTMENT', '아파트'], ['OFFICETEL', '오피스텔 (미지원)'], ['COMMERCIAL', '상가 (미지원)'], ['LAND', '토지 (미지원)'], ['OTHER', '기타 (미지원)']]} />
          <Select label="거래 형태" value={l.dealType} onChange={(v) => update('listing.dealType', v)} options={Object.entries(DEAL_LABEL).map(([k, v]) => [k as never, v])} />
          <Select label="중개 형태" value={l.engagement} onChange={(v) => update('listing.engagement', v)} options={[['BROKER_COMMISSION', '개업공인중개사 의뢰'], ['DIRECT_DEAL', '직거래 (미지원)']]} />
        </div>
        <div className="row">
          {c('테스트용 가상 데이터 (승인과 무관하게 게시 금지)', 'listing.isTestData')}
          {c('중개의뢰 확인', 'listing.brokerageRequest.confirmed')}
        </div>
        <div className="grid">
          {t('중개의뢰일', 'listing.brokerageRequest.requestedAt', { placeholder: 'YYYY-MM-DD' })}
          {t('중개의뢰 확인 메모', 'listing.brokerageRequest.evidenceNote', { wide: true })}
          <Select label="거래 가능 상태" value={l.status} onChange={(v) => update('listing.status', v)} options={[['UNKNOWN', '미확인'], ['AVAILABLE', '거래 가능'], ['CONTRACT_COMPLETED', '계약 완료'], ['REQUEST_WITHDRAWN', '의뢰 철회']]} />
          {t('상태 확인일', 'listing.statusCheckedAt', { placeholder: 'YYYY-MM-DD' })}
        </div>
      </Section>

      <Section title="소재지·면적·가격 (금액은 만원 단위, 비우면 ‘미입력’)">
        <div className="grid">
          {t('시·도', 'listing.location.sido')}
          {t('시·군·구', 'listing.location.sigungu')}
          {t('법정동', 'listing.location.legalDong')}
          {t('지번', 'listing.location.jibun', { placeholder: '123-4' })}
          {t('단지명', 'listing.location.complexName')}
          {t('건물의 동', 'listing.location.buildingDong', { placeholder: '101동' })}
          {n('전용면적(㎡)', 'listing.exclusiveAreaM2', { step: 0.01 })}
        </div>
        <div className="row">{c('소재지 표기 예외 적용(지번·동 생략)', 'listing.location.exception.applied')}</div>
        {l.location.exception.applied ? <div className="grid">{t('예외 적용 사유', 'listing.location.exception.reason', { wide: true })}</div> : null}
        <div className="grid">
          {l.dealType === 'SALE' && n('매매가(만원)', 'listing.salePriceManwon')}
          {l.dealType === 'JEONSE' && n('전세보증금(만원)', 'listing.jeonseDepositManwon')}
          {l.dealType === 'MONTHLY_RENT' && n('월세 보증금(만원)', 'listing.monthlyDepositManwon')}
          {l.dealType === 'MONTHLY_RENT' && n('월 차임(만원)', 'listing.monthlyRentManwon')}
        </div>
      </Section>

      <Section title="층·입주·구조">
        <div className="grid">
          {n('해당 층', 'listing.floor.currentFloor', { hint: '지하는 음수' })}
          {n('총 층수', 'listing.floor.totalFloors')}
          {n('방 수', 'listing.rooms')}
          {n('욕실 수', 'listing.bathrooms')}
          {t('사용승인일', 'listing.useApprovalDate', { placeholder: 'YYYY-MM-DD' })}
        </div>
        <div className="row">{c('해당 층 표기 예외(저·중·고층으로 대체, 의뢰인 요청 등)', 'listing.floor.exception.applied')}</div>
        {l.floor.exception.applied ? (
          <div className="grid">
            <Select label="대체 표기" value={l.floor.band} onChange={(v) => update('listing.floor.band', v)} options={[['', '선택'], ['저층', '저층'], ['중층', '중층'], ['고층', '고층']]} />
            {t('예외 적용 사유', 'listing.floor.exception.reason', { wide: true })}
          </div>
        ) : null}
        <div className="grid">
          <Select label="입주가능일 구분" value={l.moveIn.type} onChange={(v) => update('listing.moveIn.type', v)} options={[['UNKNOWN', '미확인'], ['DATE', '날짜'], ['IMMEDIATE', '즉시입주(확인된 경우만)'], ['NEGOTIABLE_PERIOD', '협의 가능 초·중·하순']]} />
          {l.moveIn.type === 'DATE' && t('입주가능일', 'listing.moveIn.date', { placeholder: 'YYYY-MM-DD' })}
          {l.moveIn.type === 'NEGOTIABLE_PERIOD' && t('월', 'listing.moveIn.periodMonth', { placeholder: 'YYYY-MM' })}
          {l.moveIn.type === 'NEGOTIABLE_PERIOD' && <Select label="순기" value={l.moveIn.period} onChange={(v) => update('listing.moveIn.period', v)} options={[['', '선택'], ['초순', '초순'], ['중순', '중순'], ['하순', '하순']]} />}
        </div>
        {l.moveIn.type === 'IMMEDIATE' ? <div className="row">{c('즉시 입주 가능함을 확인했습니다', 'listing.moveIn.immediateConfirmed')}</div> : null}
        <div className="grid">
          <Select label="방향" value={l.direction.value} onChange={(v) => update('listing.direction.value', v)} options={[['', '선택'], ...DIRS.map((d) => [d, d + '향'] as [string, string])] as never} />
          {t('방향 기준', 'listing.direction.basis', { placeholder: '거실' })}
          <Select label="주차" value={l.parking.status} onChange={(v) => update('listing.parking.status', v)} options={[['UNKNOWN', '미확인'], ['AVAILABLE', '가능'], ['NONE', '없음']]} />
          {l.parking.status === 'AVAILABLE' && n('주차대수', 'listing.parking.spaces')}
        </div>
        <div className="grid">
          <Select label="위반건축물" value={l.buildingRegistry.violationBuilding} onChange={(v) => update('listing.buildingRegistry.violationBuilding', v)} options={[['UNKNOWN', '미확인'], ['NO', '해당 없음'], ['YES', '위반건축물']]} />
          <Select label="미등기" value={l.buildingRegistry.unregistered} onChange={(v) => update('listing.buildingRegistry.unregistered', v)} options={[['UNKNOWN', '미확인'], ['NO', '등기됨'], ['YES', '미등기건물']]} />
        </div>
      </Section>

      <Section title="관리비 (미확인은 0원이 아니라 ‘확인 불가’)">
        <div className="grid">
          <Select label="관리비 상태" value={mf.status} onChange={(v) => update('listing.maintenanceFee.status', v)} options={[['UNKNOWN', '미확인'], ['CONFIRMED', '금액 확인'], ['NONE', '없음']]} />
          {mf.status === 'CONFIRMED' && n('월 관리비(원)', 'listing.maintenanceFee.monthlyKrw')}
        </div>
        {mf.status === 'CONFIRMED' ? (
          <>
            <div className="row">{c('정액 관리비(체크 해제 시 월평균액)', 'listing.maintenanceFee.isFixed')}</div>
            <p className="note">월 10만 원 이상 정액 관리비는 비목별 금액이 필요합니다. 한 줄에 “비목,금액” 형식으로 입력하세요.</p>
            <Textarea
              rows={5}
              aria-label="관리비 비목별 금액"
              value={mf.items.map((i) => `${i.name},${i.amountKrw}`).join('\n')}
              onChange={(e) =>
                update(
                  'listing.maintenanceFee.items',
                  e.target.value
                    .split('\n')
                    .map((s) => s.split(','))
                    .filter((a) => a[0]?.trim())
                    .map((a) => ({ name: a[0].trim(), amountKrw: Number((a[1] ?? '').replace(/\D/g, '')) })),
                )
              }
            />
            <div className="grid">{t('포함 비목 설명(월평균·10만 원 미만)', 'listing.maintenanceFee.includedItemsNote', { wide: true })}</div>
          </>
        ) : null}
        {mf.status !== 'NONE' ? (
          <>
            <div className="row">{c('비목별 금액/관리비 확인 불가 예외 적용', 'listing.maintenanceFee.itemsUnverifiable.applied')}</div>
            {mf.itemsUnverifiable.applied ? <div className="grid">{t('확인 불가 사유', 'listing.maintenanceFee.itemsUnverifiable.reason', { wide: true })}</div> : null}
          </>
        ) : null}
      </Section>

      <Section title="자막 문구 (선택)" note="우위·확정 표현(최저가·시세보다 저렴·급매 등), 중개보조원 표시, 확인되지 않은 즉시입주·도보시간·옵션 문구는 검증에서 차단됩니다. 한 줄에 하나.">
        <Textarea rows={3} aria-label="자막 문구" value={l.highlights.join('\n')} onChange={(e) => update('listing.highlights', e.target.value.split('\n').filter(Boolean))} />
      </Section>

      <Section title="중개사무소 프로필 (매물 데이터와 분리)" note="개업공인중개사 성명만 기록합니다. 중개보조원 정보는 입력·표시하지 않습니다.">
        <div className="grid">
          {t('중개사무소 명칭', 'office.name')}
          {t('소재지', 'office.address', { wide: true })}
          {t('전화번호', 'office.phone')}
          {t('등록번호', 'office.registrationNumber', { placeholder: '00000-0000-00000' })}
          {t('개업공인중개사 성명(법인은 대표자)', 'office.brokerName')}
        </div>
        <div className="row">{c('신고된 전화번호임을 확인했습니다', 'office.phoneReported')}</div>
      </Section>
    </>
  );
};

export { setIn };
