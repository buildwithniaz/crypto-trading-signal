"""Signal picture in a clean, phone-friendly TradingView style.

Shows: candles, the zone price swept, the MSS line, the FVG entry zone, the order block,
a position box (red = risk to stop, green = reward to the last target), every target and
the stop as tagged price lines on the right axis, and a dashed projected path
(price -> entry -> targets). The path is the plan, not a prediction.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from signalbot.ict.setup import Candidate  # noqa: E402

BG, GRID, TEXT, MUTED = "#ffffff", "#eef0f3", "#131722", "#787b86"
UP, DOWN = "#089981", "#f23645"
ENTRY_C, SL_C, TP_C = "#2962ff", "#f23645", "#089981"
FVG_C, OB_C, SWEEP_C, MSS_C = "#9e9e9e", "#ff9800", "#f7a600", "#9c27b0"


def _fmt(p: float) -> str:
    return f"{p:.6g}"


def _tag(ax, y: float, text: str, color: str) -> None:
    """Coloured price tag on the right axis, like TradingView's."""
    ax.annotate(text, xy=(1.0, y), xycoords=("axes fraction", "data"), xytext=(4, 0),
                textcoords="offset points", va="center", ha="left", fontsize=9, color="white",
                fontweight="bold", bbox={"boxstyle": "square,pad=0.25", "fc": color, "ec": color})


def _spread(tags: list[tuple[float, str]], gap: float) -> list[tuple[float, str, str]]:
    """Tag positions (y, text, colour), moved apart by at least `gap`, keeping the order."""
    items = sorted(((float(y), _fmt(y), c) for y, c in tags), key=lambda t: t[0])
    ys = [t[0] for t in items]
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    shift = (sum(t[0] for t in items) - sum(ys)) / len(ys)  # re-centre around the true prices
    return [(y + shift, t[1], t[2]) for y, t in zip(ys, items, strict=True)]


def _label(ax, x: float, y: float, text: str, color: str, va: str = "center") -> None:
    ax.text(x, y, text, fontsize=8.5, color=color, fontweight="bold", va=va, ha="left",
            bbox={"boxstyle": "round,pad=0.2", "fc": "white", "ec": "none", "alpha": 0.8})


