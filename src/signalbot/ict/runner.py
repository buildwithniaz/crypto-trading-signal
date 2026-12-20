"""The 24/7 loop: scan after every 1H close, monitor signals every minute, session pre-alerts,
daily and weekly reports. Run with:  uv run python -m signalbot.ict
"""

from __future__ import annotations

import json
import logging
import math
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from signalbot.ict import chart, confluence, messages, monitor, recovery, setup, supertrend, telegram
from signalbot.ict.data import SOURCE, Market, StaleData
from signalbot.ict.sessions import Calendar, active_sessions, dhaka, upcoming_opens
from signalbot.ict.store import Store, iso, parse
from signalbot.ict.structure import structure

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data" / "ict"
STOP_FILE = DATA / "STOP"
log = logging.getLogger("signalbot.ict")

VALID_FOR = timedelta(hours=8)  # entry window for the limit order (2h while the trigger was 15m)
MAX_SAME_SIDE = 3  # correlated exposure cap: open signals in one direction
FUNDING_BLOCK, FUNDING_WARN = 0.001, 0.0003


def trend_text(frames: dict[str, pd.DataFrame]) -> tuple[str, float, str]:
    """(1H trend word, 4h % change, summary) for BTC/ETH context."""
    t1h, _ = structure(frames["1h"], 2)
    t4h, _ = structure(frames["4h"], 2)
    chg = setup.change_4h(frames["trigger"])
    words = {"bull": "bullish", "bear": "bearish", "none": "unclear"}
    return t1h, chg, f"4H {words[t4h]}, 1H {words[t1h]}, {chg:+.2%} last 4h"


