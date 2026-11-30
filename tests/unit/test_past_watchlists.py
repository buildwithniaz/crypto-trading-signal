"""Past watchlists use only earlier data, and include coins that were later delisted."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from pydantic import ValidationError

from signalbot.config import PastWatchlistConfig, load_config
from signalbot.universe.past import (
    Contract,
    Kind,
    Overlap,
    PastWatchlist,
    contract_kind,
    months,
    next_month,
    past_watchlist,
    restarts,
    trading_since,
)

CONFIG = load_config().universe.model_copy(update={"size": 2})
DAY = timedelta(days=1)
MONTH = date(2024, 6, 1)
START = MONTH - 200 * DAY


def history(volume: float, first: date = START, last: date = MONTH + 60 * DAY) -> dict:
    return {
        first + n * DAY: Decimal(str(volume)) for n in range((last - first).days + 1)
    }


def build(
    volumes: dict, kinds: dict | None = None, month: date = MONTH, same_coin: tuple = ()
) -> PastWatchlist:
    every = dict.fromkeys(volumes, Kind.CRYPTO) | (kinds or {})
    return past_watchlist(month, volumes, every, CONFIG, same_coin)


def names(result: PastWatchlist) -> list[str]:
    return [member.market_id for member in result.members]


def test_highest_volume_coins_are_ranked() -> None:
    result = build({"A": history(1), "B": history(3), "C": history(2)})
    assert names(result) == ["B", "C"]
    assert [(m.rank, m.median_daily_volume) for m in result.members] == [(1, 3), (2, 2)]
    assert names(build({"B": history(1), "A": history(1), "C": history(1)})) == ["A", "B"]


def test_only_the_previous_30_days_count() -> None:
    spike = history(1)
    for n in range(31, 200):
        spike[MONTH - n * DAY] = Decimal(100)  # too early
    for n in range(0, 60):
        spike[MONTH + n * DAY] = Decimal(100)  # too late
    result = build({"A": spike, "B": history(3), "C": history(2)})
    assert names(result) == ["B", "C"]
    edges = history(1)
    for n in range(1, 17):  # 16 of the 30 days, so it changes the median
        edges[MONTH - n * DAY] = Decimal(100)
    assert names(build({"A": edges, "B": history(3), "C": history(2)}))[0] == "A"


def test_later_data_never_changes_a_list() -> None:
    volumes = {"A": history(1), "B": history(3), "C": history(2)}
    expected = build(volumes)
    cut = {name: {d: v for d, v in h.items() if d < MONTH} for name, h in volumes.items()}
    assert build(cut) == expected
    changed = {
        name: {d: v if d < MONTH else Decimal(10**9 if name == "A" else 0) for d, v in h.items()}
        for name, h in volumes.items()
    }
    assert build(changed) == expected


def test_coin_delisted_later_is_included() -> None:
    delisted = history(5, last=MONTH + 3 * DAY)
    result = build({"DEAD": delisted, "B": history(3), "C": history(2)})
    assert names(result) == ["DEAD", "B"]


def test_coin_that_already_stopped_is_left_out_despite_its_flat_candles() -> None:
    """Like FTT: the archive still has daily candles, with no volume."""
    stopped = history(1_000)
    stopped[MONTH - DAY] = Decimal(0)
    assert names(build({"FTT": stopped, "B": history(3), "C": history(2)})) == ["B", "C"]


def test_every_day_in_the_window_needs_a_candle() -> None:
    missing = history(5)
    del missing[MONTH - 30 * DAY]
    assert names(build({"A": missing, "B": history(3), "C": history(2)})) == ["B", "C"]
    del missing[MONTH - 31 * DAY]
    missing[MONTH - 30 * DAY] = Decimal(5)
    assert names(build({"A": missing, "B": history(3), "C": history(2)}))[0] == "A"


@pytest.mark.parametrize(("age", "listed"), [(90, True), (89, False)])
def test_listing_age(age: int, listed: bool) -> None:
    new = history(5, first=MONTH - age * DAY)
    result = build({"NEW": new, "B": history(3), "C": history(2)})
    assert ("NEW" in names(result)) == listed


@pytest.mark.parametrize("empty_candles", [True, False])
@pytest.mark.parametrize(("pause", "restarted"), [(6, False), (7, True)])
def test_long_break_starts_the_listing_age_again(
    pause: int, restarted: bool, empty_candles: bool
) -> None:
    """The symbol could have been reused for a different coin."""
    reused = history(5)
    back = MONTH - 60 * DAY
    for n in range(1, pause + 1):
        if empty_candles:
            reused[back - n * DAY] = Decimal(0)
        else:
            del reused[back - n * DAY]
    assert trading_since(reused, MONTH) == (back if restarted else START)
    assert restarts(reused) == ([back] if restarted else [])
    result = build({"REUSED": reused, "B": history(3), "C": history(2)})
    assert ("REUSED" in names(result)) == (not restarted)


def test_a_restart_after_the_month_does_not_count() -> None:
    volumes = history(5, last=MONTH + 10 * DAY) | history(5, MONTH + 40 * DAY, MONTH + 60 * DAY)
    assert trading_since(volumes, MONTH) == START
    assert trading_since({}, MONTH) is None


def test_settled_and_current_contracts_stay_separate() -> None:
    old = history(9, last=MONTH - 10 * DAY)
    new = history(9, first=MONTH - 9 * DAY)
    # Together, they'd be old enough. Separately, neither qualifies.
    volumes = {"PUMPUSDTSETTLED": old, "PUMPUSDT": new, "B": history(3), "C": history(2)}
    assert names(build(volumes)) == ["B", "C"]


def test_unclear_contracts_are_never_guessed() -> None:
    volumes = {"X": history(9), "B": history(3), "C": history(2), "Y": history(1)}
    result = build(volumes, {"X": Kind.UNCLEAR, "Y": Kind.UNCLEAR})
    assert names(result) == ["B", "C"]
    # Y couldn't make the list even if it's crypto, so it doesn't need a decision.
    assert [(m.market_id, m.rank) for m in result.unclear] == [("X", 1)]


def test_several_unclear_contracts_that_could_rank_are_all_shown() -> None:
    volumes = {name: history(10 - i) for i, name in enumerate("WXBCD")}
    result = build(volumes, {"W": Kind.UNCLEAR, "X": Kind.UNCLEAR})
    assert names(result) == ["B", "C"]
    assert [m.market_id for m in result.unclear] == ["W", "X"]


def test_excluding_one_unclear_contract_cannot_hide_another() -> None:
    """If W isn't crypto, X could still make the list, so both must be shown."""
    volumes = {name: history(10 - i) for i, name in enumerate("WBXCD")}
    result = build(volumes, {"W": Kind.UNCLEAR, "X": Kind.UNCLEAR})
    assert [m.market_id for m in result.unclear] == ["W", "X"]


