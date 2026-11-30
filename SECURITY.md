# Security

## Report a problem privately

**Please don't open a public issue for a security problem.** Use GitHub's private
reporting instead:

1. Go to
   [Report a vulnerability](https://github.com/buildwithniaz/crypto-trading-signal/security/advisories/new).
2. Say what's affected, how to reproduce it and what could happen.
3. **Don't include real passwords, tokens or API keys**, even in a private report.

Only the maintainers and people they invite can see your report. One person maintains
this project in their spare time, so reply times can vary. Please give them a chance
to fix the problem before you share it publicly.

Only the latest version of `main` gets security fixes.

## What to report

- Leaked secrets, or code that could reveal `.env` values
- A way to place orders, move funds or use exchange keys
- A way for the research or read-only database login to get more access than it should
- A way to reach the database from another computer with the default settings
- Unsafe handling of downloaded files
- A risky dependency that affects this project

A wrong backtest result, look-ahead or a way around the holdout checks is a
**research bug**. Please open a normal issue, unless it's also a security problem.

## If you leak a secret

**Change or cancel it straight away.** Removing it from Git isn't enough, because
other people may already have a copy.

## Safe defaults

- The project doesn't need exchange API keys and has no settings for them. **Don't
  add any.**
- Secrets belong only in `.env`, which Git ignores.
- By default, only your own computer can reach the database.
- The CCXT MCP server **does include order, transfer and withdrawal tools**. This
  repo has no keys for them, and `.claude/settings.json` blocks CCXT's 10 tools that
  can make changes. **That block only works in Claude Code.** Never give the server
  exchange keys.
