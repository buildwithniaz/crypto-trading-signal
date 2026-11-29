"""The latest watchlist is for live scans only. In a backtest, it would be hindsight."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from signalbot.db.repository import Repository
from signalbot.marketdata import scope as scope_module
from signalbot.marketdata.scope import HOLDOUT_END, development_scope, live_scope
from signalbot.marketdata.universe import load_live_watchlist

EXCHANGE = "binanceusdm"
NOW = HOLDOUT_END + timedelta(days=3)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001, ANN206
            return NOW

    monkeypatch.setattr(scope_module, "datetime", Clock)


def save(repo: Repository, as_of: datetime, symbols: list[str]) -> None:
    members = [
        {"symbol": s, "rank": i, "median_daily_volume": None, "reason": "ranked"}
        for i, s in enumerate(symbols, start=1)
    ]
    repo.save_snapshot(EXCHANGE, as_of, {}, members)


def test_backtests_are_refused(repo: Repository, engine: Engine) -> None:
    save(repo, datetime(2026, 1, 1, tzinfo=UTC), ["A"])
    with pytest.raises(ValueError, match="backtests"):
        load_live_watchlist(engine, EXCHANGE, development_scope())


def test_latest_list_is_used_but_never_a_later_one(
    repo: Repository, engine: Engine, clock: None
) -> None:
    scope = live_scope(NOW)
    assert load_live_watchlist(engine, EXCHANGE, scope) is None
    save(repo, NOW - timedelta(days=1), ["OLD"])
    save(repo, NOW, ["B", "A"])
    save(repo, NOW + timedelta(seconds=1), ["LATER"])
    assert load_live_watchlist(engine, EXCHANGE, scope) == (NOW, ["B", "A"])
    assert load_live_watchlist(engine, "bybit", scope) is None
