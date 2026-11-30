"""15m and funding imports: nothing from the holdout, and no early PUMP data."""

import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from signalbot.collector.history_import import HoldoutData, import_history
from signalbot.collector.kline_archive import FUNDING_PREFIX, PREFIX
from signalbot.config import load_config
from signalbot.db.readonly import RESEARCH_RELATIONS
from signalbot.db.repository import Repository
from signalbot.marketdata import history as history_module
from signalbot.marketdata import scope as scope_module
from signalbot.marketdata.history import (
    load_excluded_candles,
    load_history_candles,
    load_history_funding,
    load_past_watchlists,
)
from signalbot.marketdata.scope import HOLDOUT_START, development_scope, live_scope
from signalbot.universe.build import (
    ListsNotFinal,
    PastUniverse,
    needed_months,
    save_watchlists,
    wanted_months,
)
from signalbot.universe.past import PastMember, PastWatchlist

sys.path.insert(0, str(Path(__file__).parents[1] / "unit"))
from test_kline_archive import FUNDING_HEADER, HEADER, Server, connect, make_zip

M15 = timedelta(minutes=15)
HOUR = timedelta(hours=1)
PUMP_START = {"PUMPUSDT": date(2025, 7, 10)}


@pytest.fixture
def clean(engine: Engine, repo: Repository) -> Engine:
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")).startswith("signalbot_test_")
        connection.execute(
            text(
                "TRUNCATE research.archive_files, research.past_watchlists, "
                "research.funding_gaps CASCADE"
            )
        )
    return engine


def ms(time: datetime) -> int:
    return int(time.timestamp() * 1000)


def candle(time: datetime, close: str = "10") -> str:
    return f"{ms(time)},10,12,9,{close},5,{ms(time + M15) - 1},55,1,0,0,0"


def candle_file(coin: str, month: str, times: list[datetime]) -> tuple[str, bytes]:
    name = f"{coin}-15m-{month}"
    lines = [HEADER, *(candle(time) for time in times)]
    return f"{PREFIX}{coin}/15m/{name}.zip", make_zip(lines, f"{name}.csv")


def funding_file(coin: str, month: str, times: list[datetime]) -> tuple[str, bytes]:
    name = f"{coin}-fundingRate-{month}"
    lines = [FUNDING_HEADER, *(f"{ms(time)},4,0.0001" for time in times)]
    return f"{FUNDING_PREFIX}{coin}/{name}.zip", make_zip(lines, f"{name}.csv")


def simple(coin: str = "AUSDT", month: int = 2) -> dict[str, bytes]:
    start = datetime(2024, month, 1, tzinfo=UTC)
    return dict(
        [
            candle_file(coin, f"2024-{month:02}", [start, start + M15]),
            funding_file(coin, f"2024-{month:02}", [start, start + 8 * HOUR]),
        ]
    )


async def load(engine: Engine, server: Server, wanted: dict, valid_from: dict | None = None):  # noqa: ANN201
    async with connect(server) as archive:
        return await import_history(archive, engine, wanted, valid_from or {}, 2)


def times(engine: Engine, table: str, coin: str = "AUSDT") -> list[datetime]:
    with engine.connect() as connection:
        return list(
            connection.scalars(
                text(
                    f'SELECT "timestamp" FROM research.{table} '
                    "WHERE market_id = :coin ORDER BY 1"
                ),
                {"coin": coin},
            )
        )


WANTED = {"AUSDT": ("2024-02", "2024-02")}


async def test_import_saves_sources_and_resumes_without_downloading_again(
    clean: Engine,
) -> None:
    server = Server(simple())
    report = await load(clean, server, WANTED)
    assert report.complete
    assert (report.files, report.new_files, report.new_rows) == (2, 2, {"15m": 2, "funding": 2})
    start = datetime(2024, 2, 1, tzinfo=UTC)
    assert times(clean, "candles_15m") == [start, start + M15]
    with clean.connect() as connection:
        saved = connection.execute(
            text(
                "SELECT c.close, c.volume, f.timeframe, length(f.sha256) AS sha, f.candles "
                "FROM research.candles_15m c JOIN research.archive_files f "
                "ON f.path = c.source_path LIMIT 1"
            )
        ).one()
    assert tuple(saved) == (Decimal(10), Decimal(5), "15m", 64, 2)

    server.status = {path: [403] for path in server.files}
    again = await load(clean, server, WANTED)
    assert (again.complete, again.new_files) == (True, 0)


