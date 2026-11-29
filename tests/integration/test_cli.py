"""Runs every command through main(), using the test database and a fake exchange."""

from datetime import datetime

import pytest
from fakes import BTC, NOW, FakeExchange
from sqlalchemy import URL

from signalbot import cli
from signalbot.db.repository import Repository, Series
from signalbot.db.session import collector_lock


class CliExchange(FakeExchange):
    async def __aenter__(self) -> "CliExchange":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class NoArchive:
    def __init__(self, *_: object) -> None: ...

    async def __aenter__(self) -> "NoArchive":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def download(self, market_id: str, day: datetime) -> None:
        return None


@pytest.fixture(autouse=True)
def fake_services(
    repo: Repository, database_url: URL, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli.DatabaseSettings, "url", lambda self: database_url)
    monkeypatch.setattr(cli, "setup_logging", lambda *args: None)
    monkeypatch.setattr(cli, "PublicExchange", lambda exchange_id, retry: CliExchange(exchange_id))
    monkeypatch.setattr(cli, "OpenInterestArchive", NoArchive)


def test_backfill_update_check_and_repair(repo: Repository, capsys) -> None:
    options = ["--symbols", BTC, "--datasets", "candles"]
    assert cli.main(["backfill", "--days", "1", *options]) == 0
    assert "ok: 3 series" in capsys.readouterr().out
    assert repo.bounds(Series("candles", "binanceusdm", BTC, "15m"))[2] == 95

    assert cli.main(["update", *options]) == 0
    assert cli.main(["gaps", "check"]) == 0
    assert "Checked 3 series\nGaps: 0" in capsys.readouterr().out
    assert cli.main(["gaps", "repair", "--retry-unavailable", *options]) == 0


def test_fallback_exchange_must_be_chosen_explicitly(repo: Repository) -> None:
    options = ["--days", "1", "--symbols", BTC, "--datasets", "candles"]
    assert cli.main(["backfill", "--exchange", "bybit", *options]) == 0
    assert repo.bounds(Series("candles", "bybit", BTC, "15m"))[2] == 95
    assert repo.bounds(Series("candles", "binanceusdm", BTC, "15m"))[2] == 0


def test_status_reports_stale_data_and_works_while_collecting(repo: Repository, capsys) -> None:
    assert cli.main(["status"]) == 1
    assert "Watchlist: none" in capsys.readouterr().out

    repo.save_snapshot(
        "binanceusdm", NOW, {},
        [{"symbol": BTC, "rank": 1, "median_daily_volume": None, "reason": "ranked"}],
    )
    with collector_lock(repo.engine):
        assert cli.main(["status"]) == 1
    output = capsys.readouterr().out
    assert "0 fresh, 6 stale" in output
    assert "0 of 2 combinable" in output


def test_second_collector_is_refused(repo: Repository) -> None:
    with collector_lock(repo.engine):
        assert cli.main(["update"]) == 1
    assert repo.recent_runs("binanceusdm", 5) == []


def test_failed_run_returns_an_error_code(repo: Repository) -> None:
    assert cli.main(["update"]) == 1  # there's no watchlist yet


@pytest.mark.parametrize(
    "arguments", [["backfill", "--days", "0"], ["update", "--exchange", "kraken"], ["trade"]]
)
def test_invalid_commands_are_rejected(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(arguments)
