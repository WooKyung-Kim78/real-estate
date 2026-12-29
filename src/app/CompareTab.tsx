import React, { useMemo, useState } from 'react';
import { parseAskingCsv } from '../lib/compare/asking';
import { subjectPriceText } from '../lib/compare/cards';
import { compareRows, rankSubjectAmongAsking, REASON_LABEL, type CompareResult, type GroupResult } from '../lib/compare/engine';
import { mergeImportedRows, parseMolitCsv, type ImportResult } from '../lib/compare/molit';
import { DEAL_LABEL, formatArea, formatManwon, todayKst } from '../lib/format';
import { parseAllowedExternalUrl, ALLOWED_LINK_HOSTS } from '../lib/links';
import type { CompareKind, ComparisonRow } from '../lib/schema';
import { Alert, AlertDescription, AlertTitle } from './components/ui/alert';
import { Button } from './components/ui/button';
import { Input } from './components/ui/input';
import { Select as UiSelect, SelectContent, SelectItem, SelectTrigger, SelectValue } from './components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './components/ui/table';
import { Tabs, TabsList, TabsTrigger } from './components/ui/tabs';
import { Check, Field, Num, Section, Text, getIn } from './ui';
import type { TabProps } from './ListingTab';

const rowAmount = (r: ComparisonRow) =>
  r.dealType === 'SALE' ? formatManwon(r.priceManwon) : r.dealType === 'JEONSE' ? `전세 ${formatManwon(r.depositManwon)}` : `보증금 ${formatManwon(r.depositManwon)} / 월 ${formatManwon(r.monthlyRentManwon)}`;

const RowTable: React.FC<{ rows: ComparisonRow[]; kind: CompareKind }> = ({ rows, kind }) => (
  <Table className="text-xs">
    <TableHeader>
      <TableRow>
        <TableHead>단지(소재지)</TableHead><TableHead>유형</TableHead><TableHead>전용</TableHead><TableHead>층</TableHead><TableHead>금액</TableHead>
        <TableHead>{kind === 'ASKING' ? '확인일' : '계약일'}</TableHead>{kind === 'REPORTED_TRANSACTION' ? <TableHead>취소</TableHead> : <TableHead>영상 권한</TableHead>}<TableHead>출처</TableHead>
      </TableRow>
    </TableHeader>
    <TableBody>
      {rows.map((r) => (
        <TableRow key={r.rowId}>
          <TableCell>{r.complex.name} <small>({r.complex.sigungu} {r.complex.legalDong} {r.complex.jibun})</small></TableCell>
          <TableCell>{DEAL_LABEL[r.dealType]}</TableCell>
          <TableCell>{formatArea(r.exclusiveAreaM2)}</TableCell>
          <TableCell>{r.floor ?? '-'}</TableCell>
          <TableCell>{rowAmount(r)}</TableCell>
          <TableCell>{kind === 'ASKING' ? r.verifiedAt : r.contractDate}</TableCell>
          {kind === 'REPORTED_TRANSACTION' ? <TableCell>{r.cancelled === 'NO' ? '아니오' : r.cancelled === 'YES' ? '취소' : '확인 불가'}</TableCell> : <TableCell>{r.usage.videoReuseAllowed ? '허용' : '미확인'}</TableCell>}
          <TableCell>{r.source.name}</TableCell>
        </TableRow>
      ))}
    </TableBody>
  </Table>
);

const Group: React.FC<{ title: string; g: GroupResult; kind: CompareKind }> = ({ title, g, kind }) => (
  <div className="group">
    <h4>{title}</h4>
    {g.insufficient ? (
      <p className="warn-text">비교 자료 부족 — 유효 표본 {g.comparable.length}건 (3건 미만이면 영상용 범위를 만들지 않고 기본 영상에서 카드를 생략합니다)</p>
    ) : (
      <p>
        <strong>
          유효 {g.summary!.n}건 · {g.summary!.minManwon === g.summary!.maxManwon ? formatManwon(g.summary!.minManwon) : `${formatManwon(g.summary!.minManwon)} ~ ${formatManwon(g.summary!.maxManwon)}`}
        </strong>{' '}
        <small>(중앙값 {formatManwon(g.summary!.medianManwon)}{g.summary!.depositManwon ? ` · 보증금 ${formatManwon(g.summary!.depositManwon)} 동일 거래의 월 차임` : ''})</small>
      </p>
    )}
    {g.summaryOmittedReason ? <p className="note">{g.summaryOmittedReason}</p> : null}
    {g.included.length ? <RowTable rows={g.included} kind={kind} /> : <p className="note">표본 없음</p>}
  </div>
);

