import * as React from 'react';
import { toast } from 'sonner';
import { Loader2Icon } from 'lucide-react';
import { api } from '../api';
import { PASSWORD_MIN_LENGTH, passwordProblem, type SessionUser } from '../../lib/app-types';
import { errorMessage } from '../lib/messages';
import { Alert, AlertDescription } from './ui/alert';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Label } from './ui/label';

/** 현재/새/확인 비밀번호 입력. Enter 로 제출한다. */
export const ChangePasswordForm: React.FC<{ onChanged: (user: SessionUser) => void; onCancel?: () => void; submitLabel?: string }> = ({ onChanged, onCancel, submitLabel = '비밀번호 변경' }) => {
  const [current, setCurrent] = React.useState('');
  const [next, setNext] = React.useState('');
  const [confirm, setConfirm] = React.useState('');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const problem = passwordProblem(next);
    if (!current) return setError('현재 비밀번호를 입력하세요');
    if (problem) return setError(problem);
    if (next !== confirm) return setError('새 비밀번호와 확인 입력이 다릅니다');
    if (next === current) return setError('새 비밀번호는 현재 비밀번호와 달라야 합니다');
    setBusy(true);
    setError('');
    try {
      const r = await api.changePassword(current, next);
      toast.success('비밀번호를 변경했습니다');
      setCurrent('');
      setNext('');
      setConfirm('');
      onChanged(r.user);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pw-current">현재 비밀번호</Label>
        <Input id="pw-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pw-new">새 비밀번호</Label>
        <Input id="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} aria-describedby="pw-rule" />
        <p id="pw-rule" className="text-xs text-muted-foreground">
          영문과 숫자를 모두 포함해 {PASSWORD_MIN_LENGTH}자 이상 입력하세요.
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pw-confirm">새 비밀번호 확인</Label>
        <Input id="pw-confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </div>
      {error ? (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      ) : null}
      <div className="flex justify-end gap-2">
        {onCancel ? (
          <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
            취소
          </Button>
        ) : null}
        <Button type="submit" disabled={busy}>
          {busy ? <Loader2Icon className="animate-spin" /> : null}
          {submitLabel}
        </Button>
      </div>
    </form>
  );
};
