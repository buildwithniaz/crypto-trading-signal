"""Round 2's p-value, Sharpe ratio, beta and block bootstrap."""

import math

import numpy as np
import pytest

from signalbot.research import resampling
from signalbot.research.resampling import (
    BLOCK_DAYS,
    beta,
    lower_alpha,
    lower_average,
    p_value,
    sharpe,
)


def test_p_value_counts_ties_and_the_strategy_itself() -> None:
    random = [0.0] * 990 + [1.0] * 10
    assert p_value(2.0, random) == 1 / 1001
    assert p_value(1.0, random) == 11 / 1001
    assert p_value(0.5, random[1:] + [0.5]) == 12 / 1001
    # At most 9 of 1,000 can be at least as good.
    assert p_value(1.0, [0.0] * 991 + [1.0] * 9) <= 0.01 < p_value(1.0, random)
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError, match="finite"):
            p_value(bad, random)
        with pytest.raises(ValueError, match="finite"):
            p_value(0.0, [bad])
    with pytest.raises(ValueError, match="finite"):
        p_value(0.0, [])


def test_sharpe_and_beta_by_hand() -> None:
    returns = np.array([0.01, 0.03, -0.01, 0.01])
    deviation = math.sqrt(2 * 0.02**2 / 3)
    assert sharpe(returns) == pytest.approx(0.01 / deviation * math.sqrt(365))
    assert sharpe(np.zeros(10)) is None
    assert sharpe(np.full(10, 0.1)) is None
    assert sharpe(np.array([0.1])) is None
    market = np.array([0.01, -0.02, 0.03, 0.0])
    assert beta(0.001 + 0.5 * market, market) == pytest.approx(0.5)
    assert beta(returns, np.zeros(4)) is None


def test_resampled_blocks_are_28_days_and_wrap_around() -> None:
    chosen = np.concatenate(list(resampling._resampled_days(1096, 1200, 0)))
    assert chosen.shape == (1200, 1096)
    assert (chosen.min(), chosen.max()) == (0, 1095)
    steps = np.diff(chosen, axis=1) % 1096
    inside = np.arange(1, 1096) % BLOCK_DAYS != 0
    assert (steps[:, inside] == 1).all()
    assert (chosen[:, :-1] > chosen[:, 1:])[:, inside].any()  # some wrap around
    # Every day is used about equally, including the first and last.
    counts = np.bincount(chosen.ravel(), minlength=1096)
    assert counts.min() > 0.8 * counts.mean()


def test_lower_average_weighs_every_trade_equally() -> None:
    totals, counts = np.zeros(1096), np.zeros(1096)
    totals[::3], counts[::3] = 0.4, 2.0
    assert lower_average(totals, counts) == pytest.approx(0.2)
    random = np.random.default_rng(0)
    totals[::3] = random.normal(0.4, 0.5, len(totals[::3]))
    low = lower_average(totals, counts)
    assert low == lower_average(totals, counts)
    assert 0.1 < low < totals.sum() / counts.sum()  # type: ignore[operator]
    assert lower_average(-totals, counts) < -0.2  # type: ignore[operator]


def test_lower_average_fails_when_resamples_can_be_empty() -> None:
    totals, counts = np.zeros(1096), np.zeros(1096)
    assert lower_average(totals, counts) is None
    totals[500], counts[500] = 10.0, 5.0
    assert lower_average(totals, counts) is None
    # Spread across enough blocks, very few resamples are empty.
    totals[::100], counts[::100] = 10.0, 5.0
    assert lower_average(totals, counts) == pytest.approx(2.0)


def test_lower_alpha_removes_what_the_market_explains() -> None:
    random = np.random.default_rng(1)
    market = random.normal(0.002, 0.03, 1096)
    # Only market returns, so nothing is left over.
    assert lower_alpha(1.5 * market, market) == pytest.approx(0, abs=1e-12)
    noise = random.normal(0, 0.005, 1096)
    noise -= noise.mean()
    assert lower_alpha(0.8 * market + noise, market) < 0  # type: ignore[operator]
    assert lower_alpha(0.001 + 0.8 * market + noise, market) > 0.0005  # type: ignore[operator]
    assert lower_alpha(np.zeros(1096), market) is None
    assert lower_alpha(noise, np.zeros(1096)) is None
    with pytest.raises(ValueError, match="each day"):
        lower_alpha(noise[:-1], market)


def test_alpha_matches_a_direct_calculation(monkeypatch: pytest.MonkeyPatch) -> None:
    random = np.random.default_rng(2)
    market = random.normal(0, 0.03, 200)
    own = 0.3 * market + random.normal(0.001, 0.01, 200)
    chosen = np.concatenate(list(resampling._resampled_days(200, 50, 0)))
    expected = [
        own[days].mean() - beta(own[days], market[days]) * market[days].mean()  # type: ignore[operator]
        for days in chosen
    ]
    assert lower_alpha(own, market, resamples=50) == pytest.approx(
        np.percentile(expected, 5), abs=1e-14
    )
