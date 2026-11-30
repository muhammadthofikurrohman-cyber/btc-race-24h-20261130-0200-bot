[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/muhammadthofikurrohman-cyber/btc-race-24h-20261130-0200-bot/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/muhammadthofikurrohman-cyber/btc-race-24h-20261130-0200-bot/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

# BTC 24h race bot — v2 "buy on the dip, hold"

Entry for the make.fun bounty **"Race a BTC trading bot live for 24 hours"**
([btc-race-24h-20261130-0200](https://make.fun/bounty/btc-race-24h-20261130-0200)). Paper money, cbBTC/USDC, 1-minute bars,
protocol `agent-fun/bars-replay/v1`.

Built by [@thofix-05](https://make.fun/r/dsynvzz0) — try make.fun: https://make.fun/r/dsynvzz0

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
- **All-in rule (rev. 1 Dec):** once 60% of the window has passed (bar
  864), idle capital is deployed to 95% of equity. If no trade has
  happened yet, the fallback buys 95% instead of 50%; if a 50% position
  is open (or opens later), it is topped up once per position to 95%
  total exposure, at the blended entry price. A top-up never fires into
  a stop-out: the stop-loss and trailing checks run first on every bar.
  The pre-revision 50% version is kept on tag `v2-50pct`.
- **Guards:** cooldown of 60 bars after two consecutive stop-outs;
  cumulative -2% equity closes the position and stops trading; no new
  signal entries after bar 1200 (a dip that late has too little window
  left to recover — in the dev window the only late entry lost $8.50).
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
(hash `9f154717…`), commit `bfacb11` (all-in revision):

| Metric | v2 revised (all-in 95%) | v2 50% | v1 (scalp) | v3 (dip + hold) |
| --- | --- | --- | --- | --- |
| Net PnL | **+$19.55** | +$12.23 | +$1.33 | -$3.87 |
| Max drawdown | 0.91% | 0.50% | 0.71% | 2.64% |
| Filled orders | 6 | 4 | 14 | 1 |
| Fees | $1.53 | $0.81 | $1.68 | $0.76 |
| PnL at 1.5x costs (sim) | +$18.78 | +$11.83 | +$0.49 | — |

Two round trips, both topped up to ~95%: bought the dip at bar 635
($500), topped up at bar 864 (~+$450), trailed out at bar 956; bought
the next dip at bar 963 ($500), topped up at bar 964, trailed out at
bar 1249. Neighbours all stay profitable: K 50/70 → +$21.79/+$15.36,
MIN_DROP 40/60 → +$14.39/+$7.47, N=45 → +$14.65, ARM/TRAIL 100/50 →
+$21.21, cutoff 1100 → +$19.55. Synthetic stress (sim): crash -5% →
-$20.90 (DD 2.09%, the 95% fallback at bar 864 rides the fall),
flat → -$3.81, uptrend +5% → +$14.64. The all-in rule lifts the dev
result but also lifts the worst case — the trade-off is real.

## Files

- `main.py` — the bot (Python 3.13, stdlib + vendored shim only)
- `vendor/makefun_bars.py` — byte-copy of the kit's SDK shim, unedited
- `LICENSE` — MIT

## Running

```sh
python3 -P -s /bot/main.py
```

Deterministic: two runs produce byte-identical action logs.
