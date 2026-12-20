"""The scan process runs H3 and H3-fast at 4h closes, and adds T6 on Mondays."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from test_bot_rebalance import pick

from signalbot.bot import worker
from signalbot.config import load_config
from signalbot.scanner.scan import ScanResult

MONDAY = datetime(2026, 12, 14, tzinfo=UTC)
CONFIG = load_config()
RANKED = [("BTC/USDT:USDT", 1), ("SOL/USDT:USDT", 2)]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    def ranked(engine: Any, exchange: str) -> tuple[datetime, list]:
        return MONDAY - timedelta(hours=1), RANKED

    def trends(engine: Any, config: Any, exchange: str, now: datetime, got: list, names: list):
        seen.append("trends")
        assert got == RANKED and names == ["H3", "H3-fast", "T6"]
        return ScanResult(now.replace(second=0), skipped={"XRP/USDT:USDT": "old"})

    def portfolio(engine: Any, config: Any, exchange: str, now: datetime, got: list):
        seen.append("t6")
        return ScanResult(now.replace(second=0), [pick("A", at=now.replace(second=0))], {"B": "x"})

    monkeypatch.setattr(worker, "load_ranked", ranked)
    monkeypatch.setattr(worker, "scan_trends_live", trends)
    monkeypatch.setattr(worker.t6, "scan_t6_live", portfolio)
    return seen


def test_monday_adds_t6_to_the_trend_scan(calls: list[str]) -> None:
    found = worker._scan(None, CONFIG, "binanceusdm", MONDAY + timedelta(seconds=40))  # type: ignore[arg-type]
    assert calls == ["trends", "t6"]
    assert [c.strategy for c in found.candidates] == ["T6"]
    assert found.skipped == {"XRP/USDT:USDT": "old", "T6 B": "x"}


def test_other_4h_closes_only_scan_trends(calls: list[str]) -> None:
    worker._scan(None, CONFIG, "binanceusdm", MONDAY + timedelta(hours=4, seconds=40))  # type: ignore[arg-type]
    assert calls == ["trends"]


def test_an_old_watchlist_means_no_scan(calls: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "load_ranked", lambda engine, exchange: (MONDAY - timedelta(days=2), RANKED))
    found = worker._scan(None, CONFIG, "binanceusdm", MONDAY)  # type: ignore[arg-type]
    assert found.skipped == {"all": "the watchlist is old"}
    assert calls == []
    monkeypatch.setattr(worker, "load_ranked", lambda engine, exchange: None)
    assert worker._scan(None, CONFIG, "binanceusdm", MONDAY).skipped == {"all": "no watchlist"}  # type: ignore[arg-type]