def test_excluded_contracts_are_ignored() -> None:
    volumes = {"GOLD": history(99), "B": history(3), "C": history(2)}
    result = build(volumes, {"GOLD": Kind.EXCLUDED})
    assert (names(result), result.unclear) == (["B", "C"], ())


def test_too_few_coins_is_an_error() -> None:
    with pytest.raises(ValueError, match="only 1 coins"):
        build({"A": history(1)})
    with pytest.raises(ValueError, match="first day"):
        build({"A": history(1), "B": history(1)}, month=MONTH + DAY)


@pytest.mark.parametrize(
    ("market_id", "base", "contract_type", "underlying", "expected"),
    [
        ("BTCUSDT", "BTC", "PERPETUAL", "COIN", Kind.CRYPTO),
        ("龙虾USDT", "龙虾", "PERPETUAL", "COIN", Kind.CRYPTO),
        ("TSLAUSDT", "TSLA", "TRADIFI_PERPETUAL", "EQUITY", Kind.EXCLUDED),
        ("BTCDOMUSDT", "BTCDOM", "PERPETUAL", "INDEX", Kind.EXCLUDED),
        ("XUSDT", "X", "PERPETUAL", "PREMARKET", Kind.EXCLUDED),
        ("XUSDT", "X", None, "COIN", Kind.UNCLEAR),
        ("XUSDT", "X", "PERPETUAL", None, Kind.UNCLEAR),
        ("USDCUSDT", "USDC", "PERPETUAL", "COIN", Kind.EXCLUDED),
        ("XAGUSDT", "XAG", "PERPETUAL", "COIN", Kind.EXCLUDED),
    ],
)
def test_contract_kinds(
    market_id: str, base: str, contract_type: str | None, underlying: str | None, expected: Kind
) -> None:
    contracts = {market_id: Contract(market_id, base, contract_type, underlying)}
    assert contract_kind(market_id, contracts, CONFIG) is expected


def test_unknown_and_settled_contracts_need_a_decision() -> None:
    contracts = {"PUMPUSDT": Contract("PUMPUSDT", "PUMP", "PERPETUAL", "COIN")}
    for name in ("GONEUSDT", "PUMPUSDTSETTLED", "AERGOUSDTSETTLEDSETTLED"):
        assert contract_kind(name, contracts, CONFIG) is Kind.UNCLEAR
    # Stablecoins are excluded by name, as they are today.
    assert contract_kind("USDCUSDTSETTLED", contracts, CONFIG) is Kind.EXCLUDED


def test_months() -> None:
    assert next_month(date(2024, 1, 31)) == date(2024, 2, 1)
    found = months(date(2023, 11, 1), date(2024, 2, 1))
    assert found == [date(2023, 11, 1), date(2023, 12, 1), date(2024, 1, 1), date(2024, 2, 1)]


# --- old and new symbols of the same coin ------------------------------------------

SAME = (("OLD", "NEW"),)


