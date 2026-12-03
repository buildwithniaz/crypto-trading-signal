"""How clustered were the real H1/H3 test trades, compared with the calibration's cases?

For interpretation only, written after the real run at the user's request. It reads the
saved test trades and remakes the calibration's made-up trades (prices and signals only;
no random tests). It changes no result, rule or limit, and never reads market data.

Run with: uv run python scripts/describe_round2_clustering.py
It adds its section to the H1/H3 report, before "## Data sources".
"""

import argparse
import csv
import importlib.util
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TRADES = ROOT / "docs" / "phase-2-round-2-h1-h3-trades.csv"
REPORT = ROOT / "docs" / "phase-2-round-2-h1-h3-report.md"
HEADING = "## How clustered were the real signals?"
DAY = pd.Timedelta(days=1)
MARKETS = 40  # made-up markets per calibration case, the first 40 of the 400


@dataclass(frozen=True)
class Signal:
    time: pd.Timestamp
    symbol: str
    direction: int
    fold: str


def describe(signals: Sequence[Signal]) -> dict[str, float]:
    """Shares of trades with another coin's trade near them, and 24-hour group sizes."""
    if not signals:
        return {}
    times = np.array([s.time.value for s in signals], dtype=np.int64)
    symbols = np.array([s.symbol for s in signals])
    directions = np.array([s.direction for s in signals])
    found = {"trades": float(len(signals))}
    for days in (1, 3):
        near = same = 0
        for n in range(len(signals)):
            close = (np.abs(times - times[n]) < days * DAY.value) & (symbols != symbols[n])
            near += bool(close.any())
            same += bool((close & (directions == directions[n])).any())
        found[f"near {days}d"] = near / len(signals)
        found[f"same direction {days}d"] = same / len(signals)
    sizes = group_sizes(signals)
    found["average group"] = float(np.mean(sizes))
    found["in groups of 2+"] = sum(s for s in sizes if s > 1) / len(signals)
    return found


def group_sizes(signals: Sequence[Signal]) -> list[int]:
    """The matching's 24-hour groups: from each group's first signal, within one fold."""
    sizes: list[int] = []
    first, fold = None, None
    for signal in sorted(signals, key=lambda s: (s.time, s.symbol)):
        if sizes and signal.fold == fold and signal.time - first < DAY:  # type: ignore[operator]
            sizes[-1] += 1
        else:
            sizes.append(1)
            first, fold = signal.time, signal.fold
    return sizes


def real_signals() -> dict[str, list[Signal]]:
    found: dict[str, list[Signal]] = {}
    with TRADES.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            found.setdefault(row["strategy"], []).append(
                Signal(
                    pd.Timestamp(row["signal_time"]), row["symbol"],
                    1 if row["direction"] == "long" else -1, row["fold"],
                )  # fmt: skip
            )
    return found


def _calibration():  # noqa: ANN202
    name = "calibrate_round2_for_description"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "calibrate_round2.py")
        module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        sys.modules[name] = module
        spec.loader.exec_module(module)  # type: ignore[union-attr]
    return sys.modules[name]


def made_up(case: str, seed: int) -> dict[str, float]:
    """One calibration market's trades, made exactly as in the calibration."""
    calibration = _calibration()
    from signalbot.research.matched import fold_of

    name, kind = case.split()
    trades = calibration.make_trades(name, kind, seed)["trades"]
    return describe(
        [
            Signal(t.entry.signal_time, t.entry.symbol, t.entry.direction,
                   fold_of(t, calibration.FOLDS).name)
            for t in trades
        ]  # fmt: skip
    )


def section(real: dict[str, dict[str, float]], cases: dict[str, list[dict[str, float]]]) -> list[str]:
    keys = ["near 1d", "near 3d", "same direction 3d", "in groups of 2+", "average group"]

    def cells(values: dict[str, float]) -> list[str]:
        shown = [f"{100 * values[k]:.0f}%" for k in keys[:-1]]
        return [*shown, f"{values['average group']:.2f}"]

    rows = [[f"**{name}, real**", f"{real[name]['trades']:.0f}", *cells(real[name])] for name in real]
    for case, found in cases.items():
        average = {k: float(np.mean([f[k] for f in found])) for k in ["trades", *keys]}
        rows.append([f"{case} (made-up average)", f"{average['trades']:.0f}", *cells(average)])
    from signalbot.research.report import table

    return [
        HEADING,
        "",
        "> **Added after the run, at the user's request, to help interpret it. It changes no "
        "result, rule or limit.** It describes the walk-forward test trades saved by the run "
        "(`phase-2-round-2-h1-h3-trades.csv`), and the same measures for made-up trades from "
        f"the calibration (the first {MARKETS} of its 400 markets per case, made exactly as "
        "in the calibration). It was made by `scripts/describe_round2_clustering.py`.",
        "",
        "\"Near\" means another coin's trade signalled less than 1 or 3 days before or after. "
        "Groups are the random comparison's 24-hour groups. The calibration's waves cases "
        "were the closest to their limits, so **if the real trades look more like waves than "
        "the made-up ones, the random test may have passed by luck more often than 1%.** "
        "Comparing these shares with the made-up cases is rough: made-up markets have only "
        "six coins and fixed signal counts, and real trades also depend on portfolio limits.",
        "",
        *table(
            ["Trades", "Count", "Near: 1 day", "Near: 3 days", "Same direction: 3 days",
             "In groups of 2+", "Average group"],
            rows,
        ),
    ]  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    real = {name: describe(signals) for name, signals in sorted(real_signals().items())}
    names = sorted(real)
    kinds = ("separate", "clustered", "nearby", "waves")
    cases = [f"{name} {kind}" for name in names for kind in kinds]
    with ProcessPoolExecutor(args.workers) as pool:
        found = {
            case: list(pool.map(made_up, [case] * MARKETS, range(MARKETS))) for case in cases
        }
    lines = section(real, found)
    text = REPORT.read_text(encoding="utf-8")
    if HEADING in text:
        raise SystemExit("the report already has this section")
    marker = "## Data sources\n"
    if text.count(marker) != 1:
        raise SystemExit("can't find where to add the section")
    text = text.replace(marker, "\n".join(lines) + "\n" + marker)
    REPORT.write_text(text, encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
