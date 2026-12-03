"""Round 2's statistics: p-values, Sharpe ratios and the block bootstrap.

The methods and limits are fixed in docs/phase-2-round-2-plan.md.
"""

import math
from collections.abc import Iterator, Sequence

import numpy as np

BLOCK_DAYS = 28
RESAMPLES = 10_000
LOWER_PERCENTILE = 5
# More resamples without any trades than this can't be trusted.
MAX_EMPTY = 0.01
DAYS_PER_YEAR = 365
_CHUNK = 500  # keeps memory use low


def p_value(value: float, random: Sequence[float]) -> float:
    """The chance of random results at least this good, including the value itself."""
    if not len(random) or not (math.isfinite(value) and np.isfinite(random).all()):
        raise ValueError("a p-value needs finite results")
    return float((1 + np.count_nonzero(np.asarray(random) >= value)) / (1 + len(random)))


def sharpe(returns: np.ndarray) -> float | None:
    """From daily returns, with no interest on cash. None if they never change."""
    if len(returns) < 2:
        return None
    deviation = float(np.std(returns, ddof=1))
    # Rounding can leave a tiny deviation when every return is the same.
    if deviation <= 1e-15:
        return None
    return float(np.mean(returns)) / deviation * math.sqrt(DAYS_PER_YEAR)


def beta(returns: np.ndarray, market: np.ndarray) -> float | None:
    variance = float(np.var(market))
    if variance <= 0:
        return None
    return float(np.mean((returns - returns.mean()) * (market - market.mean()))) / variance


def _resampled_days(days: int, resamples: int, seed: int) -> Iterator[np.ndarray]:
    """Days from whole blocks. Blocks can wrap around from the end to the start."""
    random = np.random.default_rng(seed)
    blocks = math.ceil(days / BLOCK_DAYS)
    offsets = np.arange(BLOCK_DAYS)
    for first in range(0, resamples, _CHUNK):
        count = min(_CHUNK, resamples - first)
        starts = random.integers(0, days, size=(count, blocks, 1))
        yield ((starts + offsets) % days).reshape(count, -1)[:, :days]


def lower_average(
    totals: np.ndarray, counts: np.ndarray, resamples: int = RESAMPLES, seed: int = 0
) -> float | None:
    """The 5th percentile of total / count, with one total and count for each day.

    None if there are no trades, or too many resamples don't have any.
    """
    if len(totals) != len(counts) or not counts.sum():
        return None
    found = []
    for chosen in _resampled_days(len(totals), resamples, seed):
        total, count = totals[chosen].sum(axis=1), counts[chosen].sum(axis=1)
        found.append(total[count > 0] / count[count > 0])
    averages = np.concatenate(found)
    if len(averages) < resamples * (1 - MAX_EMPTY):
        return None
    return float(np.percentile(averages, LOWER_PERCENTILE))


def lower_alpha(
    returns: np.ndarray, market: np.ndarray, resamples: int = RESAMPLES, seed: int = 0
) -> float | None:
    """The 5th percentile of the average return that the market doesn't explain.

    Beta is calculated again for each resample. None if either never changes.
    """
    if len(returns) != len(market):
        raise ValueError("both need a return for each day")
    if beta(returns, market) is None or sharpe(returns) is None:
        return None
    found = []
    for chosen in _resampled_days(len(returns), resamples, seed):
        own, other = returns[chosen], market[chosen]
        own_mean, other_mean = own.mean(axis=1), other.mean(axis=1)
        covariance = (own * other).mean(axis=1) - own_mean * other_mean
        variance = (other * other).mean(axis=1) - other_mean**2
        found.append(own_mean - covariance / variance * other_mean)
    return float(np.percentile(np.concatenate(found), LOWER_PERCENTILE))
