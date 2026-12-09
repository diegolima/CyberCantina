"""Non-cancelling SSE keepalive heartbeat wrapper for long-running streaming endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import AsyncIterator
from typing import Literal

DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS = 15.0

_QueueItem = (
    tuple[Literal["item"], str]
    | tuple[Literal["done"], None]
    | tuple[Literal["error"], BaseException]
)


async def _pump_sse_source(
    source: AsyncIterator[str],
    queue: asyncio.Queue[_QueueItem],
) -> None:
    """Drain ``source`` inside a single persistent Task/Context so ContextVars stay consistent."""
    try:
        async for packet in source:
            await queue.put(("item", packet))
        await queue.put(("done", None))
    except BaseException as exc:
        if isinstance(exc, asyncio.CancelledError):
            raise
        await queue.put(("error", exc))
    finally:
        aclose = getattr(source, "aclose", None)
        if callable(aclose):
            with contextlib.suppress(Exception):
                res = aclose()
                if inspect.isawaitable(res):
                    await res


async def stream_with_sse_keepalive(
    source: AsyncIterator[str],
    *,
    interval_seconds: float = DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS,
) -> AsyncIterator[str]:
    """Yield SSE packets from ``source``, emitting ``: keepalive`` comments during idle gaps."""
    queue: asyncio.Queue[_QueueItem] = asyncio.Queue(maxsize=1)
    producer = asyncio.create_task(_pump_sse_source(source, queue))
    pending_get: asyncio.Task[_QueueItem] | None = None
    try:
        while True:
            if pending_get is None:
                pending_get = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({pending_get}, timeout=interval_seconds)
            if not done:
                yield ": keepalive\n\n"
                continue
            kind, payload = pending_get.result()
            pending_get = None
            if kind == "item":
                assert isinstance(payload, str)
                yield payload
            elif kind == "done":
                break
            else:
                assert isinstance(payload, BaseException)
                raise payload
    finally:
        if pending_get is not None and not pending_get.done():
            pending_get.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pending_get
        if not producer.done():
            producer.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await producer