export const CompareTab: React.FC<TabProps> = ({ project: p, update }) => {
  const [tab, setTab] = useState<CompareKind>('ASKING');
  const [msg, setMsg] = useState('');
  const [pending, setPending] = useState<{ result: ImportResult; kind: CompareKind } | null>(null);
  const [manual, setManual] = useState({ name: p.listing.location.complexName, area: p.listing.exclusiveAreaM2, floor: undefined as number | undefined, price: undefined as number | undefined, deposit: undefined as number | undefined, rent: undefined as number | undefined, source: '', verifiedAt: todayKst(), app: false, video: false, basis: '' });
  const c = p.comparison;
  const queryDate = c.queryDate ?? '';
  const results = useMemo(() => {
    if (!c.queryDate) return null;
    return {
      ASKING: compareRows('ASKING', p.listing, c.askingRows, c.queryDate, c.options),
      REPORTED_TRANSACTION: compareRows('REPORTED_TRANSACTION', p.listing, c.reportedRows, c.queryDate, c.options),
    } as Record<CompareKind, CompareResult>;
  }, [p.listing, c]);
  const res = results?.[tab];
  const link = parseAllowedExternalUrl(c.naverUrl);

  const readFile = async (file: File | undefined, kind: CompareKind) => {
    if (!file) return;
    const bytes = new Uint8Array(await file.arrayBuffer());
    const result = kind === 'ASKING' ? parseAskingCsv({ fileName: file.name, bytes }) : parseMolitCsv({ fileName: file.name, bytes, verifiedAt: queryDate || todayKst() });
    setPending({ result, kind });
    setMsg('');
  };
  const commit = () => {
    if (!pending) return;
    const key = pending.kind === 'ASKING' ? 'askingRows' : 'reportedRows';
    const merged = mergeImportedRows(c[key], pending.result);
    update(`comparison.${key}`, merged.rows);
    if (!c.queryDate) update('comparison.queryDate', todayKst());
    setMsg(merged.skipped ? '이미 가져온 파일이라 건너뛰었습니다.' : `${pending.result.rows.length}건을 가져왔습니다. 비교 자료가 바뀌었으므로 기존 승인은 무효가 됩니다.`);
    setPending(null);
  };
  const addManual = () => {
    const dt = p.listing.dealType;
    const row: ComparisonRow = {
      rowId: `manual-${Date.now()}`, kind: 'ASKING', dealType: dt,
      complex: { name: manual.name, sido: p.listing.location.sido, sigungu: p.listing.location.sigungu, legalDong: p.listing.location.legalDong, jibun: p.listing.location.jibun },
      exclusiveAreaM2: manual.area, floor: manual.floor,
      priceManwon: dt === 'SALE' ? manual.price : undefined,
      depositManwon: dt === 'SALE' ? undefined : manual.deposit,
      monthlyRentManwon: dt === 'MONTHLY_RENT' ? manual.rent : undefined,
      source: { name: manual.source, kind: 'MANUAL' }, verifiedAt: manual.verifiedAt, cancelled: 'UNKNOWN',
      usage: { appViewAllowed: manual.app, videoReuseAllowed: manual.video, basis: manual.basis },
    };
    update('comparison.askingRows', [...c.askingRows, row]);
  };

  const askingRank = results && tab === 'ASKING' ? rankSubjectAmongAsking(p.listing, results.ASKING) : null;
  return (
    <>
      <div className="my-4 rounded-lg bg-primary px-4 py-3 text-sm text-primary-foreground shadow-sm md:sticky md:top-[8.25rem] md:z-10">
        <strong>홍보 대상 매물</strong> {p.listing.location.complexName || '(단지명 없음)'} · {DEAL_LABEL[p.listing.dealType]} · 전용 {formatArea(p.listing.exclusiveAreaM2)} · {p.listing.floor.currentFloor ?? '-'}층 ·{' '}
        <strong>이 매물 호가 {subjectPriceText(p.listing)}</strong>
      </div>

      <Section title="비교 조건" note="±5㎡, 90일, 3건, 호가 확인일 7일은 법정 기준이 아니라 변경 가능한 앱 기본값입니다. 인근 단지는 명시적으로 넓힌 경우에만 포함되며 같은 단지와 섞이지 않고 별도 그룹으로 표시됩니다.">
        <div className="grid">
          <Text label="조회일(비교 기준일)" value={queryDate} placeholder="YYYY-MM-DD" onChange={(v) => update('comparison.queryDate', v || undefined)} />
          <Num label="전용면적 허용 범위 ±㎡" value={c.options.areaToleranceM2} onChange={(v) => update('comparison.options.areaToleranceM2', v ?? 5)} step={0.5} />
          <Num label="실거래 기간(일)" value={c.options.recentDays} onChange={(v) => update('comparison.options.recentDays', v ?? 90)} />
          <Num label="최소 유효 표본(건)" value={c.options.minSample} onChange={(v) => update('comparison.options.minSample', v ?? 3)} />
          <Num label="호가 확인일 허용(일)" value={c.options.askingMaxAgeDays} onChange={(v) => update('comparison.options.askingMaxAgeDays', v ?? 7)} />
        </div>
        <div className="row">
          <Check label="인근 단지까지 범위 넓히기" checked={c.options.nearby.enabled} onChange={(v) => update('comparison.options.nearby.enabled', v)} />
          {c.options.nearby.enabled && (
            <UiSelect value={c.options.nearby.scope} onValueChange={(v) => update('comparison.options.nearby.scope', v)}>
              <SelectTrigger aria-label="인근 단지 범위" className="w-56">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="SAME_LEGAL_DONG">같은 법정동의 다른 단지</SelectItem>
                <SelectItem value="LISTED_COMPLEXES">지정한 단지만</SelectItem>
              </SelectContent>
            </UiSelect>
          )}
        </div>
        {c.options.nearby.enabled && c.options.nearby.scope === 'LISTED_COMPLEXES' ? (
          <Text label="인근 단지명 (쉼표로 구분)" value={c.options.nearby.complexNames.join(', ')} onChange={(v) => update('comparison.options.nearby.complexNames', v.split(',').map((s) => s.trim()).filter(Boolean))} />
        ) : null}
        <h4>영상 카드 선택</h4>
        <div className="row">
          <Check label="‘최근 신고 실거래 참고’ 카드" checked={c.cardSelection.reported} onChange={(v) => update('comparison.cardSelection.reported', v)} />
          <Check label="‘현재 유사 매물 호가’ 카드 (영상 재사용 권한이 확인된 자료만)" checked={c.cardSelection.asking} onChange={(v) => update('comparison.cardSelection.asking', v)} />
          <Check label="인근 단지(별도 집계) 포함" checked={c.cardSelection.nearby} onChange={(v) => update('comparison.cardSelection.nearby', v)} disabled={!c.options.nearby.enabled} />
        </div>
      </Section>

      <Section title="네이버 부동산 원문 열기" note={`사용자가 입력한 링크를 새 탭에서 여는 기능만 제공합니다. 앱·서버가 해당 URL 을 조회·파싱하거나 화면·사진·설명문을 복제하지 않습니다. 허용 도메인: ${ALLOWED_LINK_HOSTS.join(', ')} (HTTPS)`}>
        <div className="row">
          <Input className="min-w-60 flex-1" aria-label="네이버 부동산 링크" placeholder="https://new.land.naver.com/..." value={c.naverUrl} onChange={(e) => update('comparison.naverUrl', e.target.value)} />
          <Button variant="outline" disabled={!link.ok} onClick={() => link.ok && window.open(link.url, '_blank', 'noopener,noreferrer')}>네이버 부동산 원문 열기</Button>
        </div>
        {c.naverUrl && !link.ok ? <p className="warn-text">{link.reason}</p> : null}
      </Section>

      <Tabs value={tab} onValueChange={(v) => setTab(v as CompareKind)} className="mt-6">
        <TabsList aria-label="비교 자료 종류">
          <TabsTrigger value="ASKING">현재 매물 호가</TabsTrigger>
          <TabsTrigger value="REPORTED_TRANSACTION">최근 신고 실거래</TabsTrigger>
        </TabsList>
      </Tabs>
      <p className="note">두 자료는 서로 다른 성격이므로 합산·평균·순위에 섞지 않습니다.</p>

      {tab === 'ASKING' ? (
        <Section title="호가 가져오기 (자체·제휴 데이터, 앱에서 사용 권한이 확인된 자료만)" note="네이버 부동산 등 외부 사이트 자료를 크롤링·복사해 넣지 마세요. CSV 열: 행ID, 거래유형, 단지명, 시도, 시군구, 법정동, 지번, 전용면적, 층, 매매가(만원), 보증금(만원), 월차임(만원), 출처, 출처구분, 확인일, 앱조회허용, 영상재사용허용, 권한근거, 매물참조ID">
          <Input type="file" accept=".csv,text/csv" aria-label="호가 CSV 파일" onChange={(e) => readFile(e.target.files?.[0], 'ASKING')} />
          <details className="mt-3 rounded-md border p-3">
            <summary>수동 입력</summary>
            <div className="grid">
              <Text label="단지명" value={manual.name} onChange={(v) => setManual({ ...manual, name: v })} />
              <Num label="전용면적(㎡)" value={manual.area} onChange={(v) => setManual({ ...manual, area: v })} step={0.01} />
              <Num label="층" value={manual.floor} onChange={(v) => setManual({ ...manual, floor: v })} />
              {p.listing.dealType === 'SALE' && <Num label="매매가(만원)" value={manual.price} onChange={(v) => setManual({ ...manual, price: v })} />}
              {p.listing.dealType !== 'SALE' && <Num label="보증금(만원)" value={manual.deposit} onChange={(v) => setManual({ ...manual, deposit: v })} />}
              {p.listing.dealType === 'MONTHLY_RENT' && <Num label="월 차임(만원)" value={manual.rent} onChange={(v) => setManual({ ...manual, rent: v })} />}
              <Text label="출처" value={manual.source} onChange={(v) => setManual({ ...manual, source: v })} />
              <Text label="확인일" value={manual.verifiedAt} onChange={(v) => setManual({ ...manual, verifiedAt: v })} />
              <Text label="권한 근거" value={manual.basis} onChange={(v) => setManual({ ...manual, basis: v })} wide />
            </div>
            <div className="row">
              <Check label="앱 조회 허용" checked={manual.app} onChange={(v) => setManual({ ...manual, app: v })} />
              <Check label="영상 재사용 허용" checked={manual.video} onChange={(v) => setManual({ ...manual, video: v })} />
              <Button variant="outline" onClick={addManual}>호가 행 추가</Button>
            </div>
          </details>
        </Section>
      ) : (
        <Section title="신고 실거래 가져오기 (국토교통부 실거래가 공개시스템 CSV)" note="국토교통부 실거래가 공개시스템에서 내려받은 아파트 매매 또는 전월세 CSV 를 선택하세요. API 키는 필요하지 않습니다. 읽을 수 없는 행은 사유와 함께 표시되며 누락 값은 0원으로 바꾸지 않습니다.">
          <Input type="file" accept=".csv,text/csv" aria-label="실거래 CSV 파일" onChange={(e) => readFile(e.target.files?.[0], 'REPORTED_TRANSACTION')} />
        </Section>
      )}

      {pending && pending.kind === tab ? (
        <Section title={`가져오기 미리보기 (${pending.result.encoding})`}>
          {pending.result.fileErrors.map((e) => <p key={e} className="warn-text">파일 오류: {e}</p>)}
          <p>
            읽은 행 {pending.result.rows.length}건 · 읽을 수 없는 행 {pending.result.errors.length}건
          </p>
          {pending.result.errors.length ? (
            <Table className="text-xs">
              <TableHeader><TableRow><TableHead>줄</TableHead><TableHead>사유</TableHead><TableHead>원본</TableHead></TableRow></TableHeader>
              <TableBody>{pending.result.errors.map((e) => <TableRow key={e.lineNumber}><TableCell>{e.lineNumber}</TableCell><TableCell>{e.reason}</TableCell><TableCell><small>{e.raw}</small></TableCell></TableRow>)}</TableBody>
            </Table>
          ) : null}
          <div className="row">
            <Button onClick={commit} disabled={!!pending.result.fileErrors.length || !pending.result.rows.length}>{pending.result.rows.length}건 가져오기</Button>
            <Button variant="outline" onClick={() => setPending(null)}>취소</Button>
          </div>
        </Section>
      ) : null}
      {msg ? <p className="note">{msg}</p> : null}

      {!res ? (
        <p className="warn-text">조회일을 입력하면 비교 결과가 계산됩니다.</p>
      ) : (
        <Section title={tab === 'ASKING' ? '현재 매물 호가 비교 결과' : '최근 신고 실거래 비교 결과'} note={`조회일 ${res.queryDate} · 총 ${tab === 'ASKING' ? c.askingRows.length : c.reportedRows.length}건 중 유효 ${res.same.included.length + (res.nearby?.included.length ?? 0)}건`}>
          <Group title="같은 단지" g={res.same} kind={tab} />
          {res.nearby ? <Group title="인근 단지 (별도 집계 · 같은 단지와 섞지 않음)" g={res.nearby} kind={tab} /> : null}
          {askingRank ? <p className="note">참고(앱 화면 전용, 영상·설명란에는 쓰지 않음): 호가 표본 {askingRank.of}건 중 이 매물은 금액 오름차순 {askingRank.rank}번째입니다. 우열을 뜻하지 않습니다.</p> : null}
          {res.notes.map((n) => <p key={n} className="note">{n}</p>)}
          {res.review.length ? (
            <Alert variant="warning" className="my-3">
              <AlertTitle>검토 필요 {res.review.length}건 (자동 집계에서 제외됨)</AlertTitle>
              <AlertDescription>
                <ul className="list-disc pl-4">{res.review.map((v) => <li key={v.row.rowId}>{v.row.complex.name} · {formatArea(v.row.exclusiveAreaM2)} · {v.row.floor ?? '-'}층 · {rowAmount(v.row)} — {REASON_LABEL[v.reason]}: {v.detail}</li>)}</ul>
              </AlertDescription>
            </Alert>
          ) : null}
          <details className="my-3 rounded-md border p-3">
            <summary>제외된 행 {res.excluded.length}건</summary>
            <Table className="mt-2 text-xs">
              <TableHeader><TableRow><TableHead>단지</TableHead><TableHead>금액</TableHead><TableHead>사유</TableHead></TableRow></TableHeader>
              <TableBody>{res.excluded.map((v) => <TableRow key={v.row.rowId}><TableCell>{v.row.complex.name}</TableCell><TableCell>{rowAmount(v.row)}</TableCell><TableCell>{REASON_LABEL[v.reason]} <small>{v.detail}</small></TableCell></TableRow>)}</TableBody>
            </Table>
          </details>
          {(tab === 'ASKING' ? c.askingRows : c.reportedRows).length ? (
            <Button variant="destructive" onClick={() => update(tab === 'ASKING' ? 'comparison.askingRows' : 'comparison.reportedRows', [])}>이 탭 자료 모두 삭제</Button>
          ) : null}
        </Section>
      )}
    </>
  );
};

export { Field, getIn };
