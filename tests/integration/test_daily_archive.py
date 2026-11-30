"""Daily downloads: all or nothing for each file, resumable, and kept separate."""

import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from signalbot.collector.kline_archive import PREFIX, download_daily
from signalbot.db.repository import Repository
from signalbot.universe.build import load_daily_volumes

sys.path.insert(0, str(Path(__file__).parents[1] / "unit"))
from test_kline_archive import HEADER, Server, connect, make_zip, row


@pytest.fixture
def clean(engine: Engine, repo: Repository) -> Engine:
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")).startswith("signalbot_test_")
        connection.execute(text("TRUNCATE research.archive_files CASCADE"))
    return engine


def path(market_id: str, month: str = "2024-02") -> str:
    return f"{PREFIX}{market_id}/1d/{market_id}-1d-{month}.zip"


def content(market_id: str, *rows: str) -> bytes:
    return make_zip([HEADER, *rows], f"{market_id}-1d-2024-02.csv")


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.scalar(text(f"SELECT count(*) FROM research.{table}"))


async def test_saves_with_its_source_and_resumes_without_downloading_again(
    clean: Engine,
) -> None:
    server = Server(
        {
            path("AUSDT"): content("AUSDT", row(1), row(2)),
            path("龙虾USDT"): content("龙虾USDT", row(1)),
        }
    )
    async with connect(server) as archive:
        report = await download_daily(archive, clean, 2)
    assert (report.symbols, report.files, report.new_files, report.new_candles) == (2, 2, 2, 3)
    assert report.complete
    with clean.connect() as connection:
        saved = connection.execute(
            text(
                "SELECT f.market_id, f.bytes, length(f.sha256) AS sha, f.downloaded_at "
                "FROM research.daily_candles c JOIN research.archive_files f "
                "ON f.path = c.source_path WHERE c.day = '2024-02-02'"
            )
        ).one()
    assert (saved.market_id, saved.sha) == ("AUSDT", 64)
    assert saved.bytes == len(server.files[path("AUSDT")])
    assert saved.downloaded_at is not None

    # Downloading either file again would now fail.
    server.status = {name: [403] for name in server.files}
    async with connect(server) as archive:
        again = await download_daily(archive, clean, 2)
    assert (again.complete, again.files, again.new_files) == (True, 2, 0)


async def test_bad_file_saves_nothing_and_makes_the_download_incomplete(clean: Engine) -> None:
    bad = content("BUSDT", row(1), row(1, close="10"))
    server = Server({path("AUSDT"): content("AUSDT", row(1)), path("BUSDT"): bad})
    async with connect(server) as archive:
        report = await download_daily(archive, clean, 2)
    assert list(report.errors) == [path("BUSDT")]
    assert not report.complete
    assert (count(clean, "archive_files"), count(clean, "daily_candles")) == (1, 1)

    server.files[path("BUSDT")] = content("BUSDT", row(1))
    async with connect(server) as archive:
        fixed = await download_daily(archive, clean, 2)
    assert (fixed.complete, fixed.new_files) == (True, 1)


async def test_no_files_is_not_complete(clean: Engine) -> None:
    async with connect(Server({})) as archive:
        assert not (await download_daily(archive, clean, 2)).complete


async def test_volumes_are_kept_separate_for_settled_contracts(clean: Engine) -> None:
    names = ("PUMPUSDT", "PUMPUSDTSETTLED")
    server = Server(
        {path(n): content(n, row(i, quote_volume=str(i))) for i, n in enumerate(names, start=1)}
    )
    async with connect(server) as archive:
        await download_daily(archive, clean, 2)
    volumes = load_daily_volumes(clean)
    assert {name: list(days.values()) for name, days in volumes.items()} == {
        "PUMPUSDT": [Decimal(1)],
        "PUMPUSDTSETTLED": [Decimal(2)],
    }


async def test_lists_never_read_volume_from_the_holdout(clean: Engine) -> None:
    server = Server({path("AUSDT"): content("AUSDT", row(1))})
    async with connect(server) as archive:
        await download_daily(archive, clean, 2)
    with clean.begin() as connection:
        for day in ("2026-08-31", "2026-09-01", "2026-10-15"):
            connection.execute(
                text(
                    "INSERT INTO research.daily_candles SELECT market_id, CAST(:day AS date), "
                    "open, high, low, close, volume, quote_volume, source_path "
                    "FROM research.daily_candles WHERE day = '2024-02-01'"
                ),
                {"day": day},
            )
    days = load_daily_volumes(clean)["AUSDT"]
    assert [day.isoformat() for day in days] == ["2024-02-01", "2026-08-31"]
