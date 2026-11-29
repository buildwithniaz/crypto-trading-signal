"""Point-in-time rules of the open interest reader."""

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from signalbot.marketdata.oi import (
    MIN_OVERLAP,
    VERIFIED,
    OpenInterestHistory,
    combine_sources,
)
from signalbot.marketdata.oi_check import CoinTimeline

API = "binanceusdm:rest"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
M30 = timedelta(minutes=30)
MS = timedelta(milliseconds=1)


def history(count: int = 100, blocked: str = "") -> OpenInterestHistory:
    times = pd.date_range(T0, periods=count, freq="30min")
    frame = pd.DataFrame(
        {"amount": range(1, count + 1), "value": 1.0, "source": VERIFIED}, index=times
    )
    timeline = CoinTimeline(pd.Series(blocked, index=times), pd.Series(times, index=times))
    return OpenInterestHistory({"A": frame}, {"A": timeline}, T0 + count * M30)


def test_lag_boundary_is_exactly_fifteen_minutes() -> None:
    reading = T0 + 10 * M30
    usable_at = reading + timedelta(minutes=15)
    data = history()
    assert data.as_of("A", usable_at).latest.timestamp == reading
    assert data.as_of("A", usable_at - MS).latest.timestamp == reading - M30


def test_no_returned_reading_is_ever_too_new() -> None:
    data = history()
    for minute in range(15, 48 * 60, 5):
        t = T0 + timedelta(minutes=minute)
        for reading in data.as_of("A", t).readings:
            assert reading.timestamp <= t - timedelta(minutes=15)


def test_old_readings_are_not_filled_forward() -> None:
    data = history(10)
    last = T0 + 9 * M30
    assert data.as_of("A", last + timedelta(minutes=30)).status == "ok"
    data = history(10)
    data.end = last + timedelta(hours=3)
    assert data.as_of("A", last + timedelta(minutes=60)).status == "ok"
    late = data.as_of("A", last + timedelta(minutes=60) + MS)
    assert (late.status, late.readings) == ("unavailable", ())


def test_blocked_coin_returns_no_readings() -> None:
    snapshot = history(blocked="why").as_of("A", T0 + 20 * M30)
    assert (snapshot.status, snapshot.reason, snapshot.readings) == ("blocked", "why", ())
    assert snapshot.change(timedelta(hours=4)) is None


def test_unknown_coin_and_no_readings_yet_are_unavailable() -> None:
    assert history().as_of("B", T0 + M30).status == "unavailable"
    assert history().as_of("A", T0).status == "unavailable"


def test_change_needs_both_exact_trusted_readings() -> None:
    times = pd.date_range(T0, periods=20, freq="30min")
    frame = pd.DataFrame({"amount": range(1, 21), "value": 1.0, "source": "x"}, index=times)
    trusted = pd.Series(times, index=times)
    trusted.iloc[11] = pd.NaT
    timeline = CoinTimeline(pd.Series("", index=times), trusted)
    data = OpenInterestHistory({"A": frame}, {"A": timeline}, T0 + 20 * M30)
    four_hours = timedelta(hours=4)
    assert data.as_of("A", T0 + 18 * M30 + M30 / 2).change(four_hours) == pytest.approx(19 / 11 - 1)
    # Four hours earlier is reading 11, which is never trusted.
    assert data.as_of("A", T0 + 19 * M30 + M30 / 2).change(four_hours) is None


def test_refuses_times_without_a_timezone_or_after_the_loaded_data() -> None:
    data = history()
    with pytest.raises(ValueError, match="timezone"):
        data.as_of("A", datetime(2026, 1, 1, 5))
    with pytest.raises(ValueError, match="only loaded"):
        data.as_of("A", data.end + MS)


def rows(archive: dict[int, float], api: dict[int, float]) -> pd.DataFrame:
    items = [(T0 + i * M30, VERIFIED, v) for i, v in archive.items()]
    items += [(T0 + i * M30, API, v) for i, v in api.items()]
    frame = pd.DataFrame(items, columns=["timestamp", "source", "amount"])
    frame["value"] = frame["amount"] * 2
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    return frame.set_index("timestamp")


def sources(combined: pd.DataFrame) -> dict[int, str]:
    start = pd.Timestamp(T0)
    return {int((time - start) / M30): row for time, row in combined["source"].items()}


@pytest.mark.parametrize(("overlap", "joined"), [(MIN_OVERLAP - 1, False), (MIN_OVERLAP, True)])
def test_api_is_used_alone_only_after_enough_matches(overlap: int, joined: bool) -> None:
    shared = {i: float(i + 1) for i in range(overlap)}
    result = sources(combine_sources(rows(shared, shared | {overlap: 99.0})))
    assert all(result[i] == VERIFIED for i in shared)
    assert (overlap in result) == joined


def test_mismatch_drops_both_readings_and_stops_later_api_use() -> None:
    shared = {i: float(i + 1) for i in range(60)}
    api = shared | {60: 61.0, 61: 999.0, 63: 64.0}
    archive = shared | {61: 62.0, 62: 63.0}
    result = sources(combine_sources(rows(archive, api)))
    assert result[60] == API  # before the mismatch, so a later one can't remove it
    assert 61 not in result
    assert result[62] == VERIFIED
    assert 63 not in result
