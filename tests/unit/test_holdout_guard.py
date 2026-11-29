"""No reader can be given a scope that includes holdout data."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from signalbot.marketdata import scope as scope_module
from signalbot.marketdata.scope import (
    HOLDOUT_END,
    HOLDOUT_START,
    DataScope,
    HoldoutLocked,
    development_scope,
    live_scope,
)

SECOND = timedelta(seconds=1)


def set_clock(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001, ANN206
            return now

    monkeypatch.setattr(scope_module, "datetime", Clock)


def test_dates_match_the_approved_plan() -> None:
    assert HOLDOUT_START == datetime(2026, 9, 1, tzinfo=UTC)
    assert HOLDOUT_END == datetime(2026, 11, 29, tzinfo=UTC)


def test_development_stops_exactly_at_the_holdout() -> None:
    assert development_scope().end == HOLDOUT_START
    for end in (HOLDOUT_START + SECOND / 1000, HOLDOUT_END, HOLDOUT_END + timedelta(days=30)):
        with pytest.raises(HoldoutLocked):
            development_scope(end)


def test_creating_or_changing_a_scope_directly_does_not_skip_the_guard() -> None:
    with pytest.raises(HoldoutLocked):
        DataScope("development", HOLDOUT_START + SECOND)
    with pytest.raises(HoldoutLocked):
        replace(development_scope(), end=HOLDOUT_END)
    with pytest.raises(HoldoutLocked):
        replace(development_scope(), purpose="live")
    with pytest.raises(AttributeError):
        development_scope().end = HOLDOUT_END  # type: ignore[misc]


@pytest.mark.parametrize("purpose", ["holdout", "", "Development"])
def test_there_is_no_way_to_open_the_holdout_yet(purpose: str) -> None:
    with pytest.raises(HoldoutLocked):
        DataScope(purpose, HOLDOUT_START - SECOND)  # type: ignore[arg-type]


def test_live_is_only_for_now(monkeypatch: pytest.MonkeyPatch) -> None:
    now = HOLDOUT_END + timedelta(days=2)
    set_clock(monkeypatch, now)
    assert live_scope(now).end == now
    assert live_scope(now - timedelta(minutes=5)).purpose == "live"
    for wrong in (
        now - timedelta(minutes=5) - SECOND,
        now + timedelta(minutes=5) + SECOND,
        HOLDOUT_START,
    ):
        with pytest.raises(HoldoutLocked):
            live_scope(wrong)


def test_live_cannot_replay_the_holdout_with_an_old_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inside = HOLDOUT_START + timedelta(days=10)
    set_clock(monkeypatch, inside)
    with pytest.raises(HoldoutLocked):
        live_scope(inside)


def test_times_need_a_timezone() -> None:
    with pytest.raises(ValueError, match="timezone"):
        development_scope(datetime(2026, 1, 1))