class Analyst:
    def __init__(self, market: Market | None = None, store: Store | None = None,
                 transport: telegram.Transport | None = None, calendar: Calendar | None = None) -> None:
        self.market = market or Market()
        self.store = store or Store(DATA / "ict.sqlite")
        self.transport = transport
        self.calendar = calendar or Calendar()
        self.universe: list[str] = []
        self.universe_at: datetime | None = None
        self.last_scan_bar: datetime | None = None
        self.last_reasons: dict[str, int] = {}
        self.last_watches: list[tuple[str, setup.Watch]] = []
        self.last_scanned = 0
        self.btc_text = "n/a"
        self.frames: dict[str, pd.DataFrame] = {}
        self.skipped = 0
        self.st_bar: datetime | None = None
        # Recovery: when the last good scan ran, and whether this run has just started.
        self.state_dir = DATA
        self.last_good: datetime | None = None
        self.alive_until: datetime | None = None
        self.at_startup = False

    def resume(self, state_dir: Path) -> None:
        """Read when the previous run last scanned and was last alive, before the heartbeat is overwritten."""
        self.state_dir = state_dir
        self.alive_until = recovery.read_time(state_dir / "heartbeat.txt")
        self.last_good = recovery.read_time(state_dir / "last_scan.txt") or self.alive_until
        self.at_startup = True

    def recovered(self, now: datetime) -> None:
        """After a good scan: report the gap if two or more scans were missed, then remember this scan."""
        start = self.last_good
        if start is not None and now - start > recovery.GAP and self.store.flag(f"recovery|{iso(start)}", now):
            rows = recovery.signals_touched(self.store.all_signals(None), start)
            text = recovery.report(start, now, alive_until=self.alive_until, at_startup=self.at_startup,
                                   signals=rows, frames=self.frames, btc_text=self.btc_text,
                                   scanned=self.last_scanned, skipped=self.skipped)
            self.store.queue(f"recovery|{iso(start)}", "recovery", text, now)
            log.warning("recovery report queued: gap since %s", iso(start))
        self.last_good, self.at_startup = now, False
        (self.state_dir / "last_scan.txt").write_text(iso(now))

    # ---------- scanning ----------
    def scan(self, now: datetime) -> bool:
        """True if the scan had fresh BTC data, so the market was really checked."""
        if self.universe_at is None or now - self.universe_at > timedelta(hours=6):
            self.universe = self.market.universe(50)
            self.universe_at = now
            log.info("universe: %d coins", len(self.universe))
        self.calendar.refresh(now)
        snaps = {}
        for sym in self.universe:
            try:
                snaps[sym] = self.market.snapshot(sym, now)
            except StaleData as error:
                log.warning("stale, skipped: %s", error)
            except Exception as error:  # noqa: BLE001
                log.warning("data error %s: %s", sym, type(error).__name__)
        btc = snaps.get("BTC/USDT:USDT")
        eth = snaps.get("ETH/USDT:USDT")
        if btc is None:
            log.error("BTC data missing or stale: no signals this scan")
            return False
        self.frames = {s: snap.frames["trigger"] for s, snap in snaps.items()}
        self.skipped = len(self.universe) - len(snaps)
        btc_t1h, btc_chg, self.btc_text = trend_text(btc.frames)
        eth_text = trend_text(eth.frames)[2] if eth else "n/a"
        blocking = self.calendar.blocking(now)
        news_text = (
            "unknown (calendar unavailable)" if not self.calendar.known
            else f"BLOCK: {blocking.title} at {dhaka(blocking.at)}" if blocking
            else "no high-impact USD event within the next 45 min"
        )
        reasons: dict[str, int] = {}
        watches: list[tuple[str, setup.Watch]] = []
        open_rows = self.store.open_signals()
        open_syms = {r["symbol"] for r in open_rows}
        side_count = {"LONG": sum(r["direction"] == "LONG" for r in open_rows),
                      "SHORT": sum(r["direction"] == "SHORT" for r in open_rows)}
        found = []
        for sym, snap in snaps.items():
            try:
                results = setup.analyse(snap.frames)
            except Exception:  # noqa: BLE001
                log.exception("analysis failed for %s", sym)
                continue
            for res in results:
                if res.watch:
                    watches.append((sym, res.watch))
                if res.candidate:
                    found.append((sym, snap, res.candidate))
            if not any(r.candidate or r.watch for r in results):
                # One reason per coin: the side that matches the 4H trend is the one that matters.
                why = next((r.reason for r in results if r.reason != "4H bias conflict"), "4H bias conflict")
                reasons[why] = reasons.get(why, 0) + 1
        watches.sort(key=lambda x: x[1].distance_atr)
        self.last_reasons, self.last_watches, self.last_scanned = reasons, watches, len(snaps)

        for sym, snap, c in sorted(found, key=lambda x: -x[2].best_r):
            key = f"{sym}|{c.direction}|{c.sweep_ts.isoformat()}"
            if self.store.has_setup(key):
                continue
            why = None
            d = 1 if c.direction == "LONG" else -1
            if sym in open_syms:
                why = "already an open signal on this coin"
            elif side_count[c.direction] >= MAX_SAME_SIDE:
                why = f"already {MAX_SAME_SIDE} open {c.direction} signals (correlated risk)"
            elif blocking:
                why = f"news: {blocking.title}"
            elif sym != "BTC/USDT:USDT" and btc_t1h == ("bear" if d == 1 else "bull") and btc_chg * d < -0.01:
                why = "BTC moving hard against the trade"
            elif snap.funding is not None and snap.funding * d >= FUNDING_BLOCK:
                why = "extreme funding on the same side (crowded)"
            if why:
                log.info("NO TRADE %s %s: %s", sym, c.direction, why)
                reasons[why] = reasons.get(why, 0) + 1
                continue
            self.publish(sym, snap, c, now, btc_text=self.btc_text, eth_text=eth_text, news_text=news_text)
            open_syms.add(sym)
            side_count[c.direction] += 1
        log.info("scan done: %d coins, %d candidates, %d watches, reasons=%s",
                 len(snaps), len(found), len(watches), reasons)
        return True

    # ---------- SuperTrend strategy (WATCH ONLY: separate signals, limits and reports) ----------
    def supertrend_tick(self, now: datetime) -> None:
        """Once per 4h close: decide flips and new stops for open ST trades, then look for new signals."""
        st = supertrend
        bar = now.replace(hour=now.hour - now.hour % 4, minute=0, second=0, microsecond=0)
        if self.st_bar == bar or now - bar < timedelta(seconds=20) or not self.universe:
            return
        self.st_bar = bar
        open_rows = self.store.open_signals(st.STRATEGY) + self.store.open_signals(st.SHADOW)
        coins = self.universe[:st.COINS]
        inds: dict[str, pd.DataFrame] = {}
        for sym in dict.fromkeys(coins + [r["symbol"] for r in open_rows]):
            try:
                ind = st.indicators(self.market.candles_uncached(sym, "4h", st.BARS, now))
            except Exception as error:  # noqa: BLE001
                log.warning("supertrend data %s: %s", sym, type(error).__name__)
                continue
            if ind["close_ts"].iat[-1] == pd.Timestamp(bar):
                inds[sym] = ind
            else:
                log.warning("supertrend %s: newest 4h candle is not the one that just closed", sym)
        stops = []
        for row in open_rows:
            if row["symbol"] not in inds:
                continue  # its tracking waits at this 4h close until the data comes back
            decs = st.decisions(row, inds[row["symbol"]])
            if not decs:
                continue
            det = json.loads(row["details"])
            det["bars"] = det.get("bars", []) + decs
            det["decided_to"] = decs[-1][0]
            self.store.update_signal(row["id"], details=json.dumps(det, default=str))
            if row["strategy"] == st.STRATEGY and not any(d[1] for d in decs) and decs[-1][2] is not None:
                stops.append((row["symbol"], row["direction"], decs[-1][2]))
        if stops:
            self.store.queue(f"st-stops|{iso(bar)}", "update", st.stops_text(stops, bar), now)
        if now - bar > st.ENTRY_LATE:
            log.warning("supertrend: 4h data too late for new entries")
            return
        open_coins = {r["symbol"] for r in open_rows}
        side_count = {s: sum(r["direction"] == s for r in open_rows if r["strategy"] == st.STRATEGY)
                      for s in ("LONG", "SHORT")}
        found = 0
        for sym in coins:
            ind = inds.get(sym)
            if ind is None or not ind["sig"].iat[-1] or sym in open_coins:
                continue
            side = int(ind["sig"].iat[-1])
            direction = "LONG" if side == 1 else "SHORT"
            atr = float(ind["atr"].iat[-1])
            if not math.isfinite(atr) or atr <= 0 or self.store.has_setup(st.setup_key(sym, direction, bar)):
                continue
            try:
                px = self.market.open_at(sym, bar) or self.market.last_price(sym)
            except Exception as error:  # noqa: BLE001
                log.warning("supertrend price %s: %s", sym, type(error).__name__)
                continue
            strategy = st.SHADOW if side_count[direction] >= st.MAX_SAME_SIDE else st.STRATEGY
            row = st.new_signal(sym, side, bar, px, atr, strategy, SOURCE, self.btc_text, now)
            sid = self.store.add_signal(row)
            found += 1
            open_coins.add(sym)
            if strategy == st.STRATEGY:
                side_count[direction] += 1
                caption, detail = st.signal_text(row, now)
                self.store.queue(f"sig{sid}", "signal", caption, now)
                self.store.queue(f"sig{sid}-detail", "detail", detail, now, reply_key=f"sig{sid}")
            log.info("SUPERTREND %s %s %s entry %.6g stop %.6g", strategy, sym, direction, row["entry"], row["stop"])
        log.info("supertrend scan done: %d coins, %d new, %d open", len(inds), found, len(open_rows))

    def publish(self, sym, snap, c: setup.Candidate, now, *, btc_text, eth_text, news_text) -> None:
        f15 = snap.frames["trigger"]
        price = self.market.last_price(sym)
        d = 1 if c.direction == "LONG" else -1
        if (price - c.stop) * d <= 0 or (price - c.targets[0][1]) * d >= 0:
            log.info("skip %s: live price already beyond stop or TP1", sym)
            return
        ctx = messages.Context(
            funding=snap.funding, oi_change_4h=snap.oi_change_4h,
            price_change_4h=setup.change_4h(f15),
            btc=btc_text, eth=eth_text, news=news_text, price=price, sessions=active_sessions(now),
        )
        if snap.funding is not None and snap.funding * d >= FUNDING_WARN:
            ctx.warnings.append("Funding is high on your side: the trade is crowded.")
        if c.bias_1d != c.bias_4h:
            ctx.warnings.append(f"Daily trend is {c.bias_1d}: lower conviction.")
        valid_until = now + VALID_FOR
        key = f"{sym}|{c.direction}|{c.sweep_ts.isoformat()}"
        stamp = now.strftime("%Y%m%d%H%M")
        png = chart.draw(sym, f15, c, DATA / "charts" / f"{sym.split('/')[0]}_{c.direction}_{stamp}.png")
        caption, detail = messages.final_signal(sym, c, ctx, now, valid_until)
        sid = self.store.add_signal({
            "setup_key": key, "symbol": sym, "direction": c.direction, "created_at": iso(now),
            "data_ts": iso(c.data_ts.to_pydatetime()), "source": SOURCE,
            "entry_low": min(c.entry_low, c.entry_high), "entry_high": max(c.entry_low, c.entry_high),
            "entry": c.entry, "stop": c.stop, "targets": c.targets, "status": "pending",
            "valid_until": iso(valid_until), "stop_now": c.stop, "checked_to": iso(now.replace(second=0, microsecond=0)),
            "details": {"checklist": c.checklist, "swept": c.swept, "target_r": c.target_r,
                        "funding": snap.funding, "oi_change_4h": snap.oi_change_4h, "price": price,
                        "btc": btc_text, "news": news_text, "chart": str(png), "notes": snap.notes},
        })
        self.store.queue(f"sig{sid}", "signal", caption, now, photo=str(png))
        self.store.queue(f"sig{sid}-detail", "detail", detail, now, reply_key=f"sig{sid}")
        self.add_extras(sid, sym, now, f15, snap.frames, c.direction, c.entry, snap.funding, snap.oi_change_4h)
        log.info("SIGNAL %s %s entry %.6g stop %.6g", sym, c.direction, c.entry, c.stop)

    # ---------- extra confirmations (information only, never decide a signal) ----------
    def add_extras(self, sid: int, sym: str, now: datetime, trigger: pd.DataFrame, frames: dict,
                   direction: str, entry: float, funding: float | None, oi: float | None) -> None:
        try:
            inp = confluence.Inputs(trigger=trigger, h1=frames.get("trigger"), h4=frames.get("4h"),
                                    funding=funding, oi_change_4h=oi)
            for name, tf, n in (("m15", "15m", 200), ("m5", "5m", 200)):
                try:
                    setattr(inp, name, self.market.candles(sym, tf, n, now))
                except Exception as error:  # noqa: BLE001
                    inp.notes.append(f"{tf} unavailable ({type(error).__name__})")
            try:
                inp.d1_long = self.market.daily_history(sym, now)
            except Exception as error:  # noqa: BLE001
                inp.notes.append(f"long daily history unavailable ({type(error).__name__})")
            try:
                inp.taker = self.market.taker_volume(sym, now)
            except Exception as error:  # noqa: BLE001
                inp.notes.append(f"taker volume unavailable ({type(error).__name__})")
            items = confluence.compute(inp, direction, entry)
            row = self.store.db.execute("SELECT details FROM signals WHERE id=?", (sid,)).fetchone()
            details = json.loads(row["details"])
            details["extras"] = confluence.summary(items, direction)
            self.store.update_signal(sid, details=json.dumps(details, default=str))
            body = confluence.text(items, direction, messages.coin(sym))
            if inp.notes:
                body += "\nMissing data: " + "; ".join(inp.notes)
            self.store.queue(f"sig{sid}-extras", "detail", body, now, reply_key=f"sig{sid}")
        except Exception:  # noqa: BLE001 - extras must never stop or delay a signal
            log.exception("extra confirmations failed for %s", sym)

    # ---------- monitoring ----------
    def monitor(self, now: datetime) -> None:
        for row in self.store.open_signals(None):
            st = row["strategy"] in (supertrend.STRATEGY, supertrend.SHADOW)
            since = parse(row["checked_to"])
            try:
                candles = self.market.candles_since(row["symbol"], "1m", since, now)
            except Exception as error:  # noqa: BLE001
                log.warning("monitor fetch failed %s: %s", row["symbol"], type(error).__name__)
                continue
            candles = candles[candles["ts"] >= pd.Timestamp(since)]
            changed, events = (supertrend.step if st else monitor.step)(row, candles)
            if changed:
                self.store.update_signal(row["id"], **changed)
            if row["strategy"] == supertrend.SHADOW:
                continue  # tracked silently
            for k, ev in enumerate(events):
                say = supertrend.update_text if st else messages.update
                text = recovery.late_note(ev.at, now) + say(row["symbol"], row["direction"], ev.what, ev.extra)
                self.store.queue(f"sig{row['id']}-ev-{iso(now)}-{k}", "update", text, now, reply_key=f"sig{row['id']}")

    # ---------- session pre-alerts and reports ----------
    def prealerts(self, now: datetime) -> None:
        if not self.last_scanned:
            return  # nothing scanned yet since starting: no setups to report
        for s, opens in upcoming_opens(now, timedelta(minutes=40)):
            if opens - now < timedelta(minutes=20):
                continue
            if not self.store.flag(f"pre|{s.name}|{opens.date()}", now):
                continue
            news = [f"{e.title} {dhaka(e.at)}" for e in self.calendar.next_events(now)]
            text = messages.prealert(s.name, opens, self.last_watches, self.last_reasons,
                                     self.last_scanned, news, self.btc_text)
            self.store.queue(f"pre|{s.name}|{opens.date()}", "prealert", text, now)

    def reports(self, now: datetime) -> None:
        local = now + timedelta(hours=6)
        if local.hour == 7 and self.store.flag(f"daily|{local.date()}", now):
            start = now - timedelta(days=1)
            self.store.queue(f"daily|{local.date()}", "daily", self.summary("📊 Daily summary (last 24h)",
                             self.store.signals_between(start, now)), now)
        if local.hour == 7 and local.weekday() == 0 and self.store.flag(f"weekly|{local.date()}", now):
            self.store.queue(f"weekly|{local.date()}", "weekly", self.summary(
                "📈 Weekly performance (all signals so far, live only)", self.store.all_signals()), now)
        # The SuperTrend strategy is reported on its own, never mixed into the ICT numbers.
        st = supertrend
        if local.hour == 7 and self.store.flag(f"st-daily|{local.date()}", now):
            start = now - timedelta(days=1)
            self.store.queue(f"st-daily|{local.date()}", "daily", st.summary(
                "📈 SuperTrend daily summary (last 24h)", self.store.signals_between(start, now, st.STRATEGY),
                self.store.signals_between(start, now, st.SHADOW)), now)
        if local.hour == 7 and local.weekday() == 0 and self.store.flag(f"st-weekly|{local.date()}", now):
            self.store.queue(f"st-weekly|{local.date()}", "weekly", st.summary(
                "📈 SuperTrend weekly performance (all signals so far, live only)",
                self.store.all_signals(st.STRATEGY), self.store.all_signals(st.SHADOW)), now)

    @staticmethod
    def summary(title: str, rows) -> str:
        closed = [r for r in rows if r["status"] == "closed"]
        cancelled = [r for r in rows if r["status"] == "cancelled"]
        open_ = [r for r in rows if r["status"] in ("pending", "active")]
        lines = [title, messages.LABEL, "",
                 f"Signals: {len(rows)}  |  closed trades: {len(closed)}  |  cancelled/expired: {len(cancelled)}  |  open: {len(open_)}"]
        if closed:
            rs = [r["result_r"] for r in closed]
            wins = [x for x in rs if x > 0]
            losses = [-x for x in rs if x < 0]
            pf = sum(wins) / sum(losses) if losses else math.inf
            lines.append(f"Expectancy: {sum(rs) / len(rs):+.2f}R per trade  |  total {sum(rs):+.2f}R  |  "
                         f"profit factor {pf:.2f}  |  win rate {len(wins) / len(rs):.0%}")
            for k in (1, 2, 3):
                lines.append(f"TP{k} hit rate: {sum(r['tp_hits'] >= k for r in closed) / len(closed):.0%}")
            for side in ("LONG", "SHORT"):
                sr = [r["result_r"] for r in closed if r["direction"] == side]
                if sr:
                    lines.append(f"{side}: {len(sr)} trades, {sum(sr) / len(sr):+.2f}R avg")
            if len(closed) < 30:
                lines.append(f"\nOnly {len(closed)} closed trades: far too few to judge. Need 30+, ideally 100.")
        for r in rows[-10:]:
            res = f"{r['result_r']:+.2f}R" if r["result_r"] is not None else r["status"]
            lines.append(f"• {messages.coin(r['symbol'])} {r['direction']} {dhaka(parse(r['created_at']))}: {res}")
        return "\n".join(lines)

    # ---------- loop ----------
    def tick(self, now: datetime) -> None:
        bar = now.replace(minute=0, second=0, microsecond=0)  # one scan per 1H close
        good = False
        if self.last_scan_bar != bar and now - bar >= timedelta(seconds=20):
            self.last_scan_bar = bar
            t0 = time.monotonic()
            try:
                good = self.scan(now)
            except Exception:  # noqa: BLE001
                log.exception("scan failed")
            log.info("scan took %.0fs", time.monotonic() - t0)
        try:
            self.supertrend_tick(now)  # before the monitor, so a new 4h decision is applied in this tick
        except Exception:  # noqa: BLE001
            log.exception("supertrend scan failed")
        self.prealerts(now)  # every tick: an hourly scan could miss the 20-40 minute window
        try:
            self.monitor(now)
        except Exception:  # noqa: BLE001
            log.exception("monitor failed")
        if good:
            try:
                self.recovered(now)  # after the monitor, so signal updates from the gap are in the report
            except Exception:  # noqa: BLE001
                log.exception("recovery report failed")
        self.reports(now)
        telegram.flush(self.store, self.transport)
        (DATA / "heartbeat.txt").write_text(iso(now))


def main() -> None:
    load_dotenv(ROOT / ".env")
    DATA.mkdir(parents=True, exist_ok=True)
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(ROOT / "logs" / "ict-analyst.log", encoding="utf-8"), logging.StreamHandler()],
    )
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)  # httpx logs URLs, which hold the token
    analyst = Analyst(transport=telegram.from_env())
    analyst.resume(DATA)
    now = datetime.now(UTC)
    analyst.store.queue(f"start|{iso(now)}", "status",
                        "🤖 ICT analyst started. Scanning the top 50 Binance futures coins + BTC/ETH every hour, on 1H candles.\n"
                        "📈 Also tracking SuperTrend (top 20 coins, 4h candles) as a separate WATCH-ONLY signal.\n"
                        + messages.LABEL, now)
    STOP_FILE.unlink(missing_ok=True)
    while not STOP_FILE.exists():
        start = time.monotonic()
        analyst.tick(datetime.now(UTC))
        time.sleep(max(5.0, 30.0 - (time.monotonic() - start)))
    log.info("stop file found: exiting")
