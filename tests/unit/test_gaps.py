from datetime import UTC, datetime, timedelta

from signalbot.collector.gaps import missing_ranges, pages
from signalbot.db.repository import MissingRange

T0 = datetime(2026, 1, 1, tzinfo=UTC)
STEP = timedelta(minutes=15)


def t(index: int) -> datetime:
    return T0 + index * STEP


def find(present: list[int], last: int = 9) -> list[tuple[int, int, int]]:
    found = missing_ranges([t(i) for i in present], T0, t(last), STEP)
    return [((g.start - T0) // STEP, (g.end - T0) // STEP, g.missing) for g in found]


def test_complete_series_has_no_gaps() -> None:
    assert find(list(range(10))) == []


def test_empty_series_is_one_gap() -> None:
    assert find([]) == [(0, 9, 10)]


def test_gaps_at_both_ends_and_in_the_middle() -> None:
    assert find([2, 3, 6, 7]) == [(0, 1, 2), (4, 5, 2), (8, 9, 2)]


def test_order_duplicates_and_out_of_range_times_do_not_matter() -> None:
    assert find([5, 0, 1, 1, 3, 4, 2, 99, -5], last=6) == [(6, 6, 1)]


def test_a_reading_at_the_wrong_time_does_not_fill_a_gap() -> None:
    present = [t(0), t(1) + timedelta(seconds=1), t(2)]
    assert missing_ranges(present, T0, t(2), STEP) == [MissingRange(t(1), t(1), 1)]


def test_empty_range() -> None:
    assert missing_ranges([], t(1), t(0), STEP) == []


def test_pages_cover_everything_once() -> None:
    split = list(pages(t(0), t(10), STEP, 4))
    assert split == [(t(0), t(3)), (t(4), t(7)), (t(8), t(10))]
    assert list(pages(t(0), t(0), STEP, 4)) == [(t(0), t(0))]
    assert list(pages(t(0), t(3), STEP, 4)) == [(t(0), t(3))]
