"""Run async work for many items without one failure stopping the others."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence


async def run_limited[T, R](
    items: Sequence[T], limit: int, work: Callable[[T], Awaitable[R]]
) -> list[tuple[T, R | Exception]]:
    """Return each item with its result, or with the exception it raised."""
    semaphore = asyncio.Semaphore(limit)

    async def one(item: T) -> tuple[T, R | Exception]:
        async with semaphore:
            try:
                return item, await work(item)
            except Exception as error:  # noqa: BLE001 - returned for the caller to handle
                return item, error

    return list(await asyncio.gather(*(one(item) for item in items)))
