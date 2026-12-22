// SPDX-License-Identifier: MIT
// Decisive-exposure hourly Solana bot (bars-replay/v1, long only).
//
// Design, from local trials on the kit dev window (see candidates/):
// exposure management dominates stock selection over a 72-bar final, and
// turnover is expensive (10 bps fee + 5 bps slippage + pool impact per
// side), so this bot trades rarely and in two speeds:
//   * Starts 25% invested, equal weight, before any signal exists.
//   * From bar 9, every 6 bars, scores each symbol by volatility-normalised
//     momentum over 6h and 18h (lookbacks truncated to available history)
//     and takes the median score as the market regime signal.
//   * Decisive regime (|median| > 0.7): move 85% of the way to 95%
//     exposure (up) or 5% (down) in one step, with a lowered per-symbol
//     churn threshold so a small starting position cannot block the move.
//   * Neutral regime: drift only 15% of the way toward a 70%-centred
//     exposure target, ignoring per-symbol changes under 2.5% of equity.
//   * Composition tilts gently (35% of the way per check) toward stronger
//     scores and lower realised volatility; nothing is excluded outright
//     (hard top-k rotation and per-symbol EMA gates churned away more in
//     fees/impact than they earned in every local trial family).
//   * No new buys from bar 66 of the 72-bar final; sales stay allowed.
//   * Buys that same-reply sell proceeds cannot fund queue to the next bar.
// Deterministic: no clock, no randomness, no network, no environment.

import { runBars, type OrderInput } from './vendor/makefun-bars.ts';

const INIT_EXPO = 0.25;
const FIRST_CHECK = 9;
const CHECK_EVERY = 6;
const LOOKBACKS = [6, 18];
const UP_SIG = 0.7;
const DOWN_SIG = -0.7;
const EXPO_UP = 0.95;
const EXPO_DOWN = 0.05;
const A_FAST = 0.85;
const A_SLOW = 0.15;
const EXPO_BASE = 0.7;
const EXPO_SLOPE = 0.4;
const EXPO_MIN = 0.1;
const EXPO_MAX = 0.95;
const A_TILT = 0.35;
const SCORE_W = 0.4;
const INV_VOL = 0.4;
const CHURN = 0.025;
const MAX_WEIGHT = 0.24;
const NO_BUY_FROM = 66;
const MAX_SLIPPAGE_BPS = 10_000;

const closes = new Map<string, number[]>();
const pendingBuys = new Map<string, bigint>();

function median(xs: number[]): number {
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 === 1 ? s[m] : (s[m - 1] + s[m]) / 2;
}

function realisedVol(h: number[]): number {
  const rets: number[] = [];
  for (let i = Math.max(1, h.length - 24); i < h.length; i++) {
    rets.push(Math.log(h[i] / h[i - 1]));
  }
  if (rets.length <= 2) return 0.01;
  const mean = rets.reduce((a, b) => a + b, 0) / rets.length;
  const vol = Math.sqrt(rets.reduce((a, b) => a + (b - mean) ** 2, 0) / rets.length);
  return vol > 0 ? vol : 0.01;
}

