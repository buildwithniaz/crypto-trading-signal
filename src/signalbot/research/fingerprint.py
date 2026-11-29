"""Fingerprints that show exactly which data and settings were used."""

import hashlib
from collections.abc import Mapping

import numpy as np
import pandas as pd
from pydantic import BaseModel

from signalbot.marketdata.funding import FundingHistory


def settings_fingerprint(*sections: BaseModel) -> str:
    text = "\n".join(f"{type(s).__name__}:{s.model_dump_json()}" for s in sections)
    return hashlib.sha256(text.encode()).hexdigest()


def data_fingerprint(
    candles: Mapping[str, pd.DataFrame], funding: Mapping[str, FundingHistory]
) -> str:
    """Changes if any time, value, coin or recorded funding gap changes."""
    digest = hashlib.sha256()

    def add(label: str, index: pd.DatetimeIndex, values: np.ndarray) -> None:
        # The lengths stop one part's bytes from being mistaken for another's.
        times = index.as_unit("us").asi8
        digest.update(f"{label}|{len(times)}|{values.shape}|".encode())
        digest.update(times.tobytes())
        digest.update(np.ascontiguousarray(values, dtype=float).tobytes())

    for symbol in sorted(candles):
        frame = candles[symbol]
        add(f"candles:{symbol}:{list(frame.columns)}", frame.index, frame.to_numpy(float))
    for symbol in sorted(funding):
        history = funding[symbol]
        add(f"funding:{symbol}", history.rates.index, history.rates.to_numpy(float))
        digest.update(repr([(a.isoformat(), b.isoformat()) for a, b in history.gaps]).encode())
    return digest.hexdigest()