async def test_only_the_requested_months_are_downloaded(clean: Engine) -> None:
    server = Server(simple(month=1) | simple(month=2) | simple(month=3) | simple("BUSDT"))
    report = await load(clean, server, WANTED)
    assert report.files == 2
    assert {time.month for time in times(clean, "candles_15m")} == {2}
    assert times(clean, "candles_15m", "BUSDT") == []


async def test_bad_checksum_or_missing_files_make_it_incomplete(clean: Engine) -> None:
    files = simple()
    server = Server(files)
    bad = next(path for path in files if "15m" in path)
    server.checksums[bad] = "0" * 64
    report = await load(clean, server, WANTED)
    assert not report.complete
    assert list(report.errors) == [bad]
    assert times(clean, "candles_15m") == []
    assert len(times(clean, "funding_rates")) == 2

    no_funding = Server({path: data for path, data in files.items() if "15m" in path})
    report = await load(clean, no_funding, WANTED)
    assert list(report.errors) == ["AUSDT"]


# --- holdout ---------------------------------------------------------------------


async def test_holdout_months_are_refused_before_anything_is_requested(clean: Engine) -> None:
    server = Server({})
    with pytest.raises(HoldoutData):
        await load(clean, server, {"AUSDT": ("2026-08", "2026-09")})
    assert server.listings == 0


async def test_every_row_is_before_the_holdout(clean: Engine) -> None:
    last = HOLDOUT_START - M15
    server = Server(
        dict(
            [
                candle_file("AUSDT", "2026-08", [last]),
                funding_file("AUSDT", "2026-08", [HOLDOUT_START - 8 * HOUR]),
                candle_file("AUSDT", "2026-09", [HOLDOUT_START]),
                funding_file("AUSDT", "2026-09", [HOLDOUT_START]),
            ]
        )
    )
    report = await load(clean, server, {"AUSDT": ("2026-08", "2026-08")})
    assert (report.complete, report.files) == (True, 2)
    assert times(clean, "candles_15m") == [last]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO research.candles_15m VALUES ('AUSDT', :t, 1, 1, 1, 1, 1, 'p')",
        "INSERT INTO research.funding_rates VALUES ('AUSDT', :t, 1, 'p')",
        "INSERT INTO research.funding_gaps VALUES ('AUSDT', '2026-08-01', :t)",
        "INSERT INTO research.past_watchlists VALUES (CAST(:t AS timestamptz)::date, 'A', 1, 1)",
        "UPDATE research.candles_15m SET \"timestamp\" = :t",
    ],
)
def test_database_rejects_holdout_rows_even_from_the_owner(
    clean: Engine, statement: str
) -> None:
    insert_file(clean, "2024-02-01")
    with pytest.raises(IntegrityError, match="before_holdout"), clean.begin() as connection:
        connection.execute(text(statement), {"t": "2026-09-01 00:00:00+00"})


