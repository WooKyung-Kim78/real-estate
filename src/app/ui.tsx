import React from 'react';
import type { Issue } from '../lib/validate';
import { Alert, AlertDescription, AlertTitle } from './components/ui/alert';
import { Badge } from './components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './components/ui/card';
import { Checkbox } from './components/ui/checkbox';
import { Input } from './components/ui/input';
import { Select as SelectRoot, SelectContent, SelectItem, SelectTrigger, SelectValue } from './components/ui/select';
import { cn } from './lib/utils';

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
  <label className={cn('flex min-w-0 flex-col gap-1.5 text-sm', wide && 'col-span-full')}>
    <span className="leading-snug font-medium">{label}</span>
    {children}
    {hint ? <span className="text-xs text-muted-foreground">{hint}</span> : null}
  </label>
);

export const Text: React.FC<BindProps & { value: string | undefined; onChange: (v: string) => void; placeholder?: string }> = ({ value, onChange, placeholder, ...f }) => (
  <Field {...f}>
    <Input value={value ?? ''} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
  </Field>
);

/** 비어 있으면 undefined (0 으로 바꾸지 않는다) */
export const Num: React.FC<BindProps & { value: number | undefined; onChange: (v: number | undefined) => void; step?: number }> = ({ value, onChange, step, ...f }) => (
  <Field {...f}>
    <Input type="number" inputMode="decimal" step={step} value={value ?? ''} onChange={(e) => onChange(e.target.value === '' ? undefined : Number(e.target.value))} />
  </Field>
);

export const Check: React.FC<{ label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }> = ({ label, checked, onChange, disabled }) => (
  <label className={cn('flex items-start gap-2 text-sm leading-snug', disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer')}>
    <Checkbox className="mt-0.5" checked={checked} disabled={disabled} onCheckedChange={(c) => onChange(c === true)} />
    <span>{label}</span>
  </label>
);

// Radix Select 는 빈 문자열 값을 허용하지 않으므로 ‘선택 안 함’ 항목은 대체 값으로 바꿔 쓴다
const EMPTY = '__empty__';

export function Select<T extends string>({ value, options, onChange, ...f }: BindProps & { value: T | undefined; options: [T | '', string][]; onChange: (v: T | undefined) => void }) {
  return (
    <Field {...f}>
      <SelectRoot value={value || EMPTY} onValueChange={(v) => onChange((v === EMPTY ? undefined : v) as T | undefined)}>
        <SelectTrigger className="w-full" aria-label={f.label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map(([v, l]) => (
            <SelectItem key={v || EMPTY} value={v || EMPTY}>
              {l}
            </SelectItem>
          ))}
        </SelectContent>
      </SelectRoot>
    </Field>
  );
}

export const IssueList: React.FC<{ title: string; issues: Issue[]; kind: 'error' | 'warn' }> = ({ title, issues, kind }) =>
  issues.length ? (
    <Alert variant={kind === 'error' ? 'destructive' : 'warning'} className="my-3">
      <AlertTitle>
        {title} ({issues.length})
      </AlertTitle>
      <AlertDescription>
        <ul className="flex flex-col gap-1.5 text-left">
          {issues.map((i, k) => (
            <li key={k} className={cn('leading-relaxed', kind === 'error' && 'whitespace-pre-wrap')}>
              <code>{i.code}</code> {i.message} {i.manualReview ? <Badge variant="warning">수동 검토 필요</Badge> : null}
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  ) : null;

export const Section: React.FC<{ title: string; children: React.ReactNode; note?: string }> = ({ title, children, note }) => (
  <Card className="my-4">
    <CardHeader>
      <CardTitle>{title}</CardTitle>
      {note ? <CardDescription>{note}</CardDescription> : null}
    </CardHeader>
    <CardContent>{children}</CardContent>
  </Card>
);