def draw(symbol: str, f15: pd.DataFrame, c: Candidate, path: Path, bars: int = 80) -> Path:
    df = f15.iloc[-bars:].reset_index(drop=True)
    x_of = {t: i for i, t in enumerate(df["ts"])}
    n = len(df)
    box_l, box_r = n + 1, n + 22
    right = box_r + 2
    short = c.direction == "SHORT"
    lo_e, hi_e = sorted((c.entry_low, c.entry_high))
    last_tp = c.targets[-1][1]

    fig, ax = plt.subplots(figsize=(7.2, 9.6), dpi=130)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)

    def x(ts) -> int:
        return x_of.get(ts, 0)

    # candles
    for i, r in df.iterrows():
        col = UP if r["close"] >= r["open"] else DOWN
        ax.vlines(i, r["low"], r["high"], color=col, lw=1.0, zorder=3)
        lo, hi = sorted((r["open"], r["close"]))
        ax.add_patch(Rectangle((i - 0.36, lo), 0.72, max(hi - lo, (r["high"] - r["low"]) * 0.03 + 1e-12),
                               color=col, zorder=3))

    # order block (supply for shorts, demand for longs) and FVG
    sx = x(c.sweep_ts)
    if c.order_block:
        ob_l = max(sx - 3, 0)
        ax.add_patch(Rectangle((ob_l, c.order_block[0]), box_l - ob_l, c.order_block[1] - c.order_block[0],
                               color=OB_C, alpha=0.18, zorder=1))
        # on the side away from the sweep label
        ax.text(ob_l - 0.5, c.order_block[0] if short else c.order_block[1],
                "SUPPLY (OB)" if short else "DEMAND (OB)", fontsize=8.5, color=OB_C, fontweight="bold",
                ha="right", va="top" if short else "bottom", zorder=6,
                bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.85})
    fx = x(c.fvg_ts)
    ax.add_patch(Rectangle((fx, lo_e), box_l - fx, hi_e - lo_e, color=FVG_C, alpha=0.30, zorder=2))
    ax.text(fx - 0.5, (lo_e + hi_e) / 2, "FVG", fontsize=8.5, color="#555555", fontweight="bold",
            ha="right", va="center", zorder=6,
            bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.85})

    # liquidity sweep and MSS
    ax.scatter([sx], [c.sweep_price], s=60, marker="v" if short else "^", color=SWEEP_C, zorder=5)
    ax.annotate("$$$ BSL swept" if short else "$$$ SSL swept", xy=(sx, c.sweep_price),
                xytext=(-10, 8 if short else -8), textcoords="offset points", ha="right",
                va="bottom" if short else "top", fontsize=8.5, color=SWEEP_C, fontweight="bold", zorder=6)
    mx = x(c.mss_ts)
    ax.hlines(c.mss_level, max(sx - 12, 0), mx, color=MSS_C, lw=1.4, zorder=4)
    _label(ax, max(sx - 12, 0), c.mss_level, c.mss_kind, MSS_C, "top" if short else "bottom")

    # position box: risk (red) and reward (green)
    ax.add_patch(Rectangle((box_l, min(c.entry, c.stop)), box_r - box_l, abs(c.stop - c.entry),
                           color=SL_C, alpha=0.22, zorder=1))
    ax.add_patch(Rectangle((box_l, min(c.entry, last_tp)), box_r - box_l, abs(last_tp - c.entry),
                           color=TP_C, alpha=0.16, zorder=1))
    ax.hlines(c.entry, fx, box_r, color=ENTRY_C, lw=1.6, zorder=4)
    ax.hlines(c.stop, box_l, box_r, color=SL_C, lw=1.6, zorder=4)
    for k, (_, p) in enumerate(c.targets, 1):
        ax.hlines(p, box_l, box_r, color=TP_C, lw=1.1, ls=(0, (5, 3)), zorder=4)
        ax.text(box_r - 0.3, p, f"TP{k}", color=TP_C, fontsize=8.5, fontweight="bold", ha="right",
                va="top" if short else "bottom", zorder=6)
    ax.text(box_r - 0.3, c.stop, "SL", color=SL_C, fontsize=8.5, fontweight="bold", ha="right",
            va="bottom" if short else "top", zorder=6)
    ax.text(box_l + 0.3, c.entry, "ENTRY", color=ENTRY_C, fontsize=8.5, fontweight="bold", ha="left",
            va="top" if short else "bottom", zorder=6)

    # projected path: now -> entry -> zigzag through the targets
    px, py = [n - 1, box_l + 2], [df["close"].iat[-1], c.entry]
    step = (box_r - box_l - 4) / max(len(c.targets), 1)
    for k, (_, p) in enumerate(c.targets):
        xk = box_l + 2 + step * (k + 1)
        if k:  # a small pullback between targets
            prev = c.targets[k - 1][1]
            size = min(abs(p - prev) * 0.35, abs(c.entry - c.stop) * 0.5)
            px.append(xk - step * 0.5)
            py.append(prev + size if short else prev - size)
        px.append(xk)
        py.append(p)
    ax.plot(px, py, color=ENTRY_C, lw=1.3, ls=(0, (4, 3)), zorder=5)
    ax.annotate("", xy=(px[-1], py[-1]), xytext=(px[-2], py[-2]),
                arrowprops={"arrowstyle": "-|>", "color": ENTRY_C, "lw": 1.3}, zorder=5)


    # frame
    prices = [c.stop, c.sweep_price, *[p for _, p in c.targets], df["low"].min(), df["high"].max()]
    span = max(prices) - min(prices)
    ax.set_ylim(min(prices) - span * 0.06, max(prices) + span * 0.06)
    # right-axis price tags, pushed apart so they never overlap
    tags = [(df["close"].iat[-1], "#131722"), (c.entry, ENTRY_C), (c.stop, SL_C),
            *[(p, TP_C) for _, p in c.targets]]
    lo, hi = ax.get_ylim()
    for y, text, color in _spread(tags, 0.032 * (hi - lo)):
        _tag(ax, y, text, color)
    ax.set_xlim(-1, right)
    ticks = list(range(0, n, 16))
    ax.set_xticks(ticks, [df["ts"].iat[i].tz_convert("Asia/Dhaka").strftime("%H:%M\n%d %b") for i in ticks])
    ax.yaxis.tick_right()
    ax.tick_params(colors=MUTED, labelsize=8, length=0)
    ax.grid(color=GRID, lw=0.8)
    for s in ax.spines.values():
        s.set_visible(False)

    fig.text(0.03, 0.975, f"{symbol.split(':')[0]}  ·  {c.tf}  ·  {c.direction}", fontsize=15, fontweight="bold",
             color=SL_C if short else TP_C, va="top",
             bbox={"boxstyle": "round,pad=0.35", "fc": "white", "ec": TEXT, "lw": 1.2})
    fig.text(0.03, 0.925, "Untested ICT setup · Bangladesh time · the dashed path is the plan, not a prediction",
             fontsize=8, color=MUTED, va="top")
    fig.subplots_adjust(left=0.02, right=0.84, top=0.90, bottom=0.06)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, facecolor=BG)
    plt.close(fig)
    return path
