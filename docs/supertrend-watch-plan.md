# SuperTrend watch-only signal: plan (2026-12-21, approved by the user)

User decision 2026-12-21: the Playbook strategy is deleted (it failed its backtest, -0.29R; 3 live signals all
cancelled). Its code is in git history (commit dc76588); its old rows stay in the database.

## Why
The walk-forward test (D:\crypto-ict-test\walkforward\RESULTS-wf.md) did NOT pass, but SuperTrend-flip was the
first idea to beat random entries on unseen data (+0.05R per trade in 2024-2025). Live data is the only fresh data
left, so the bot will track it as a separate, watch-only signal type. Nothing about ICT or the Playbook changes.

## What changes in the bot
- New file `src/signalbot/ict/supertrend.py` and tests. Hooks in `runner.py` (scan, monitor, reports, start
  message), an uncached candle fetch in `data.py`, an ST tag in `recovery.py`. ICT rules, limits and reports unchanged.
- `strategy='ST'` in the signals table. ICT and Playbook counts and limits never include ST rows.

## Rules (the chosen setting from the test, unchanged)
- Coins: the first 20 coins of the bot's volume ranking (BTC, ETH, then the top by 24h volume), refreshed every 6h.
  (The test used monthly top-20 lists; this is the closest live version.)
- When: after every 4h close (00/04/08/12/16/20 UTC), at the hourly scan.
- 4h candles: 500 closed candles fetched separately, so the ICT frames and cache are not touched.
- Long: SuperTrend(7, 4) flips up on the closed 4h candle, close > EMA 200, MACD(12,26,9) histogram > 0 and rising.
  Short: the mirror. Only when that coin has no open ST signal.
- Entry: at market. Tracked entry = open of the first 1m candle after the 4h close.
- Stop: entry -/+ 3 x ATR(14) of the signal candle. After each 4h close it is reset to entry -/+ 3 x that candle's
  ATR (it can move both ways, as tested). Checked on 1m candles.
- Exit: the stop, or an opposite SuperTrend flip at a 4h close (tracked at the next 1m open). No target, no time limit.
- No news or funding filter (the test had none).

## Same-direction cap (the user's concern about one big BTC bet)
- At most 3 open ST signals in the same direction get a Telegram signal.
- Signals over the cap are tracked silently as `strategy='ST-SHADOW'` (no messages), so we can still see the
  uncapped result that the test measured.

## Messages
- Label on every ST message: "📈 SUPERTREND — WATCH ONLY. Did not pass testing. Do not trade."
- Signal: coin, direction, entry, stop, "exit when SuperTrend flips", BTC context. One reply with the details.
- Stop changes: one combined message per 4h close listing the new stop of each open ST trade (not one per trade).
- Exit: one reply under the signal with the result in R after costs (0.14% round trip, same as ICT tracking;
  funding is not counted live, like ICT).
- Own daily and weekly summaries ("📈 SuperTrend ..."), with the shadow result on a separate line.
- The extra-confirmations reply is NOT added for ST (keeps it light).

## How we judge it (fixed now)
- Look after 100 closed ST trades (about 3-4 months), or on 2027-06-30, whichever comes first.
- "Holds up" = average R > 0 and profit factor >= 1.10 over all ST + ST-SHADOW trades.
  Even then it is only a candidate for small real use, decided by the user.
- If it is below 0R after 100 trades: remove it.

## Safety
- Bot's own tests only, Telegram mocked. No full test suite, no heavy jobs.
- Restart only via `scripts\stop_ict.ps1`, then the desktop "Start ICT Analyst.cmd" through Explorer.
- Commit on `feat/ict-analyst` locally. No push.
- Memory and handoff updated afterwards.