await runBars({
  onBatch(state, batch) {
    for (const bar of batch.bars) {
      const scale = state.symbols.get(bar.symbol)?.price_scale ?? 0;
      const list = closes.get(bar.symbol) ?? [];
      list.push(Number(BigInt(bar.c)) / 10 ** scale);
      closes.set(bar.symbol, list);
    }
    if (state.warmingUp) return [];

    const t = state.seq - state.warmupBars;
    const symbols = [...state.symbols.keys()].sort();
    const equity = Number(state.equity);
    if (equity <= 0) return [];
    const minNotional = BigInt(state.hello.fees.min_notional_quote_units);
    const weightOf = (symbol: string): number =>
      Number(state.value(symbol, state.positions.get(symbol)?.qty ?? 0n)) / equity;

    let targets: Map<string, number> | null = null;
    if (t === 0) {
      targets = new Map(symbols.map((s) => [s, INIT_EXPO / symbols.length]));
    } else if (t >= FIRST_CHECK && (t - FIRST_CHECK) % CHECK_EVERY === 0) {
      const scores = new Map<string, number>();
      const vols = new Map<string, number>();
      for (const symbol of symbols) {
        const h = closes.get(symbol) ?? [];
        const vol = realisedVol(h);
        vols.set(symbol, vol);
        let score = 0;
        for (const lookback of LOOKBACKS) {
          const l = Math.min(lookback, h.length - 1);
          if (l >= 1) score += Math.log(h[h.length - 1] / h[h.length - 1 - l]) / (vol * Math.sqrt(l));
        }
        scores.set(symbol, score / LOOKBACKS.length);
      }
      const med = median(symbols.map((s) => scores.get(s) ?? 0));
      const cur = symbols.reduce((a, s) => a + weightOf(s), 0);
      const decisive = med > UP_SIG || med < DOWN_SIG;
      const expo = med > UP_SIG
        ? EXPO_UP
        : med < DOWN_SIG
          ? EXPO_DOWN
          : Math.max(EXPO_MIN, Math.min(EXPO_MAX, EXPO_BASE + EXPO_SLOPE * med));
      const a = decisive ? A_FAST : A_SLOW;
      const newTotal = cur + a * (expo - cur);

      const raw = new Map<string, number>();
      let rawTotal = 0;
      for (const symbol of symbols) {
        const tilt = Math.exp(SCORE_W * Math.max(-2, Math.min(2, (scores.get(symbol) ?? 0) - med)));
        const r = (0.008 / (vols.get(symbol) ?? 0.01)) ** INV_VOL * tilt;
        raw.set(symbol, r);
        rawTotal += r;
      }
      const comp = new Map<string, number>();
      let compTotal = 0;
      for (const symbol of symbols) {
        const desired = (raw.get(symbol) ?? 0) / rawTotal;
        const c = cur > 1e-6
          ? weightOf(symbol) / cur + A_TILT * (desired - weightOf(symbol) / cur)
          : desired;
        comp.set(symbol, c);
        compTotal += c;
      }
      const churn = decisive ? Math.min(CHURN, Math.abs(newTotal - cur) / 14 + 0.002) : CHURN;
      targets = new Map();
      for (const symbol of symbols) {
        const w = weightOf(symbol);
        let tgt = Math.min(MAX_WEIGHT, (newTotal * (comp.get(symbol) ?? 0)) / compTotal);
        if (t >= NO_BUY_FROM && tgt > w) tgt = w;
        if (Math.abs(tgt - w) < churn) tgt = w;
        targets.set(symbol, tgt);
      }
    }

    const orders: OrderInput[] = [];
    let cashLeft = state.cash;

    for (const symbol of symbols) {
      const queued = pendingBuys.get(symbol) ?? 0n;
      if (queued <= 0n) continue;
      pendingBuys.delete(symbol);
      const room = state.weightRoom(symbol);
      const notional = [queued, cashLeft, room].reduce((x, y) => (x < y ? x : y));
      if (notional >= minNotional) {
        orders.push({ side: 'buy', symbol, notional_quote_units: notional, max_slippage_bps: MAX_SLIPPAGE_BPS });
        cashLeft -= notional;
      }
      if (queued > notional && t < NO_BUY_FROM) pendingBuys.set(symbol, queued - notional);
    }

    if (targets !== null) {
      for (const symbol of symbols) {
        const qty = state.positions.get(symbol)?.qty ?? 0n;
        if (qty <= 0n) continue;
        const curValue = Number(state.value(symbol, qty));
        const wantValue = (targets.get(symbol) ?? 0) * equity;
        if (wantValue < curValue - 1) {
          const sellQty = (qty * BigInt(Math.floor(curValue - wantValue))) /
            BigInt(Math.max(1, Math.floor(curValue)));
          if (sellQty > 0n) {
            orders.push({ side: 'sell', symbol, qty: sellQty, max_slippage_bps: MAX_SLIPPAGE_BPS });
          }
        }
      }
      for (const symbol of symbols) {
        const qty = state.positions.get(symbol)?.qty ?? 0n;
        const curValue = Number(state.value(symbol, qty));
        const alreadyQueued = Number(pendingBuys.get(symbol) ?? 0n);
        const wantValue = (targets.get(symbol) ?? 0) * equity;
        const delta = Math.floor(wantValue - curValue - alreadyQueued);
        if (delta <= 0) continue;
        const room = state.weightRoom(symbol);
        const notional = [BigInt(delta), cashLeft, room].reduce((x, y) => (x < y ? x : y));
        if (notional >= minNotional) {
          orders.push({ side: 'buy', symbol, notional_quote_units: notional, max_slippage_bps: MAX_SLIPPAGE_BPS });
          cashLeft -= notional;
        }
        const shortfall = BigInt(delta) - notional;
        if (shortfall >= minNotional && t < NO_BUY_FROM) {
          pendingBuys.set(symbol, (pendingBuys.get(symbol) ?? 0n) + shortfall);
        }
      }
    }

    return orders.slice(0, state.hello.caps.max_orders_per_bar);
  },
});
