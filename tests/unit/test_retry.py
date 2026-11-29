from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import ccxt
import pytest

from signalbot.config import RetryConfig
from signalbot.exchange.retry import (
    AccessBlocked,
    RateLimited,
    Retrier,
    parse_retry_after,
    raise_for_limit,
)

CONFIG = RetryConfig(
    max_attempts=5, base_delay_seconds=1, max_delay_seconds=60, rate_limit_delay_seconds=30
)


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


class Flaky:
    """Raises the given errors in order, then succeeds."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.calls = 0

    async def __call__(self) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


@pytest.fixture
def fake() -> FakeTime:
    return FakeTime()


@pytest.fixture
def retrier(fake: FakeTime) -> Retrier:
    return Retrier("test", CONFIG, sleep=fake.sleep, clock=fake.clock)


async def test_temporary_errors_are_retried(retrier: Retrier) -> None:
    call = Flaky(ccxt.RequestTimeout("x"), ccxt.ExchangeNotAvailable("x"))
    assert await retrier.run("x", call) == "ok"
    assert (call.calls, retrier.retries) == (3, 2)


async def test_gives_up_after_five_attempts(retrier: Retrier) -> None:
    call = Flaky(*[ccxt.NetworkError("x") for _ in range(9)])
    with pytest.raises(ccxt.NetworkError):
        await retrier.run("x", call)
    assert call.calls == 5


@pytest.mark.parametrize("error", [ccxt.BadRequest("x"), ccxt.BadSymbol("x"), ValueError("x")])
async def test_permanent_errors_are_not_retried(retrier: Retrier, error: Exception) -> None:
    call = Flaky(error)
    with pytest.raises(type(error)):
        await retrier.run("x", call)
    assert call.calls == 1


async def test_retry_after_pauses_other_requests_too(retrier: Retrier, fake: FakeTime) -> None:
    await retrier.run("first", Flaky(RateLimited("x", retry_after=120)))
    assert fake.now >= 120

    retrier._resume_at = fake.now + 50
    before = fake.now
    await retrier.run("other", Flaky())
    assert fake.now - before == 50


async def test_rate_limit_without_header_uses_long_cooldown(
    retrier: Retrier, fake: FakeTime
) -> None:
    await retrier.run("x", Flaky(ccxt.RateLimitExceeded("x")))
    assert fake.now >= 30


async def test_block_stops_every_later_request(retrier: Retrier) -> None:
    with pytest.raises(AccessBlocked):
        await retrier.run("x", Flaky(AccessBlocked("HTTP 418")))
    later = Flaky()
    with pytest.raises(AccessBlocked):
        await retrier.run("y", later)
    assert later.calls == 0


@pytest.mark.parametrize("status", [403, 418, 451])
def test_refused_access_is_a_block(status: int) -> None:
    with pytest.raises(AccessBlocked):
        raise_for_limit("x", status, {})


def test_429_is_a_rate_limit_not_a_block() -> None:
    with pytest.raises(RateLimited) as caught:
        raise_for_limit("x", 429, {"Retry-After": "7"})
    assert caught.value.retry_after == 7
    raise_for_limit("x", 200, {})  # no error


def test_parse_retry_after() -> None:
    assert parse_retry_after({"retry-after": "12"}) == 12
    assert parse_retry_after({}) is None
    assert parse_retry_after(None) is None
    assert parse_retry_after({"Retry-After": "soon"}) is None
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    assert 55 < parse_retry_after({"Retry-After": later}) <= 60
