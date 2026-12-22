# Measurements (local, this build session)

Setup from kit: bars-replay/v1, 7 symbols, hourly, $10,000 paper, long only,
max weight 25%/symbol, 10 bps fee + 5 bps slippage/side + pool impact,
guardrails >=8 trades and max drawdown <=25%, prize needs beating
buy-and-hold. Dev window 136 bars, all symbols down (-2.9% to -14.7%);
final is an unseen 72-bar window after the deadline.

Method: `research.py` replicates the fill model in floats (next-open fills,
fee/slippage/impact, sell proceeds never fund same-reply buys, flatten at
last close); validated: simulator dev PnL -199 vs official grade-local
-198.85 USDC. Variants scored on (1) full dev, (2) overlapping 72-bar
sub-windows (starts every 4 bars, fresh capital), excess vs buy-and-hold,
(3) block-bootstrap 72-bar paths (return vectors resampled in blocks,
demeaned, imposed drift -0.08%/0/+0.08% per hour, 60 paths each), plus
robustness at other seeds/block lengths (`final_check.txt`).

Findings (raw logs trials1-8.txt):
- Per-symbol EMA/momentum gates and hard top-k rotation churned: 60-200
  trades, excess -50 to -950 in 72h windows. Rejected.
- Slow regime-scaled exposure (alpha 0.25, 3% churn) was best on dev/72h
  (excess +203, win 76%) but is mostly low beta: bootstrap up-drift PnL
  only +175 vs buy-and-hold +573, excess -398.
- Chosen two-speed hybrid (decisive |median momentum z|>0.7 -> 85% of the
  way to 95%/5% exposure; otherwise 15% drift; gentle score/inverse-vol
  tilt; 25% initial; checks every 6 bars from bar 9): dev -199, 72h
  sub-window mean PnL -91, excess +181 vs buy-and-hold, win 76%;
  bootstrap excess +342/-70/-239 across down/flat/up drifts (seed 11,
  block 6), and -18/-7/+11 mean excess across three seed/block settings
  vs -92/-42/+13 for the slow low-beta variant. It keeps materially more
  upside participation (+334 up-drift PnL) while retaining most of the
  downside protection. Parameters are mid-range, not dev-optimal.

Official grade-local (dev, process driver): net PnL -198.85 USDC vs
buy-and-hold about -869 USDC (simulator), 18 trades, max drawdown 2.16%,
fees 4.80 USDC, 0 rejected, guardrails met, reproduced byte for byte.

Caveat: in a strong 3-day rally this bot will likely trail buy-and-hold
(signal lag + costs + <100% exposure); in flat/down tapes it has a wide
measured margin. Bootstrap paths inherit dev volatilities/correlations.
