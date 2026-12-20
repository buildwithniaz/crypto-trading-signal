# Live observation plan: H3, H3-fast and T6

**Status:** approved by the user on 3 December 2026 (decisions 1-7, plus H3-fast). This
file is committed by itself, **before any code for these strategies is written**.
Observation hasn't started. The user must agree before it does.

These signals are **only for watching**. Nobody buys or sells, and no money is used.
Every signal and update starts with:

> 🔭 LIVE SIGNAL — OBSERVE ONLY

The label only comes off with a passing promotion record **and** the user's approval
(`bot/promotion.py`, unchanged). **It can't come off for these strategies under the
current rules,** whatever observation shows. H3 and H3-fast never passed development:
H3 failed, and H3-fast wasn't tested. Decision 6 doesn't allow paper trading after a
failed development test. T6 has never had a development test.

**Expect weak results.** H3's one real-data test averaged -0.022R per trade after costs
and failed the random-entry test (p = 0.89). H3-fast is a new, **untested** variant. T6
is new, but close to H2, which round 2 rejected. Observation shows how these behave
live. It can't prove that any of them works.

## Rules that apply to all three

- **Data:** the collector's closed 15m candles from Binance USDT-margined perpetuals
  (`binanceusdm`). 4h and 6h bars are built from them, aligned to UTC, and need every 15m
  candle. Stale or missing data means no signal.
- **Coins:** the latest saved watchlist, by rank. It must be at most 26 hours old.
  TAO, SOL, LINK and SUI count only if they have a rank, because they were added to the
  watchlist with hindsight.
- **Entry:** the open of the first full 1m candle after the message arrives, within 15
  minutes of the signal. Otherwise the signal is cancelled. The backtest's 0.2R cost
  limit is checked again at entry.
- **Prices:** verified closed 1m candles only, as in `docs/telegram-bot.md`. If a check
  fails, there's no update.
- **Costs:** estimated fees and slippage, plus actual funding rates, as in the bot's
  existing tracking.
- **1R** is the starting stop distance from the estimated fill.
- **Moving stops** apply from the next 1m candle, never the one that set them. They're
  saved and shown in `/open`, but don't send messages.
- **If a candle reaches the stop and also gaps past it,** the worse price is used.
- **Each strategy has its own limits,** so one can't block another.

## H3: 4h channel breakout (as pre-registered in round 2)

Variant **60bar-5atr-top10**, the "final variant" chosen by round 2's fixed rule from
the 6 months before the holdout (`docs/phase-2-round-2-h1-h3-report.md`). It uses round
2's signal code from commit `2f58b7c` unchanged (`setups/slow.py`, `find_trends`).

- **Signal:** a 4h close is above the highest high of the previous 60 bars (10 days),
  not counting the current bar, and the previous close wasn't above its own channel.
  Shorts use the opposite rule. All the bars needed must exist.
- **Coins:** watchlist ranks 1-10.
- **Market conditions:** trend-up, trend-down or range, in both directions. No trades
  in unknown or chaos conditions. Altcoin longs are blocked when BTC is trending down.
- **Stop:** it starts 5 × the signal's 4h ATR(14) from the signal close. At each 4h
  boundary after entry, it can move to the best close at a 4h boundary since the signal
  (including the signal close), minus 5 × the signal's ATR. It never moves back. Each
  close is the close of the 1m candle that ends at that boundary. A missing close leaves
  the stop unchanged.
- **Stop distance check:** at the expected entry price, the stop must be 4.5 to 5.5 ATR
  away.
- **Exit:** at the stop, or 20 days after entry, at the next open. If trading stops for
  24 hours, the result is unresolved.
- **Limits (from the backtest):** at most 5 open or waiting signals, 3 in one direction
  and 1 per coin. Higher past volume goes first.

## H3-fast: a faster H3 (new, untested)

**Exactly the same as H3, except:**

- a **30-bar (5-day)** channel, from the same `channel` calculation
- watchlist **ranks 1-20**

Same 5 ATR stop, 20-day limit, market conditions, stop distance check and limits. It has
its own limits, separate from H3's. It was never backtested.

## T6: 6h trend portfolio (new)

