# Crypto AI Signal Bot

## Goal
Signal-only research assistant for 30m/1h crypto setups, delivered to Telegram.
NO live trading in this phase.

## Architecture
1. Quant scanner (deterministic Python) -> candidate setups
2. LLM review (news/event veto + explanation) -> approve/reject
3. Telegram publisher + outcome tracker

## Watchlist
Top 20 by liquidity (dynamic) + TAO, SOL, LINK, SUI (deduplicated).
SILVER/USDT: disabled until the exact exchange/instrument is verified. Never substitute.

## Hard rules
- Never place real orders. Never use exchange keys with trade/withdraw permission.
- Secrets only in .env (gitignored). Never hardcode keys.
- Features use CLOSED candles only (no look-ahead bias).
- Every analysis stores data timestamp + source.
- "No trade" is a valid output. Stale data = no signal.
- Backtests include fees, slippage and funding.
- Judge strategies by expectancy and profit factor, not win rate alone.
- Limit correlated signals (many alt longs = one BTC bet).
- Open interest: use only the verified archive series (never the raw archive), and only readings at or before t - 15 minutes.

## Stack
Python 3.12, uv, ccxt, pandas (indicators are our own code, no pandas-ta),
PostgreSQL + TimescaleDB (Docker), SQLAlchemy, python-telegram-bot, pytest. Dev OS: Windows 11 (use PowerShell-compatible commands).

## Conventions
- Code in src/, tests in tests/. Run `uv run pytest` before finishing a task.
- Small modules, type hints, clear logging.
- Use the Context7 MCP to check current library docs before writing integration code.
- Commit after each working step with a clear message.
- Windows/PowerShell: never use long shell heredocs for multi-line edits. Use the Edit/Write tools or a script file, then verify the change was made.

## Roadmap
1. Data foundation (candles, funding, open interest, DB)
2. Scanner + backtester (regime filter, multi-timeframe, setup types)
3. News/event research + LLM veto layer
4. Telegram bot (signal template, lifecycle updates, audit log)
5. Custom MCP server + scheduled Claude Code reviews
6. Paper trading 4-8 weeks, performance dashboard
7. Controlled release (signal-only)
