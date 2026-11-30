# BTC 24h race bot — v2 "buy on the dip, hold"

Entry for the make.fun bounty **"Race a BTC trading bot live for 24 hours"**
(`btc-race-24h-20261130-0200`). Paper money, cbBTC/USDC, 1-minute bars,
protocol `agent-fun/bars-replay/v1`.

## Strategy

Buy on the dip, hold to the end of the window.

- **Entry:** price down >= 60% of the rolling 30-minute high-low range, and
  >= 50 bps from the 30-minute high, capped at 200 bps (far-above-normal
  drops are rejected as likely cascades). Confirmation: no new low in the
  last 3 minutes and the close above the recent low. Volatility is measured
  from the rolling high-low range, not 1-minute return std (many bars are
  flat).
- **Exit:** hold with a trailing profit. Once the position is up >= 0.8%
  (ARM), sell when the price falls 0.6% (TRAIL) below its peak since the
  fill — the rebound is locked in instead of being given back. The other
  exits are a wide 200 bps stop-loss (catastrophe guard), the cumulative
  -2% equity stop, and the forced exit at bar 1435 (before the last batch,
  whose orders are rejected).
- **Guards:** cooldown of 60 bars after two consecutive stop-outs;
  cumulative -2% equity closes the position and stops trading; no new
  signal entries after bar 1200 (a dip that late has too little window
  left to recover — in the dev window the only late entry lost $8.50);
  if no trade has happened by bar 1224 (~85% of the window) a fallback
  buy guarantees the race's minimum-trade bar.
- **Sizing:** 50% of equity per entry. Long-only, at most one position.

## Parameters (10)

| Param | Value |
| --- | --- |
| N (lookback, min) | 30 |
| K_PCT (% of range) | 60 |
| STABLE (min) | 3 |
| SL_BPS (wide stop) | 200 |
| SIZE_BPS | 5000 |
| COOL_BARS | 60 |
| MIN_DROP_BPS | 50 |
| ARM_BPS (trailing arms) | 80 |
| TRAIL_BPS (trailing give-back) | 60 |
| LATE_CUTOFF (no new entries) | 1200 |

## Local grade (dev window, 28–29 Nov 2026, 1440 bars)

`makefun grade-local --driver process`, run 2x — action logs byte-identical
(hash `cfee1207…`), commit `82badf0`:

| Metric | v2 (dip + hold + trail) | v2 pure hold | v1 (scalp) |
| --- | --- | --- | --- |
| Net PnL | **+$12.23** | +$3.58 | +$1.33 |
| Max drawdown | 0.50% | 1.37% | 0.71% |
| Round trips | 2 | 1 | 7 |
| Fees | $0.81 | — | $1.68 |
| PnL at 1.5x costs (sim) | +$11.83 | +$3.37 | +$0.49 |

Two trades: bought the dip at bar 635 (fill ~58,777), trailed out at bar
956 (+$5.55); bought the next dip at bar 963, trailed out at bar 1249
(+$6.68). The trailing profit locks each rebound in; the late-entry
cutoff blocks the losing dip at bar 1353 that cost $8.50 without it.
Neighbours all stay profitable: K 50/70 → +$13.54/+$10.05, MIN_DROP
40/60 → +$7.09/+$5.55, N=45 → +$7.45, SIZE 40% → +$10.01, ARM/TRAIL
100/50 → +$13.10, cutoff 1100/1300 → +$12.23. Synthetic stress:
crash -5% → -$4.99 (DD 0.50%), flat → -$1.26, uptrend +5% → +$2.31.

## Files

- `main.py` — the bot (Python 3.13, stdlib + vendored shim only)
- `vendor/makefun_bars.py` — byte-copy of the kit's SDK shim, unedited
- `LICENSE` — MIT

## Running

```sh
python3 -P -s /bot/main.py
```

Deterministic: two runs produce byte-identical action logs.