Inspired by AdaptiveTrend (arXiv 2602.11708, a preprint that hasn't been peer reviewed).
**Every setting is fixed.** Nothing is tuned during observation, unlike the paper.

| Setting | Value |
|---|---|
| Bars | 6h, closing at 00, 06, 12 and 18 UTC. All 24 15m candles are needed |
| Coins | Watchlist ranks 1-20 at the rebalance |
| Momentum | The last 6h close / the 6h close 120 bars (30 days) earlier - 1. Missing values mean the coin can't be picked |
| Rebalance | Every Monday at 00:00 UTC, using the 6h bar that just closed |
| Picks | Long the 5 coins with the highest momentum above 0. Short the 3 with the lowest momentum below 0. Ties go to the better watchlist rank |
| Weights | Longs share 70% equally, and shorts share 30% equally. Total exposure is at most 1x. Weights are only for the portfolio record |
| Stop | 2.5 × the 6h ATR(14) at entry, from the entry price. At each 6h close, it can move to the best 6h close since entry, minus 2.5 × the entry ATR. It never moves back |
| Exit | At the stop, or at the next rebalance if the coin isn't picked again. A position that's picked again continues, with the same stop |
| Re-entry | A coin that was stopped out isn't re-entered until the next rebalance |
| Regime filter | None, as in the paper. The caps limit how many positions can be open at once |
| Stop distance and cost checks | The stop must be 2.0 to 3.0 ATR away at the expected entry price. The 0.2R cost limit applies |

- **Each position counts as one trade,** in R.
- **Portfolio record:** each trade is sized at 0.5% risk, but capped at its weight.
  This tracks T6's drawdown.
- **Messages:** one message per rebalance lists the picks and weights. Each new position
  has its own entry and exit updates, as replies to that message.

## Claude review

- **Command:** `C:\Users\Eplanet\.local\bin\claude.exe -p`, with:
  - JSON output and a fixed JSON schema
  - only web search and web fetch, so it can't run commands or edit files
  - no MCP servers, no settings files and no saved session
  - permission mode `dontAsk`, in an empty temporary folder
  - **never `--bare`**, because that mode only accepts an API key
- **Login:** `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed first, so it uses
  the user's Pro login.
- **Prompt:** fixed, saved in `config/review_prompt.txt`, and each review records its
  SHA-256 hash. The signal's details are passed as data. The answer must be JSON:
  `decision` (CONFIRM or VETO), `confidence` (0-100), `reason` (one short sentence) and
  `sources` (what it checked).
- **Timing:** the review runs before the signal is sent. Its answer is saved first, then
  included in the message.
- **Limits:**
  - each review has 4 minutes, and at most 2 run at once
  - **10 reviews per UTC day:** H3 first, then H3-fast, then new T6 positions by rank
  - after that, the message says "no review (daily limit)"
  - an error, timeout or invalid answer is saved as "no review"
  - the signal is always sent
- **A veto only marks the signal.** It never changes the signal, blocks it or affects
  the label. Reviews are saved in a table that the bot can only add to.

## How results are judged

Each strategy is judged separately. **Nothing changes during observation.** Any change
to a strategy's rules, the prompt or the limits ends that strategy's observation, and a
new one starts.

- **Length:** at least **13 weeks and 50 closed trades** per strategy, stopping at
  **26 weeks**. With fewer than 50 trades by then, the result is **inconclusive**.
- **A strategy "holds up" only if all of these are true:**
  1. average R above 0 after estimated costs and funding
  2. profit factor of at least 1.2
  3. average R still above 0 without its best coin
  4. maximum drawdown no worse than **15R** for H3 and H3-fast, measured on the running
     total of R. For T6, its portfolio record must drop no more than **15%**.
- **Holding up only means it's worth more research.** It doesn't make a strategy
  tradeable, and it can't remove the label.
- **Unresolved and cancelled signals** are counted and reported, but aren't in the
  averages.
- **Missed time:** every 4h or 6h close missed while the bot was off is logged and
  reported.

### Did Claude's veto help?

Signals are in four groups: all, Claude-confirmed, Claude-vetoed and no review.

- This needs at least **15 vetoed and 15 confirmed** closed trades for a strategy.
  Otherwise it's inconclusive.
- **The veto helped** only if confirmed trades average more R than vetoed ones, **and**
  a 90% bootstrap range for that difference stays above 0. The bootstrap uses 10,000
  resamples within each group, with seed 20261203. Otherwise, the result is "no evidence
  that the veto helped".
- Also reported, but not a pass rule: results by Claude's confidence (below 50, 50-79,
  80 and above), and how often it vetoed.
