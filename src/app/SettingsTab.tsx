import React, { useCallback, useEffect, useState } from 'react';
import { api, ApiError, type PublicAiSettings } from './api';
import { Check, Section } from './ui';

const ERROR_HELP: Record<string, string> = {
  AUTH: '인증 실패: API 키 값이 올바른지 확인하세요.',
  MODEL: '모델 오류: 모델 ID 를 확인하세요.',
  RATE_LIMIT: '사용량 제한: 잠시 후 다시 시도하거나 결제·사용량 한도를 확인하세요.',
  NETWORK: '네트워크 오류: 인터넷·방화벽을 확인하세요. 사내망이면 AI_PAC_URL(PAC 주소) 또는 AI_PROXY_URL 을 설정하고, 사내 인증서 오류(SELF_SIGNED_CERT_IN_CHAIN 등)이면 NODE_OPTIONS=--use-system-ca 를 설정한 뒤 서버를 다시 시작하세요.',
  TIMEOUT: '시간 초과: 잠시 후 다시 시도하세요.',
};

export const SettingsTab: React.FC = () => {
  const [s, setS] = useState<PublicAiSettings | null>(null);
  const [model, setModel] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  const apply = (next: PublicAiSettings) => {
    setS(next);
    setModel(next.model);
  };
  const load = useCallback(() => {
    api.getAiSettings().then(apply).catch((e) => setMsg(`설정을 불러오지 못했습니다: ${e.message}`));
  }, []);
  useEffect(load, [load]);

  const run = async (fn: () => Promise<PublicAiSettings>) => {
    setMsg('');
    try {
      apply(await fn());
    } catch (e) {
      setMsg((e as Error).message);
    }
  };

  const test = async () => {
    setBusy(true);
    setMsg('');
    try {
      await api.testAiConnection();
      load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  if (!s) return <p className="note">{msg || '불러오는 중…'}</p>;
  const c = s.connection;
  const cur = s.providers.find((p) => p.id === s.provider);
  const keyEnv = cur?.keyEnvName ?? 'OPENAI_API_KEY';
  return (
    <Section title="AI 사진 설명" note="사진별 영상 자막 초안을 AI가 작성합니다. 기본값은 꺼짐이며, 켜더라도 개인정보 검토를 마치고 외부 전송을 허용한 사진만 처리한 사본으로 전송됩니다. 미리보기와 MP4 렌더 과정에서는 AI 를 호출하지 않습니다.">
      <div className="row">
        <Check label="AI 사진 설명 사용" checked={s.enabled} onChange={(v) => run(() => api.putAiSettings({ enabled: v }))} />
      </div>
      <div className="grid">
        <label className="field">
          <span className="lbl">AI 공급자</span>
          <select value={s.provider} onChange={(e) => run(() => api.putAiSettings({ provider: e.target.value }))}>
            {s.providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field wide">
          <span className="lbl">모델 ID</span>
          <div className="row" style={{ margin: 0 }}>
            <input value={model} onChange={(e) => setModel(e.target.value)} style={{ flex: 1 }} />
            <button disabled={model.trim() === s.model} onClick={() => run(() => api.putAiSettings({ model }))}>모델 변경</button>
          </div>
          <span className="hint">모델을 바꾸면 기존 연결 테스트 상태가 초기화됩니다.</span>
        </label>
      </div>

      <h4>API 키</h4>
      <p>
        상태: <span className={`badge ${s.keyConfigured ? 'ok' : ''}`}>{s.keyConfigured ? '설정됨' : '미설정'}</span>
      </p>
      <p className="note">
        키는 이 PC 의 로컬 백엔드 환경 변수 <code>{keyEnv}</code> 에서만 읽습니다. 화면·브라우저·프로젝트 JSON·로그에는 저장되거나 표시되지 않고, 키를 읽어 오는 API 도 없습니다.
        PowerShell 에서 <code>$env:{keyEnv} = "..."</code> 로 설정한 뒤 같은 창에서 <code>npm run dev</code> 로 서버를 다시 시작하세요.
      </p>
      {cur ? (
        <p className="note">
          전송처: <code>{cur.destination}</code> · 네트워크 경로: <strong>{{ direct: '직접 연결', proxy: '고정 프록시(AI_PROXY_URL)', pac: 'PAC 프록시(AI_PAC_URL)' }[s.network]}</strong> · {cur.dataNotice}
        </p>
      ) : null}

      <h4>연결 테스트</h4>
      <p className="note">매물 사진이 아닌 개인정보 없는 테스트 이미지 1장(도형)으로 인증, 이미지 입력, 구조화된 응답까지 확인합니다.</p>
      <div className="row">
        <button disabled={busy || !s.enabled || !s.keyConfigured} onClick={test}>{busy ? '테스트 중…' : '연결 테스트'}</button>
        {!s.enabled ? <span className="note">AI 사용을 켜야 테스트할 수 있습니다.</span> : null}
        {s.enabled && !s.keyConfigured ? <span className="warn-text">선택한 공급자({cur?.label})의 API 키({keyEnv})가 설정되지 않았습니다.</span> : null}
      </div>
      {!s.keyConfigured && s.providers.some((p) => p.id !== s.provider && p.keyConfigured) ? (
        <p className="warn-text">
          다른 공급자({s.providers.filter((p) => p.id !== s.provider && p.keyConfigured).map((p) => p.label).join(', ')})의 키는 설정되어 있습니다. 위의 ‘AI 공급자’ 목록에서 선택하세요.
        </p>
      ) : null}
      {c.status === 'untested' ? <p className="note">연결 테스트 전입니다.</p> : null}
      {c.status === 'ok' ? <p className="ok-text">연결 성공 ({c.provider} · {c.model} · {c.testedAt})</p> : null}
      {c.status === 'failed' ? (
        <p className="warn-text">
          연결 실패 [{c.errorCode}]: {c.message} {c.errorCode && ERROR_HELP[c.errorCode] ? `— ${ERROR_HELP[c.errorCode]}` : ''}
        </p>
      ) : null}

      <h4>외부 전송 안내</h4>
      <p className="note">
        전송 확인 상태: {s.consentAcknowledged ? '확인함' : '아직 확인 전 — 처음 생성할 때 안내가 표시됩니다'}. 공급자를 바꾸면 다시 확인합니다.
      </p>
      {msg ? <p className="warn-text">{msg}</p> : null}
    </Section>
  );
};
