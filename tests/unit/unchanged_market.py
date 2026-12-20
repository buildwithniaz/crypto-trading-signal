"""Saved made-up market for test_unchanged_results.py.

`make_market` uses np.exp and lognormal, which can differ by 1-2 ULP between Windows and
Linux. The exact-result hashes in test_unchanged_results.py were made from the Windows data,
so that test loads this saved copy instead (made on Windows with make_market(days=40,
coins=COINS, seed=11)). The file is checked by SHA-256, and a separate test checks that
make_market still gives (nearly) the same numbers.

To remake it (only on purpose, never to make a test pass):
    uv run python tests/unit/unchanged_market.py
"""

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from lookahead import Market, make_market  # noqa: E402

PATH = Path(__file__).with_name("unchanged_market.npz")
SHA256 = "d50e5d071da05c7b65509d4d69c5ee24d64436af3a5212fa75d8970a886cd052"
COINS = ("A", "B", "C", "D", "E", "F", "G", "H")
DAYS, SEED = 40, 11
CANDLE_COLUMNS = ("open", "high", "low", "close", "volume")


def save(path: Path = PATH) -> str:
    m = make_market(days=DAYS, coins=COINS, seed=SEED)
    arrays: dict[str, np.ndarray] = {"end": np.array([m.end.tz_convert(None).to_datetime64()])}
    for c in COINS:
        arrays[f"{c}_candle_t"] = m.candles[c].index.tz_convert(None).to_numpy()
        arrays[f"{c}_candle_v"] = m.candles[c][list(CANDLE_COLUMNS)].to_numpy(np.float64)
        arrays[f"{c}_funding_t"] = m.funding[c].index.tz_convert(None).to_numpy()
        arrays[f"{c}_funding_v"] = m.funding[c].to_numpy(np.float64)
        arrays[f"{c}_oi_t"] = m.oi[c].index.tz_convert(None).to_numpy()
        arrays[f"{c}_oi_v"] = m.oi[c][["amount", "value"]].to_numpy(np.float64)
    with path.open("wb") as f:
        np.savez(f, **arrays)  # not compressed: random floats barely compress, and the bytes stay stable
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _index(t: np.ndarray, freq: str | None) -> pd.DatetimeIndex:
    index = pd.DatetimeIndex(t).tz_localize("UTC")  # keeps the saved time unit
    return pd.DatetimeIndex(index, freq=freq) if freq else index


def load(path: Path = PATH) -> Market:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == SHA256, f"{path.name} changed (sha256 {digest})"
    z = np.load(path)
    candles, funding, oi = {}, {}, {}
    for c in COINS:
        candles[c] = pd.DataFrame(z[f"{c}_candle_v"], columns=list(CANDLE_COLUMNS),
                                  index=_index(z[f"{c}_candle_t"], "15min"))
        funding[c] = pd.Series(z[f"{c}_funding_v"], index=_index(z[f"{c}_funding_t"], None))
        values = z[f"{c}_oi_v"]
        oi[c] = pd.DataFrame({"amount": values[:, 0], "value": values[:, 1], "source": "test"},
                             index=_index(z[f"{c}_oi_t"], "30min"))
    return Market(candles, funding, oi, pd.Timestamp(z["end"][0]).tz_localize("UTC"))


if __name__ == "__main__":
    print(save())
