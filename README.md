# Decisive-Exposure Hourly Solana Bot

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/ryukaa853/u-anhtan7d123-hourly-solana-trading-c7512e04/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/ryukaa853/u-anhtan7d123-hourly-solana-trading-c7512e04/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04)

Entry for the [Hourly Solana Trading Bot Challenge (Dec 22)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04)
on make.fun (bars-replay/v1, seven Solana assets, hourly bars, $10,000 paper
capital, long only, 25% max weight per symbol, 10 bps fee + 5 bps slippage
plus constant-product pool impact). A placement prize requires beating the
buy-and-hold baseline on the unseen 72-bar final window.

## Strategy

Exposure management dominates selection over three days, and turnover is
expensive, so the bot trades rarely and in two speeds:

- Starts 25% invested, equal weight, before any signal exists.
- From bar 9, every 6 bars, scores each symbol by volatility-normalised
  momentum over 6h and 18h; the median score is the regime signal.
- Decisive regime (|median| > 0.7): moves 85% of the way to 95% exposure
  (up) or 5% (down) in one step.
- Neutral regime: drifts only 15% of the way toward a 70%-centred exposure
  target, ignoring per-symbol changes under 2.5% of equity.
- Composition tilts gently toward stronger scores and lower realised
  volatility; nothing is excluded outright (hard top-k rotation and
  per-symbol EMA gates churned away more in fees/impact than they earned
  in local trials).
- No new buys from bar 66; buys that same-reply sell proceeds cannot fund
  queue to the next bar.

Deterministic: no clock, no randomness, no network. `main.ts` plus the
kit's vendored `vendor/makefun-bars.ts` shim, unchanged.

## Local measurement

Dev window (136 bars) via the kit's `grade-local`: net PnL **-198.85 USDC**
versus buy-and-hold about **-869 USDC**, 18 trades, max drawdown 2.16%,
fees 4.80 USDC, 0 rejected orders, guardrails met, two executions
reproduced byte for byte. Trial families, 72-bar sub-windows and
block-bootstrap checks: [`candidates/measurements.md`](candidates/measurements.md).
