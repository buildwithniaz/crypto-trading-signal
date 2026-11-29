"""Report charts, saved as PNG. Each has a matching table in the report."""

from pathlib import Path

import pandas as pd
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

SURFACE = "#fcfcfb"
TEXT = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e6e5e1"
SERIES = "#2a78d6"


def equity_chart(equity: pd.Series, title: str, path: Path) -> None:
    """Equity above, with its drawdown below. Each has its own axis and one series."""
    # Figure is used directly, because pyplot can open windows and leak memory.
    figure = Figure(figsize=(9, 5.2), dpi=130, facecolor=SURFACE, layout="constrained")
    top, bottom = figure.subplots(2, 1, sharex=True, height_ratios=[3, 1.3])
    figure.suptitle(title, x=0.01, ha="left", color=TEXT, fontsize=12, fontweight="bold")

    top.plot(equity.index, equity, color=SERIES, linewidth=2, solid_joinstyle="round")
    top.axhline(equity.iloc[0], color=MUTED, linewidth=1)
    _label(top, "Equity after all costs, including open positions ($)")
    top.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.0f}"))
    top.annotate(
        f"{equity.iloc[-1]:,.0f}",
        (equity.index[-1], equity.iloc[-1]),
        xytext=(6, 0),
        textcoords="offset points",
        va="center",
        color=TEXT,
        fontsize=9,
        annotation_clip=False,
    )

    drawdown = -100 * (1 - equity / equity.cummax())
    bottom.fill_between(equity.index, drawdown, 0, color=SERIES, alpha=0.1, linewidth=0)
    bottom.plot(equity.index, drawdown, color=SERIES, linewidth=2, solid_joinstyle="round")
    _label(bottom, "Drop from the highest equity so far (%)")
    bottom.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}%"))
    locator = AutoDateLocator()
    bottom.xaxis.set_major_locator(locator)
    bottom.xaxis.set_major_formatter(ConciseDateFormatter(locator))

    for axes in (top, bottom):
        axes.set_facecolor(SURFACE)
        axes.grid(axis="y", color=GRID, linewidth=1)
        axes.set_axisbelow(True)
        axes.tick_params(colors=MUTED, labelsize=9, length=0)
        axes.spines[["top", "right", "left"]].set_visible(False)
        axes.spines["bottom"].set_color(GRID)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Without the software version, so the same data gives the same image.
    figure.savefig(path, facecolor=SURFACE, metadata={"Software": None})


def _label(axes, text: str) -> None:  # noqa: ANN001
    axes.set_title(text, loc="left", color=MUTED, fontsize=9)
