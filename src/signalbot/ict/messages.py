"""Telegram texts. Plain text only. Times in Bangladesh time (UTC+6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from signalbot.ict.sessions import dhaka
from signalbot.ict.setup import Candidate, Watch

LABEL = "🧪 UNTESTED ICT SETUP — no proven edge yet. Check it yourself; never risk money you need."


def p(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.6g}"


def coin(symbol: str) -> str:
    return symbol.split(":")[0]


@dataclass
class Context:
    """Market context added by the scanner around a candidate."""

    funding: float | None = None
    oi_change_4h: float | None = None
    price_change_4h: float | None = None
    btc: str = "n/a"
    eth: str = "n/a"
    news: str = "unknown"
    warnings: list[str] = field(default_factory=list)
    price: float | None = None
    sessions: list[str] = field(default_factory=list)


def oi_read(oi: float | None, price_chg: float | None) -> str:
    if oi is None or price_chg is None:
        return "not available"
    up_p, up_oi = price_chg >= 0, oi >= 0
    what = {
        (True, True): "price up + OI up: new longs entering",
        (True, False): "price up + OI down: short covering",
        (False, True): "price down + OI up: new shorts entering",
        (False, False): "price down + OI down: longs closing",
    }[(up_p, up_oi)]
    return f"{oi:+.1%} in 4h ({what})"


def final_signal(symbol: str, c: Candidate, ctx: Context, now: datetime, valid_until: datetime) -> tuple[str, str]:
    """Returns (photo caption, full detail text)."""
    arrow = "🟢 LONG" if c.direction == "LONG" else "🔴 SHORT"
    tps = "\n".join(f"{p(px)}   ({r:.1f}R)" for (_, px), r in zip(c.targets, c.target_r, strict=True))
    in_zone = ctx.price is not None and min(c.entry_low, c.entry_high) <= ctx.price <= max(c.entry_low, c.entry_high)
    entry_note = "price is in the zone now" if in_zone else "limit order: wait for price to return"
    caption = (
        f"{coin(symbol)}\n"
        f"{arrow}\n\n"
        f"ENTRY PRICE\n{p(c.entry)}\n"
        f"(zone {p(min(c.entry_low, c.entry_high))} – {p(max(c.entry_low, c.entry_high))})\n\n"
        f"TARGETS\n{tps}\n\n"
        f"S.L\n{p(c.stop)}   ({c.risk_pct:.2%})\n\n"
        f"Valid until {dhaka(valid_until)} · {entry_note}\n"
        f"Now {p(ctx.price)} · sent {dhaka(now)}\n\n"
        f"{LABEL}\nFull analysis in the reply below ⤵️"
    )
    swept = ", ".join(c.swept)
    checklist = "\n".join(f"• {k}: {v}" for k, v in c.checklist.items())
    fund = "n/a" if ctx.funding is None else f"{ctx.funding:+.4%} per 8h"
    warn = ("\n⚠️ " + "\n⚠️ ".join(ctx.warnings)) if ctx.warnings else ""
    detail = (
        f"{coin(symbol)} {c.direction} — analysis\n\n"
        f"Bias: 4H {c.bias_4h}, Daily {c.bias_1d}, 1H {c.trend_1h}\n"
        f"Timeframes: 1D / 4H / 1H" + ("" if c.tf == "1H" else f" / {c.tf.upper()}") + "\n\n"
        f"ICT/SMC story:\n"
        f"1) {c.tf} swept liquidity at {p(c.sweep_price)} ({swept}) and closed back inside.\n"
        f"2) {c.mss_kind}: a {c.tf} close broke {p(c.mss_level)} with {c.displacement_atr:.1f} ATR displacement "
        f"and {c.rvol:.1f}x average volume.\n"
        f"3) The move left a fair value gap {p(min(c.entry_low, c.entry_high))}–{p(max(c.entry_low, c.entry_high))}; "
        f"entry at its midpoint (CE).\n"
        f"4) Entry is in the {'discount' if c.direction == 'LONG' else 'premium'} of the 1H range "
        f"{p(c.range_low)}–{p(c.range_high)} (EQ {p(c.equilibrium)}){' and in OTE' if c.ote else ''}.\n"
        + (f"5) Order block: {p(c.order_block[0])}–{p(c.order_block[1])}\n" if c.order_block else "")
        + "\nWhy these targets (each is resting liquidity):\n"
        + "\n".join(f"TP{k}: {p(px)} — {name}" for k, (name, px) in enumerate(c.targets, 1))
        + f"\n\nInvalidation: price reaching {p(c.stop)}, or TP1 reached before entry (then the signal is cancelled).\n\n"
        f"Futures data:\n• Funding: {fund}\n• Open interest: {oi_read(ctx.oi_change_4h, ctx.price_change_4h)}\n"
        f"• BTC: {ctx.btc}\n• ETH: {ctx.eth}\n• News: {ctx.news}\n"
        f"• Sessions open now: {', '.join(ctx.sessions) or 'none'}\n\n"
        f"Checklist:\n{checklist}\n• BTC direction: Checked\n• Funding: Checked\n• Open interest: "
        f"{'Checked' if ctx.oi_change_4h is not None else 'NOT available'}\n• News risk: "
        f"{'Checked' if ctx.news != 'unknown' else 'NOT available'}\n"
        f"{warn}\n\n"
        f"Costs assumed: 0.05% taker fee + 0.02% slippage each side (R values are after costs).\n"
        f"Position size: risk a fixed small % of your account; size = risk amount ÷ distance to stop.\n"
        f"Data: Binance USDT-M futures, last closed {c.tf} candle {dhaka(c.data_ts.to_pydatetime())} (open time).\n"
        f"Re-check the chart before entering. Nothing is guaranteed."
    )
    return caption, detail


def update(symbol: str, direction: str, what: str, extra: str = "") -> str:
    return f"{coin(symbol)} {direction} — {what}" + (f"\n{extra}" if extra else "")


def prealert(session: str, opens_at: datetime, watches: list[tuple[str, Watch]], reasons: dict[str, int],
             scanned: int, news: list[str], btc: str) -> str:
    lines = [f"⏰ PRE-ALERT — {session} session opens {dhaka(opens_at)}", LABEL, ""]
    if watches:
        lines.append("Developing setups, closest to confirmation first (NOT signals):")
        for sym, w in watches[:6]:
            lines.append(
                f"\n{coin(sym)} — potential {w.direction}\n"
                f"Price {p(w.price)} ({w.distance_atr:.1f} ATR from trigger). Done: 4H bias, liquidity sweep at {p(w.sweep_price)} ({', '.join(w.swept[:2])}).\n"
                f"Pending: {w.tf} close {'above' if w.direction == 'LONG' else 'below'} {p(w.trigger)} (MSS), "
                f"displacement + FVG, R:R check.\nSTATUS: WAIT FOR CONFIRMATION"
            )
    else:
        lines.append(f"NO TRADE right now: none of {scanned} coins has a developing setup.")
    top = sorted(reasons.items(), key=lambda x: -x[1])[:4]
    if top:
        lines.append("\nWhy most coins don't qualify: " + "; ".join(f"{k} ({v})" for k, v in top))
    lines.append(f"\nBTC: {btc}")
    lines.append("High-impact USD news next 24h: " + (", ".join(news) if news else "none listed"))
    lines.append("\nThe scan keeps running every hour, on 1H candles, through the session.")
    return "\n".join(lines)
