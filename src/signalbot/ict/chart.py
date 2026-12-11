"""Annotated 15m chart for a signal: sweep, MSS, FVG, OB, entry, stop, targets, premium/discount."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from signalbot.ict.setup import Candidate  # noqa: E402

BG, GRID, TEXT = "#131722", "#2a2e39", "#d1d4dc"
UP, DOWN = "#26a69a", "#ef5350"


def _fmt(p: float) -> str:
    return f"{p:.6g}"


def draw(symbol: str, f15: pd.DataFrame, c: Candidate, path: Path, bars: int = 110) -> Path:
    df = f15.iloc[-bars:].reset_index(drop=True)
    x_of = {t: i for i, t in enumerate(df["ts"])}
    n = len(df)
    right = n + 14
    fig, ax = plt.subplots(figsize=(12, 6.8), dpi=110)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)

    # premium / discount shading of the 1H dealing range
    ax.axhspan(c.equilibrium, c.range_high, color="#ef5350", alpha=0.04)
    ax.axhspan(c.range_low, c.equilibrium, color="#26a69a", alpha=0.04)
    ax.axhline(c.equilibrium, color="#787b86", lw=0.8, ls="--")
    ax.text(1, c.equilibrium, " EQ (50%)", color="#787b86", fontsize=7, va="bottom")

    for i, r in df.iterrows():
        col = UP if r["close"] >= r["open"] else DOWN
        ax.vlines(i, r["low"], r["high"], color=col, lw=0.8)
        lo, hi = sorted((r["open"], r["close"]))
        ax.add_patch(Rectangle((i - 0.35, lo), 0.7, max(hi - lo, (r["high"] - r["low"]) * 0.02 + 1e-12),
                               color=col))

    def x(ts) -> int:
        return x_of.get(ts, 0)

    # FVG = entry zone
    fx = x(c.fvg_ts)
    ax.add_patch(Rectangle((fx, c.entry_low), right - fx, c.entry_high - c.entry_low,
                           color="#2962ff", alpha=0.25))
    ax.text(right - 0.5, c.entry_high, f"FVG / ENTRY {_fmt(c.entry_low)}-{_fmt(c.entry_high)}",
            color="#82a8ff", fontsize=8, ha="right", va="bottom")
    if c.order_block:
        ax.add_patch(Rectangle((max(x(c.sweep_ts) - 3, 0), c.order_block[0]), right - x(c.sweep_ts) + 3,
                               c.order_block[1] - c.order_block[0], color="#ff9800", alpha=0.12))
        ax.text(max(x(c.sweep_ts) - 3, 0), c.order_block[0], "OB", color="#ff9800", fontsize=7, va="top")

    # sweep and MSS
    sx = x(c.sweep_ts)
    ax.annotate(f"Liquidity sweep\n({', '.join(c.swept[:2])})", xy=(sx, c.sweep_price),
                xytext=(sx - 12, c.sweep_price + (c.entry - c.stop) * (-1.2 if c.direction == "LONG" else 1.2)),
                color="#f7c948", fontsize=8, arrowprops={"arrowstyle": "->", "color": "#f7c948"})
    mx = x(c.mss_ts)
    ax.hlines(c.mss_level, max(sx - 15, 0), mx, color="#e040fb", lw=1.2)
    ax.text(mx, c.mss_level, f" {c.mss_kind}", color="#e040fb", fontsize=8, va="center")

    # stop and targets
    ax.hlines(c.stop, fx, right, color=DOWN, lw=1.4)
    ax.text(right - 0.5, c.stop, f"SL {_fmt(c.stop)}", color=DOWN, fontsize=8, ha="right",
            va="top" if c.direction == "LONG" else "bottom")
    for k, ((name, p), r) in enumerate(zip(c.targets, c.target_r), 1):
        ax.hlines(p, fx, right, color=UP, lw=1.0, ls=(0, (4, 2)))
        ax.text(right - 0.5, p, f"TP{k} {_fmt(p)} ({r:.1f}R) {name}", color=UP, fontsize=7.5, ha="right",
                va="bottom")

    ax.set_xlim(-1, right)
    prices = [c.stop, c.sweep_price, *[p for _, p in c.targets], df["low"].min(), df["high"].max()]
    span = max(prices) - min(prices)
    ax.set_ylim(min(prices) - span * 0.05, max(prices) + span * 0.07)
    ticks = list(range(0, n, 16))
    ax.set_xticks(ticks, [df["ts"].iat[i].tz_convert("Asia/Dhaka").strftime("%d %H:%M") for i in ticks])
    ax.tick_params(colors=TEXT, labelsize=8)
    ax.grid(color=GRID, lw=0.5)
    for s in ax.spines.values():
        s.set_color(GRID)
    ax.yaxis.tick_right()
    ax.set_title(f"{symbol.split(':')[0]}  15m  —  {c.direction}  (untested ICT setup)  ·  Bangladesh time",
                 color=TEXT, fontsize=11, loc="left")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, facecolor=BG)
    plt.close(fig)
    return path
