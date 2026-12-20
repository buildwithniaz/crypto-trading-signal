"""A safe way to stop the bot and the collector from a script.

The Stop script creates a request file. Each program checks for it while it's
waiting, never in the middle of saving data or sending a message, then stops
cleanly. Windows can't send Ctrl+C to another program's window, so this is how
a script stops them without cutting anything off.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from signalbot.config import PROJECT_ROOT

Program = Literal["bot", "collector"]
FOLDER = PROJECT_ROOT / "logs"  # not in Git
CHECK_SECONDS = 2.0


class StopRequested(BaseException):
    """Not an Exception, so error handlers that keep a program running can't catch it."""


def request_file(program: Program, folder: Path = FOLDER) -> Path:
    return folder / f"stop-{program}.request"


def requested(program: Program, folder: Path = FOLDER) -> bool:
    return request_file(program, folder).exists()


def clear(program: Program, folder: Path = FOLDER) -> None:
    """When a program starts, an old request mustn't stop it at once."""
    request_file(program, folder).unlink(missing_ok=True)


def stoppable_sleep(
    program: Program,
    folder: Path = FOLDER,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[float], Awaitable[None]]:
    """A sleep that raises StopRequested within about 2 seconds of a request."""

    async def wait(seconds: float) -> None:
        end = clock() + seconds
        while True:
            if requested(program, folder):
                raise StopRequested(program)
            left = end - clock()
            if left <= 0:
                return
            await sleep(min(left, CHECK_SECONDS))

    return wait