def insert_file(engine: Engine, time: str, coin: str = "AUSDT") -> None:
    """A source file with one candle."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research.archive_files (path, market_id, timeframe, sha256, "
                "bytes, candles) VALUES ('p', :coin, '15m', 'x', 1, 1)"
            ),
            {"coin": coin},
        )
        connection.execute(
            text("INSERT INTO research.candles_15m VALUES (:coin, :t, 1, 1, 1, 1, 1, 'p')"),
            {"coin": coin, "t": time},
        )


# --- PUMP and the funding gap ------------------------------------------------------


async def test_pump_data_before_its_start_date_is_left_out_and_counted(clean: Engine) -> None:
    start = datetime(2025, 7, 10, tzinfo=UTC)
    server = Server(
        dict(
            [
                candle_file("PUMPUSDT", "2025-07", [start - M15, start, start + M15]),
                funding_file("PUMPUSDT", "2025-07", [start - 4 * HOUR, start + 4 * HOUR]),
            ]
        )
    )
    report = await load(clean, server, {"PUMPUSDT": ("2025-07", "2025-07")}, PUMP_START)
    assert report.complete
    assert sorted(report.too_early.values()) == [1, 1]
    assert times(clean, "candles_15m", "PUMPUSDT") == [start, start + M15]
    assert times(clean, "funding_rates", "PUMPUSDT") == [start + 4 * HOUR]


async def test_database_rejects_early_pump_data_if_the_importer_does_not(
    clean: Engine,
) -> None:
    start = datetime(2025, 7, 10, tzinfo=UTC)
    files = dict(
        [
            candle_file("PUMPUSDT", "2025-07", [start - M15]),
            funding_file("PUMPUSDT", "2025-07", [start - 4 * HOUR]),
        ]
    )
    report = await load(clean, Server(files), {"PUMPUSDT": ("2025-07", "2025-07")})
    assert len(report.errors) == 2
    assert all("pump_contract" in error for error in report.errors.values())
    with clean.connect() as connection:
        # The file record is rolled back too, so it isn't skipped next time.
        assert connection.scalar(text("SELECT count(*) FROM research.archive_files")) == 0


async def test_the_june_gap_is_never_filled_even_if_the_archive_has_it(clean: Engine) -> None:
    day = datetime(2026, 6, 24, tzinfo=UTC)
    settled = [day + 4 * n * HOUR for n in range(-3, 6)]
    files = {}
    for coin in ("TAOUSDT", "BUSDT"):
        files |= dict(
            [
                candle_file(coin, "2026-06", [day]),
                funding_file(coin, "2026-06", settled),
            ]
        )
    months = ("2026-06", "2026-06")
    report = await load(clean, Server(files), {"TAOUSDT": months, "BUSDT": months})
    missing = day + 4 * HOUR
    assert missing not in times(clean, "funding_rates", "TAOUSDT")
    assert len(report.gap_left_out) == 1
    assert report.gaps == 1
    # Only the six coins the user decided on are affected.
    assert missing in times(clean, "funding_rates", "BUSDT")

    history = load_history_funding(clean, ["TAOUSDT", "BUSDT"], development_scope())
    ((start, end),) = history["TAOUSDT"].gaps
    assert day < start < missing < end < day + 8 * HOUR
    assert history["BUSDT"].gaps == ()


# --- saved lists and readers ---------------------------------------------------------


def universe(month: date, unclear: tuple[PastMember, ...] = ()) -> PastUniverse:
    members = tuple(PastMember(coin, rank, Decimal(9)) for rank, coin in enumerate("BA", 1))
    volumes = {coin: {month: Decimal(1)} for coin in "ABX"}
    return PastUniverse((PastWatchlist(month, members, unclear),), {}, {}, volumes)


def test_lists_are_saved_in_rank_order_and_replaced_together(clean: Engine) -> None:
    decisions = load_config().past_watchlists
    assert save_watchlists(clean, universe(date(2024, 1, 1)), decisions) == 2
    save_watchlists(clean, universe(date(2024, 2, 1)), decisions)
    found = load_past_watchlists(clean, development_scope())
    assert found == {date(2024, 2, 1): ("B", "A")}


def test_lists_that_are_not_final_are_never_saved(clean: Engine) -> None:
    decisions = load_config().past_watchlists
    unclear = universe(date(2024, 1, 1), (PastMember("X", 1, Decimal(99)),))
    with pytest.raises(ListsNotFinal, match="X"):
        save_watchlists(clean, unclear, decisions)
    month = date(2024, 1, 1)
    plain = universe(month)
    restarted = {month: Decimal(1), month + timedelta(days=30): Decimal(1)}
    reused = PastUniverse(plain.lists, {}, {}, {**plain.volumes, "A": restarted})
    with pytest.raises(ListsNotFinal, match="reused"):
        save_watchlists(clean, reused, decisions)
    assert load_past_watchlists(clean, development_scope()) == {}


async def test_readers_stop_at_the_scope_and_refuse_live_use(
    clean: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await load(clean, Server(simple()), WANTED)
    start = datetime(2024, 2, 1, tzinfo=UTC)
    for end, count in ((start + M15, 1), (start + 2 * M15, 2)):
        scope = development_scope(end)
        assert len(load_history_candles(clean, ["AUSDT"], scope)["AUSDT"]) == count
    rates = load_history_funding(clean, ["AUSDT"], development_scope(start + HOUR))
    assert list(rates["AUSDT"].rates.index) == [start]

    now = datetime(2026, 12, 5, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001, ANN206
            return now

    monkeypatch.setattr(scope_module, "datetime", Clock)
    live = live_scope(now)
    for call in (
        lambda: load_past_watchlists(clean, live),
        lambda: load_history_candles(clean, ["AUSDT"], live),
        lambda: load_history_funding(clean, ["AUSDT"], live),
    ):
        with pytest.raises(ValueError, match="development"):
            call()


def test_research_login_cannot_read_the_daily_table_with_holdout_dates() -> None:
    """Daily candles go to October 2026, so research code has no access to them."""
    assert ("research", "daily_candles") not in RESEARCH_RELATIONS
    assert ("research", "candles_15m") in RESEARCH_RELATIONS


def test_months_cover_warmup_and_one_more_but_never_the_holdout() -> None:
    assert needed_months([date(2024, 1, 1), date(2024, 5, 1)]) == ("2023-09", "2024-06")
    assert needed_months([date(2026, 8, 1)]) == ("2026-04", "2026-08")
    found = wanted_months({"AUSDT": [date(2024, 1, 1)], "BTCUSDT": [date(2024, 1, 1)]})
    assert found == {"AUSDT": ("2023-09", "2024-02"), "BTCUSDT": ("2022-11", "2026-08")}


async def test_damaged_candles_are_missing_but_stay_in_the_database(clean: Engine) -> None:
    await load(
        clean,
        Server(simple() | simple("BUSDT")),
        {"AUSDT": ("2024-02", "2024-02"), "BUSDT": ("2024-02", "2024-02")},
    )
    first = pd.Timestamp("2024-02-01", tz="UTC")
    second = first + M15
    scope = development_scope()

    def found(excluded: dict) -> dict[str, list]:
        frames = load_history_candles(clean, ["AUSDT", "BUSDT"], scope, excluded)
        return {coin: list(frame.index) for coin, frame in frames.items()}

    assert found({}) == {"AUSDT": [first, second], "BUSDT": [first, second]}
    assert found({"AUSDT": frozenset([first])}) == {"AUSDT": [second], "BUSDT": [first, second]}
    assert found({"*": frozenset([second])}) == {"AUSDT": [first], "BUSDT": [first]}
    assert found({"*": frozenset([second]), "BUSDT": frozenset([first])}) == {
        "AUSDT": [first],
        "BUSDT": [],
    }
    assert len(times(clean, "candles_15m")) == 2


def test_excluded_list_is_used_by_default(
    clean: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_file(clean, "2024-02-01")
    scope = development_scope()
    assert len(load_history_candles(clean, ["AUSDT"], scope)["AUSDT"]) == 1
    bad = {"AUSDT": frozenset([pd.Timestamp("2024-02-01", tz="UTC")])}
    monkeypatch.setattr(history_module, "load_excluded_candles", lambda: bad)
    assert load_history_candles(clean, ["AUSDT"], scope)["AUSDT"].empty


@pytest.mark.parametrize(
    "line",
    [
        "AUSDT,2024-02-01T00:00:00,why",  # no timezone
        "AUSDT,2024-02-01T00:05:00+00:00,why",
        "AUSDT,2024-02-01T00:00:00+00:00,",
        "AUSDT,unknown,why",
    ],
)
def test_bad_excluded_rows_are_refused(tmp_path: Path, line: str) -> None:
    path = tmp_path / "excluded.csv"
    path.write_text(f"market_id,open_time,reason\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_excluded_candles(path)


def test_saved_excluded_list_is_valid_and_before_the_holdout() -> None:
    saved = load_excluded_candles()
    assert all(time < HOLDOUT_START for found in saved.values() for time in found)
    confirmed = {
        pd.Timestamp(time, tz="UTC")
        for time in (
            "2025-01-14 13:30", "2025-01-14 15:00", "2025-01-29 01:15", "2025-01-29 02:30",
        )
    }  # fmt: skip
    assert confirmed <= saved["*"]
