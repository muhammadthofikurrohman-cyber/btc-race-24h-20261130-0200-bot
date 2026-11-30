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
- **Exit:** hold. No trailing stop, no time stop. The only exits are a wide
  200 bps stop-loss (catastrophe guard), the cumulative -2% equity stop, and
  the forced exit at bar 1435 (before the last batch, whose orders are
  rejected).
- **Guards:** cooldown of 60 bars after two consecutive stop-outs;
  cumulative -2% equity closes the position and stops trading; if no trade
  has happened by bar 1224 (~85% of the window) a fallback buy guarantees
  the race's minimum-trade bar.
- **Sizing:** 50% of equity per entry. Long-only, at most one position.

## Parameters (7)

| Param | Value |
| --- | --- |
| N (lookback, min) | 30 |
| K_PCT (% of range) | 60 |
| STABLE (min) | 3 |
| SL_BPS (wide stop) | 200 |
| SIZE_BPS | 5000 |
| COOL_BARS | 60 |
| MIN_DROP_BPS | 50 |

## Local grade (dev window, 28–29 Nov 2026, 1440 bars)

| Metric | v2 | v1 (scalp) |
| --- | --- | --- |
| Net PnL | **+$3.58** | +$1.33 |
| Max drawdown | 1.37% | 0.71% |
| Round trips | 1 | 7 |
| PnL at 1.5x costs | +$3.37 | +$0.49 |

One trade: bought the dip at bar 635 (fill ~58,777) and held to the forced
exit at bar 1435 (fill ~59,244). The whole result rests on that single
entry — a strength in the dev window (the rebound was kept whole) and the
main risk in the race window (if the first dip keeps cascading, the wide
stop caps the loss at ~2% of the position, and the equity stop caps the
total at -2%).

## Files

- `main.py` — the bot (Python 3.13, stdlib + vendored shim only)
- `vendor/makefun_bars.py` — byte-copy of the kit's SDK shim, unedited
- `LICENSE` — MIT

## Running

```sh
python3 -P -s /bot/main.py
```

Deterministic: two runs produce byte-identical action logs.
