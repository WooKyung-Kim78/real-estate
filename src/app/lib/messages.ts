import { toast } from 'sonner';
import { ApiError } from '../api';

export const errorMessage = (e: unknown): string => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

/** 화면 전반의 안내 메시지를 토스트로 띄운다. 실패성 메시지는 오류 스타일로 표시한다. */
export const notify = (msg: string) => {
  if (!msg) return;
  if (/실패|오류|연결할 수 없|불가|형식/.test(msg)) toast.error(msg, { duration: 8000 });
  else toast(msg, { duration: 6000 });
};

export const formatDateTime = (iso?: string): string => {
  if (!iso) return '-';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('ko-KR', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
};

export const formatDate = (iso?: string): string => {
  if (!iso) return '-';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('ko-KR', { year: 'numeric', month: '2-digit', day: '2-digit' });
};
