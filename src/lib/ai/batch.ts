/** 일괄 실행: 동시 요청 수를 제한하고(기본 2), 실패한 항목만 다시 시도할 수 있게 항목별 상태를 돌려준다. */

export type BatchStatus = 'pending' | 'running' | 'done' | 'failed';
export interface BatchItem {
  id: string;
  status: BatchStatus;
  error?: string;
}

export const BATCH_DEFAULTS = { concurrency: 2, max: 10 } as const;

export async function runBatch(
  ids: string[],
  worker: (id: string) => Promise<void>,
  opts: { concurrency?: number; max?: number; onUpdate?: (items: BatchItem[]) => void } = {},
): Promise<BatchItem[]> {
  const { concurrency = BATCH_DEFAULTS.concurrency, max = BATCH_DEFAULTS.max, onUpdate } = opts;
  const items: BatchItem[] = ids.slice(0, max).map((id) => ({ id, status: 'pending' }));
  const emit = () => onUpdate?.(items.map((i) => ({ ...i })));
  let next = 0;
  const lane = async () => {
    while (next < items.length) {
      const item = items[next++];
      item.status = 'running';
      emit();
      try {
        await worker(item.id);
        item.status = 'done';
      } catch (e) {
        item.status = 'failed';
        item.error = (e as Error).message;
      }
      emit();
    }
  };
  await Promise.all(Array.from({ length: Math.max(1, Math.min(concurrency, items.length)) }, lane));
  return items;
}

export const failedIds = (items: BatchItem[]): string[] => items.filter((i) => i.status === 'failed').map((i) => i.id);
