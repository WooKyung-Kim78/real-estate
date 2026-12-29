import React from 'react';
import type { Issue } from '../lib/validate';

/** 경로 기반 불변 갱신. 예: setIn(project, 'listing.floor.currentFloor', 12) */
export function setIn<T>(obj: T, path: string, value: unknown): T {
  const keys = path.split('.');
  const rec = (o: any, i: number): any => {
    const k = keys[i];
    const copy = Array.isArray(o) ? [...o] : { ...(o ?? {}) };
    copy[k] = i === keys.length - 1 ? value : rec(o?.[k], i + 1);
    return copy;
  };
  return rec(obj, 0);
}

export const getIn = (obj: any, path: string): any => path.split('.').reduce((o, k) => o?.[k], obj);

interface BindProps {
  label: string;
  hint?: string;
  wide?: boolean;
}

export const Field: React.FC<BindProps & { children: React.ReactNode }> = ({ label, hint, wide, children }) => (
  <label className={`field${wide ? ' wide' : ''}`}>
    <span className="lbl">{label}</span>
    {children}
    {hint ? <span className="hint">{hint}</span> : null}
  </label>
);

export const Text: React.FC<BindProps & { value: string | undefined; onChange: (v: string) => void; placeholder?: string }> = ({ value, onChange, placeholder, ...f }) => (
  <Field {...f}>
    <input value={value ?? ''} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
  </Field>
);

/** 비어 있으면 undefined (0 으로 바꾸지 않는다) */
export const Num: React.FC<BindProps & { value: number | undefined; onChange: (v: number | undefined) => void; step?: number }> = ({ value, onChange, step, ...f }) => (
  <Field {...f}>
    <input type="number" step={step} value={value ?? ''} onChange={(e) => onChange(e.target.value === '' ? undefined : Number(e.target.value))} />
  </Field>
);

export const Check: React.FC<{ label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }> = ({ label, checked, onChange, disabled }) => (
  <label className="check">
    <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} /> {label}
  </label>
);

export function Select<T extends string>({ value, options, onChange, ...f }: BindProps & { value: T | undefined; options: [T | '', string][]; onChange: (v: T | undefined) => void }) {
  return (
    <Field {...f}>
      <select value={value ?? ''} onChange={(e) => onChange((e.target.value || undefined) as T | undefined)}>
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </Field>
  );
}

export const IssueList: React.FC<{ title: string; issues: Issue[]; kind: 'error' | 'warn' }> = ({ title, issues, kind }) =>
  issues.length ? (
    <div className={`issues ${kind}`}>
      <h4>
        {title} ({issues.length})
      </h4>
      <ul>
        {issues.map((i, k) => (
          <li key={k}>
            <code>{i.code}</code> {i.message} {i.manualReview ? <span className="badge">수동 검토 필요</span> : null}
          </li>
        ))}
      </ul>
    </div>
  ) : null;

export const Section: React.FC<{ title: string; children: React.ReactNode; note?: string }> = ({ title, children, note }) => (
  <section className="card">
    <h3>{title}</h3>
    {note ? <p className="note">{note}</p> : null}
    {children}
  </section>
);
