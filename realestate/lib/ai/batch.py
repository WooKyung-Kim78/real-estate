"""일괄 실행: 동시 요청 수를 제한하고(기본 2), 실패한 항목만 다시 시도할 수 있게 항목별 상태를 돌려준다."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Literal, NamedTuple

BatchStatus = Literal["pending", "running", "done", "failed"]


@dataclass
class BatchItem:
    id: str
    status: BatchStatus
    error: str | None = None


class _BatchDefaults(NamedTuple):
    concurrency: int = 2
    max: int = 10


BATCH_DEFAULTS = _BatchDefaults()


async def run_batch(
    ids: list[str],
    worker: Callable[[str], Awaitable[None]],
    *,
    concurrency: int = BATCH_DEFAULTS.concurrency,
    max_items: int = BATCH_DEFAULTS.max,
    on_update: Callable[[list[BatchItem]], None] | None = None,
) -> list[BatchItem]:
    items = [BatchItem(id=i, status="pending") for i in ids[:max_items]]

    def emit() -> None:
        if on_update:
            on_update([replace(i) for i in items])

    next_index = 0

    async def lane() -> None:
        nonlocal next_index
        while next_index < len(items):
            item = items[next_index]
            next_index += 1
            item.status = "running"
            emit()
            try:
                await worker(item.id)
                item.status = "done"
            except Exception as e:  # noqa: BLE001
                item.status = "failed"
                item.error = str(e)
            emit()

    await asyncio.gather(*(lane() for _ in range(max(1, min(concurrency, len(items))))))
    return items


def failed_ids(items: list[BatchItem]) -> list[str]:
    return [i.id for i in items if i.status == "failed"]
