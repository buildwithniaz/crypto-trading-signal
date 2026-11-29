"""Retries, shared rate-limit cooldowns, and a hard stop when access is blocked."""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import ccxt

from signalbot.config import RetryConfig

log = logging.getLogger(__name__)

# 403 and 451: access refused. 418: Binance IP ban. We stop and never work around these.
BLOCKED_STATUSES = frozenset({403, 418, 451})


class TransientError(Exception):
    """A temporary failure that is worth retrying."""


class RateLimited(TransientError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class AccessBlocked(Exception):
    """The server refused access. No more requests go to it in this run."""


def parse_retry_after(headers: Mapping[str, str] | None) -> float | None:
    """Retry-After in seconds. Supports both the number and the date form."""
    value = next((v for k, v in (headers or {}).items() if k.lower() == "retry-after"), None)
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def raise_for_limit(source: str, status: int, headers: Mapping[str, str] | None) -> None:
    """Turn rate-limit and refused-access statuses into the right error."""
    if status in BLOCKED_STATUSES:
        raise AccessBlocked(f"{source} refused access with HTTP {status}")
    if status == 429:
        raise RateLimited(f"{source} rate limit (HTTP 429)", parse_retry_after(headers))


class Retrier:
    """One per server, shared by all its requests, so a cooldown pauses them all."""

    def __init__(
        self,
        name: str,
        config: RetryConfig,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.retries = 0
        self._config = config
        self._sleep = sleep
        self._clock = clock
        self._resume_at = 0.0
        self._blocked: str | None = None

    @property
    def blocked(self) -> str | None:
        """Why access was refused, or None if it wasn't."""
        return self._blocked

    async def run[T](self, label: str, call: Callable[[], Awaitable[T]]) -> T:
        for attempt in range(1, self._config.max_attempts + 1):
            await self._wait_until_allowed()
            try:
                return await call()
            except AccessBlocked as error:
                self._blocked = str(error)
                log.error("%s: access blocked, stopping all requests: %s", self.name, error)
                raise
            except (TransientError, ccxt.OperationFailed) as error:
                if attempt == self._config.max_attempts:
                    log.error("%s %s failed after %d attempts: %s", self.name, label, attempt, error)
                    raise
                delay = self._delay(attempt, error)
                self.retries += 1
                log.warning(
                    "%s %s attempt %d failed, retrying in %.1fs: %s: %s",
                    self.name, label, attempt, delay, type(error).__name__, error,
                )
            await self._sleep(delay)
        raise AssertionError("unreachable")

    async def _wait_until_allowed(self) -> None:
        while True:
            if self._blocked:
                raise AccessBlocked(self._blocked)
            wait = self._resume_at - self._clock()
            if wait <= 0:
                return
            await self._sleep(wait)

    def _delay(self, attempt: int, error: Exception) -> float:
        if isinstance(error, RateLimited | ccxt.RateLimitExceeded | ccxt.DDoSProtection):
            cooldown = getattr(error, "retry_after", None)
            if cooldown is None:
                cooldown = self._config.rate_limit_delay_seconds * attempt
            self._resume_at = max(self._resume_at, self._clock() + cooldown)
            return random.uniform(0, 1)  # the shared cooldown does the waiting
        ceiling = min(
            self._config.max_delay_seconds,
            self._config.base_delay_seconds * 2 ** (attempt - 1),
        )
        return random.uniform(ceiling / 2, ceiling)