@pytest.mark.parametrize(("old", "new", "kept"), [(9, 5, "OLD"), (5, 9, "NEW"), (9, 9, "NEW")])
def test_only_the_higher_volume_symbol_is_kept(old: int, new: int, kept: str) -> None:
    volumes = {"OLD": history(old), "NEW": history(new), "B": history(3), "C": history(2)}
    assert set(names(build(volumes))) == {"OLD", "NEW"}  # without the rule
    result = build(volumes, same_coin=SAME)
    assert names(result) == [kept, "B"]
    dropped = "NEW" if kept == "OLD" else "OLD"
    values = {"OLD": Decimal(old), "NEW": Decimal(new)}
    assert result.overlaps == (Overlap(kept, dropped, values[kept], values[dropped]),)


def test_overlap_is_reported_even_if_neither_symbol_is_listed() -> None:
    volumes = {"OLD": history(1), "NEW": history(2), "B": history(9), "C": history(8)}
    result = build(volumes, same_coin=SAME)
    assert names(result) == ["B", "C"]
    assert [(o.kept, o.dropped) for o in result.overlaps] == [("NEW", "OLD")]


def test_symbols_that_do_not_both_qualify_are_not_an_overlap() -> None:
    ended = history(99, last=MONTH - 10 * DAY)
    new = history(5, first=MONTH - 95 * DAY)
    volumes = {"OLD": ended, "NEW": new, "B": history(3), "C": history(2)}
    result = build(volumes, same_coin=SAME)
    assert (names(result), result.overlaps) == (["NEW", "B"], ())
    too_new = volumes | {"OLD": history(5), "NEW": history(99, first=MONTH - 89 * DAY)}
    result = build(too_new, same_coin=SAME)
    assert (names(result), result.overlaps) == (["OLD", "B"], ())


def test_which_symbol_is_kept_uses_no_later_data() -> None:
    old, new = history(9), history(5)
    for n in range(60):
        new[MONTH + n * DAY] = Decimal(10**9)
    volumes = {"OLD": old, "NEW": new, "B": history(3), "C": history(2)}
    assert names(build(volumes, same_coin=SAME))[0] == "OLD"


def test_the_higher_volume_symbol_can_change_each_month() -> None:
    old, new = history(9), history(5)
    for day in old:
        if day >= MONTH:
            old[day], new[day] = Decimal(5), Decimal(9)
    volumes = {"OLD": old, "NEW": new, "B": history(3), "C": history(2)}
    assert names(build(volumes, same_coin=SAME))[0] == "OLD"
    assert names(build(volumes, month=date(2024, 7, 1), same_coin=SAME))[0] == "NEW"


def test_every_other_symbol_in_a_group_is_left_out() -> None:
    volumes = {name: history(9 - i) for i, name in enumerate("XYZBC")}
    result = build(volumes, same_coin=(("X", "Y", "Z"),))
    assert names(result) == ["X", "B"]
    assert [o.dropped for o in result.overlaps] == ["Y", "Z"]


# --- the user's decisions ------------------------------------------------------------


def test_confirmed_contracts_count_as_crypto_but_cannot_override_known_types() -> None:
    confirmed = ["EOSUSDT", "TSLAUSDT", "USDCUSDT"]
    contracts = {"TSLAUSDT": Contract("TSLAUSDT", "TSLA", "TRADIFI_PERPETUAL", "EQUITY")}
    assert contract_kind("EOSUSDT", contracts, CONFIG, confirmed) is Kind.CRYPTO
    assert contract_kind("OTHERUSDT", contracts, CONFIG, confirmed) is Kind.UNCLEAR
    assert contract_kind("EOSUSDTSETTLED", contracts, CONFIG, confirmed) is Kind.UNCLEAR
    assert contract_kind("TSLAUSDT", contracts, CONFIG, confirmed) is Kind.EXCLUDED
    assert contract_kind("USDCUSDT", contracts, CONFIG, confirmed) is Kind.EXCLUDED


def test_saved_decisions_match_the_users_answers() -> None:
    saved = load_config().past_watchlists
    assert saved.confirmed_crypto == ["EOSUSDT", "MATICUSDT", "RNDRUSDT", "SXPUSDT", "TOMOUSDT"]
    for pair in (
        ["MATICUSDT", "POLUSDT"],
        ["RNDRUSDT", "RENDERUSDT"],
        ["TOMOUSDT", "VICUSDT"],
    ):
        assert pair in saved.same_coin
    assert [(v.market_id, v.day) for v in saved.valid_from] == [("PUMPUSDT", date(2025, 7, 10))]


@pytest.mark.parametrize("groups", [[["A"]], [["A", "B"], ["B", "C"]], [["A", "A"]]])
def test_bad_same_coin_groups_are_refused(groups: list[list[str]]) -> None:
    with pytest.raises(ValidationError, match="same_coin"):
        PastWatchlistConfig(confirmed_crypto=[], same_coin=groups, valid_from=[])
