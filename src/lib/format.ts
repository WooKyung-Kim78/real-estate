import type { DealType } from './schema';

export const DEAL_LABEL: Record<DealType, string> = { SALE: '매매', JEONSE: '전세', MONTHLY_RENT: '월세' };

/** 12억 5,000만원 형식. 값이 없으면 '확인 불가' (0원으로 표시하지 않음) */
export function formatManwon(v: number | undefined | null): string {
  if (v === undefined || v === null || !Number.isFinite(v)) return '확인 불가';
  const eok = Math.floor(v / 10000);
  const rest = v % 10000;
  const parts: string[] = [];
  if (eok > 0) parts.push(`${eok}억`);
  if (rest > 0) parts.push(`${rest.toLocaleString('ko-KR')}만원`);
  else if (eok > 0) return `${eok}억원`;
  return parts.join(' ') || '0만원';
}

export function formatKrw(v: number | undefined | null): string {
  if (v === undefined || v === null || !Number.isFinite(v)) return '확인 불가';
  return `${v.toLocaleString('ko-KR')}원`;
}

export function formatArea(v: number | undefined): string {
  if (v === undefined || !Number.isFinite(v)) return '확인 불가';
  return `${Number.isInteger(v) ? v : v.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')}㎡`;
}

export function formatDateKo(d: string | undefined): string {
  if (!d) return '확인 불가';
  const [y, m, day] = d.split('-');
  return `${y}년 ${Number(m)}월 ${Number(day)}일`;
}

export function isValidDate(d: string | undefined): boolean {
  if (!d || !/^\d{4}-\d{2}-\d{2}$/.test(d)) return false;
  const [y, m, day] = d.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, day));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === day;
}

export function daysBetween(from: string, to: string): number {
  const f = Date.parse(`${from}T00:00:00Z`);
  const t = Date.parse(`${to}T00:00:00Z`);
  return Math.round((t - f) / 86_400_000);
}

export function todayKst(now = new Date()): string {
  return new Date(now.getTime() + 9 * 3600_000).toISOString().slice(0, 10);
}
