"""
UC02 Sem07 — Núcleo genérico de fila e worker assíncrono (`asyncio.Queue`).

Nota de arquitetura (persistência):
- Esta fila vive em memória (`asyncio.Queue`); se o processo for encerrado antes
  de `queue.join()`, os jobs pendentes são perdidos. Para durabilidade entre
  reinícios, o consumidor deve persistir o status no PostgreSQL (ou usar broker
  externo nas etapas seguintes).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

logger = logging.getLogger("workers.core")

JobStatus = Literal["completed", "failed"]


@dataclass(slots=True)
class JobSpec:
    """Especificação de um item enfileirado para processamento assíncrono."""

    job_id: str
    payload: Any


@dataclass(slots=True)
class JobResult:
    """Resultado estruturado de execução de um job individual."""

    job_id: str
    status: JobStatus
    output: Any = None
    error: str | None = None
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


async def run_jobs(
    jobs: Iterable[JobSpec],
    handler: Callable[[JobSpec], Awaitable[Any]],
    *,
    concurrency: int = 2,
    step_delay: float = 0.0,
) -> list[JobResult]:
    """
    Processa uma coleção de `JobSpec` usando `asyncio.Queue` e `concurrency` workers.

    Boas práticas contra bugs clássicos de concorrência:
    1. `queue.task_done()` fica no bloco `finally` (evita deadlock em `queue.join()`).
    2. `asyncio.CancelledError` é relançado explicitamente (nunca engolido).
    3. Exceções de negócio/validação viram `JobResult(status="failed")` sem derrubar o worker.
    """
    if concurrency < 1:
        raise ValueError("concurrency deve ser >= 1")

    queue: asyncio.Queue[JobSpec] = asyncio.Queue()
    job_list = list(jobs)
    if not job_list:
        return []

    for job in job_list:
        await queue.put(job)

    num_workers = min(concurrency, len(job_list))
    results: list[JobResult] = []
    results_lock = asyncio.Lock()

    async def _worker(worker_idx: int) -> None:
        while True:
            item = await queue.get()
            try:
                inicio = time.perf_counter()
                logger.info(
                    "job_started worker=%s job_id=%s",
                    worker_idx,
                    item.job_id,
                )
                if step_delay > 0:
                    await asyncio.sleep(step_delay)

                try:
                    out = await handler(item)
                    dur_ms = round((time.perf_counter() - inicio) * 1000, 2)
                    res = JobResult(
                        job_id=item.job_id,
                        status="completed",
                        output=out,
                        duration_ms=dur_ms,
                    )
                    logger.info(
                        "job_completed worker=%s job_id=%s duration_ms=%.2f",
                        worker_idx,
                        item.job_id,
                        dur_ms,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    dur_ms = round((time.perf_counter() - inicio) * 1000, 2)
                    res = JobResult(
                        job_id=item.job_id,
                        status="failed",
                        error=f"{type(exc).__name__}: {exc}",
                        duration_ms=dur_ms,
                    )
                    logger.warning(
                        "job_failed worker=%s job_id=%s duration_ms=%.2f error=%s",
                        worker_idx,
                        item.job_id,
                        dur_ms,
                        res.error,
                    )

                async with results_lock:
                    results.append(res)
            finally:
                queue.task_done()

    worker_tasks = [asyncio.create_task(_worker(i + 1)) for i in range(num_workers)]
    join_task = asyncio.create_task(queue.join())
    all_tasks: set[asyncio.Task[Any]] = {*worker_tasks, join_task}

    try:
        done, pending = await asyncio.wait(
            all_tasks,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in done:
            if task in worker_tasks:
                for p in pending:
                    p.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                await task  # Propaga CancelledError ou erro inesperado do worker
    finally:
        for task in worker_tasks:
            if not task.done():
                task.cancel()
        if not join_task.done():
            join_task.cancel()
        await asyncio.gather(*worker_tasks, join_task, return_exceptions=True)

    ordem = {j.job_id: idx for idx, j in enumerate(job_list)}
    results.sort(key=lambda r: ordem.get(r.job_id, 0))
    return results
