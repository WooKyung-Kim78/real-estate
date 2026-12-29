import React, { useCallback, useEffect, useRef, useState } from 'react';
import { invalidateApprovalIfChanged } from '../lib/approval';
import { parseProject, type Project } from '../lib/schema';
import { api } from './api';
import { ApprovalTab } from './ApprovalTab';
import { CompareTab } from './CompareTab';
import { ListingTab } from './ListingTab';
import { PhotosTab } from './PhotosTab';
import { PreviewTab } from './PreviewTab';
import { SettingsTab } from './SettingsTab';
import { setIn } from './ui';

const TABS = ['매물·사무소', '사진', '주변 매물 비교', '검증·승인·내보내기', '미리보기', '설정'] as const;

const EMPTY: Project = parseProject({
  listing: { listingId: 'new-listing', dealType: 'SALE', isTestData: true },
  office: {},
}).project!;

export const App: React.FC = () => {
  const [tab, setTab] = useState<(typeof TABS)[number]>('매물·사무소');
  const [project, setProject] = useState<Project>(EMPTY);
  const [projectId, setProjectId] = useState('draft');
  const [projects, setProjects] = useState<{ id: string }[]>([]);
  const [samples, setSamples] = useState<string[]>([]);
  const [msg, setMsg] = useState('');
  const [dirty, setDirty] = useState(false);
  const [jsonText, setJsonText] = useState('');
  const [showJson, setShowJson] = useState(false);

  const refresh = useCallback(() => {
    api.listProjects().then(setProjects).catch(() => setMsg('API 서버에 연결할 수 없습니다. npm run dev 로 실행했는지 확인하세요.'));
    api.listSamples().then(setSamples).catch(() => undefined);
  }, []);
  useEffect(refresh, [refresh]);

  // 가격·사진·거래 상태·비교 자료·조건이 바뀌면 기존 승인을 즉시 무효화한다
  const projectRef = useRef(project);
  const replace = useCallback((next: Project) => {
    const q = invalidateApprovalIfChanged(next);
    if (next.approval && !q.approval) setMsg('승인 이후 데이터가 변경되어 기존 승인이 무효화되었습니다. 다시 승인하세요.');
    projectRef.current = q;
    setProject(q);
    setDirty(true);
  }, []);
  projectRef.current = project;
  const update = useCallback((path: string, value: unknown) => replace(setIn(projectRef.current, path, value)), [replace]);
  const mutate = useCallback((fn: (p: Project) => Project) => replace(fn(projectRef.current)), [replace]);

  const save = useCallback(async (): Promise<Project | null> => {
    try {
      const r = await api.saveProject(projectId, project);
      const parsed = parseProject(r.project);
      if (parsed.project) setProject(parsed.project);
      setDirty(false);
      setMsg(`저장했습니다: data/projects/${projectId}.json${r.approvalInvalidated ? ' (승인 무효화됨)' : ''}`);
      refresh();
      return parsed.project ?? null;
    } catch (e) {
      setMsg(`저장 실패: ${(e as Error).message}`);
      return null;
    }
  }, [project, projectId, refresh]);

  const load = async (id: string) => {
    const parsed = parseProject(await api.loadProject(id));
    if (!parsed.project) return setMsg(`형식 오류: ${parsed.errors.join('; ')}`);
    setProject(parsed.project);
    setProjectId(id);
    setDirty(false);
    setMsg(`${id} 불러옴`);
  };
  const loadSample = async (name: string) => {
    const parsed = parseProject(await api.loadSample(name));
    if (!parsed.project) return setMsg(`형식 오류: ${parsed.errors.join('; ')}`);
    setProject(parsed.project);
    setProjectId(name.replace(/^project-/, 'sample-').replace(/\.json$/, ''));
    setDirty(true);
    setMsg('샘플(가상 테스트 데이터)을 불러왔습니다. 저장하면 data/projects 에 복사됩니다.');
  };
  const importJson = () => {
    try {
      const parsed = parseProject(JSON.parse(jsonText));
      if (!parsed.project) return setMsg(`JSON 형식 오류: ${parsed.errors.join('; ')}`);
      replace(parsed.project);
      setMsg('JSON 을 불러왔습니다.');
      setShowJson(false);
    } catch (e) {
      setMsg(`JSON 파싱 실패: ${(e as Error).message}`);
    }
  };

  const l = project.listing;
  const props = { project, update, replace, mutate };
  return (
    <div className="app">
      <header>
        <h1>아파트 매물 쇼츠 제작기 <small>로컬 전용 · 개업공인중개사 검토용</small></h1>
        <div className="row">
          <label>프로젝트 ID <input value={projectId} onChange={(e) => setProjectId(e.target.value.replace(/[^a-zA-Z0-9_-]/g, ''))} style={{ width: 160 }} /></label>
          <button onClick={save}>{dirty ? '저장 *' : '저장'}</button>
          <select value="" onChange={(e) => e.target.value && load(e.target.value)}>
            <option value="">저장된 프로젝트…</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.id}</option>)}
          </select>
          <select value="" onChange={(e) => e.target.value && loadSample(e.target.value)}>
            <option value="">샘플 불러오기…</option>
            {samples.map((s) => <option key={s}>{s}</option>)}
          </select>
          <button onClick={() => { setJsonText(JSON.stringify(project, null, 2)); setShowJson(!showJson); }}>JSON 입력/보기</button>
        </div>
        {l.isTestData ? <div className="banner">테스트용 가상 데이터입니다 — 승인과 무관하게 ‘테스트용 · 게시 금지’</div> : null}
        {l.status === 'CONTRACT_COMPLETED' || l.status === 'REQUEST_WITHDRAWN' ? (
          <div className="banner danger">{l.status === 'CONTRACT_COMPLETED' ? '계약 완료' : '의뢰 철회'} 매물입니다. 기존 게시물의 수정·삭제 여부를 확인하세요.</div>
        ) : null}
        {msg ? <div className="msg" onClick={() => setMsg('')}>{msg}</div> : null}
        {showJson ? (
          <div className="card">
            <textarea rows={14} value={jsonText} onChange={(e) => setJsonText(e.target.value)} />
            <div className="row"><button onClick={importJson}>이 JSON 적용</button><button onClick={() => setShowJson(false)}>닫기</button></div>
          </div>
        ) : null}
        <nav className="tabs">
          {TABS.map((t) => <button key={t} className={t === tab ? 'active' : ''} onClick={() => setTab(t)}>{t}</button>)}
        </nav>
      </header>
      <main>
        {tab === '매물·사무소' && <ListingTab {...props} />}
        {tab === '사진' && <PhotosTab {...props} projectId={projectId} setMsg={setMsg} save={save} />}
        {tab === '주변 매물 비교' && <CompareTab {...props} />}
        {tab === '검증·승인·내보내기' && <ApprovalTab {...props} projectId={projectId} save={save} />}
        {tab === '미리보기' && <PreviewTab {...props} />}
        {tab === '설정' && <SettingsTab />}
      </main>
      <footer>이 앱은 광고의 적법성이나 가격의 적정성을 보증하지 않습니다. 최종 책임은 담당 개업공인중개사에게 있습니다.</footer>
    </div>
  );
};
