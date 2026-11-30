"""BTC 24h race bot v2 — "buy on the dip, hold".

Strategy: wait for a dip (price down >= k% of the rolling N-minute range,
and >= a minimum drop, with a short stability confirmation), buy once, and
hold to the end of the window. No trailing stop, no time stop: the rebound
is kept whole instead of being sold by a tight exit.

The only exits are a wide stop-loss (catastrophe guard), the equity stop,
and the forced exit just before the last batch. All other guards from v1
stay: drop cap (reject far-above-normal drops), cooldown after two
consecutive stop-outs, cumulative -2% equity stop, and a fallback trade at
~85% of the window so the race's minimum-trade bar is always met.

Runs as `python3 -P -s /bot/main.py`. Standard library plus the vendored
make.fun SDK shim only. No network, no wall clock, no files outside the
repo, no randomness: two runs produce byte-identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars  # noqa: E402

SYMBOL = "CBBTC"
BPS = 10_000

# --- Strategy parameters (7) -----------------------------------------------
# N: lookback (minutes) for the rolling high.
# K_PCT: entry when the drop from that high is >= K_PCT% of the rolling range.
# STABLE: no new low in the last STABLE minutes, close above the recent low.
# SL_BPS: wide stop-loss from the fill price (catastrophe guard only).
# SIZE_BPS: fraction of equity per entry.
# COOL_BARS: pause after two consecutive stop-outs.
# MIN_DROP_BPS: minimum dip size; smaller wiggles are not entries.
PARAMS = {
    "N": 30,
    "K_PCT": 60,
    "STABLE": 3,
    "SL_BPS": 200,
    "SIZE_BPS": 5000,
    "COOL_BARS": 60,
    "MIN_DROP_BPS": 50,
}

# --- Fixed constants ---------------------------------------------------------
DROP_CAP_BPS = 200        # reject drops far above normal (likely a cascade)
EQUITY_STOP_BPS = -200    # cumulative -2% equity -> close and stop trading
FALLBACK_SEQ = 1224       # ~85% of the 1440-bar window: minimal fallback trade
FORCE_EXIT_SEQ = 1435     # sell while fills are still accepted
BUY_SLIP_CAP_BPS = 200
SELL_SLIP_CAP_BPS = 500


class Strategy:
    def __init__(self):
        self.history = []        # closes (micro-USDC per cbBTC), oldest first
        self.last_high = None
        self.position = None     # dict(fill_price, qty) while holding
        self.trades_done = 0     # filled buys (fallback counts)
        self.stop_outs = 0       # consecutive stop-loss exits
        self.cool_until = -1
        self.halted = False      # equity stop hit
        self.pending_exit = None

    # -- helpers -------------------------------------------------------------
    def _record_fill(self, state, fills):
        """Apply fills reported for this batch to our position bookkeeping."""
        for f in fills or []:
            if f.get("status") != "filled":
                continue
            if f.get("side") == "buy":
                self.position = {
                    "fill_price": int(f["price"]),
                    "qty": int(f["qty"]),
                }
                self.trades_done += 1
            elif f.get("side") == "sell":
                self.position = None

    def _dip_signal(self):
        """True when the price has dipped enough from the rolling high and
        has stabilised (no new low in STABLE bars, close above recent low)."""
        closes = self.history
        n = PARAMS["N"]
        if len(closes) < n + PARAMS["STABLE"]:
            return False
        window = closes[-n:]
        high = max(window)
        low = min(window)
        rng = high - low
        if rng <= 0:
            return False
        close = closes[-1]
        drop_bps = (high - close) * BPS // high
        if drop_bps < PARAMS["MIN_DROP_BPS"] or drop_bps > DROP_CAP_BPS:
            return False
        if drop_bps * 100 < PARAMS["K_PCT"] * rng * BPS // high:
            return False
        recent = closes[-PARAMS["STABLE"]:]
        if min(recent) < low:
            return False
        if close <= low:
            return False
        return True

    # -- main ------------------------------------------------------------------
    def on_batch(self, state, batch):
        seq = batch["seq"]
        self._record_fill(state, batch.get("fills"))
        if state.warming_up:
            return []
        bars = [b for b in batch.get("bars", []) if b.get("symbol") == SYMBOL]
        if not bars:
            return []
        bar = bars[0]
        close = int(bar["c"])
        self.history.append(close)
        if len(self.history) > 2000:
            self.history = self.history[-2000:]

        # Equity stop: close and halt for the rest of the window.
        equity = int(state.equity)
        if equity < 1_000_000_000 * (BPS + EQUITY_STOP_BPS) // BPS:
            self.halted = True
        if self.halted:
            if self.position is not None:
                return [self._sell_order(state, SELL_SLIP_CAP_BPS, "equity_stop")]
            return []

        # Holding: the only exits are the wide stop-loss and the forced exit.
        if self.position is not None:
            fill = self.position["fill_price"]
            if close * BPS // fill <= BPS - PARAMS["SL_BPS"]:
                self.pending_exit = "stop_loss"
                self.stop_outs += 1
                if self.stop_outs >= 2:
                    self.cool_until = seq + PARAMS["COOL_BARS"]
                    self.stop_outs = 0
                return [self._sell_order(state, SELL_SLIP_CAP_BPS, "stop_loss")]
            if seq >= FORCE_EXIT_SEQ:
                self.pending_exit = "force_exit"
                return [self._sell_order(state, SELL_SLIP_CAP_BPS, "force_exit")]
            return []

        # Flat: cooldown, then entry on a stabilised dip, or the fallback.
        # Never (re-)enter at or after the forced-exit bar: fills decided
        # there would land on the last batches and bleed the trade away.
        if seq >= FORCE_EXIT_SEQ:
            return []
        if seq < self.cool_until:
            return []
        if self._dip_signal():
            return [self._buy_order(state)]
        if seq >= FALLBACK_SEQ and self.trades_done == 0:
            return [self._buy_order(state)]
        return []

    # -- orders ------------------------------------------------------------------
    def _buy_order(self, state):
        equity = int(state.equity)
        notional = equity * PARAMS["SIZE_BPS"] // BPS
        notional = max(notional, 100 * 1_000_000)  # min buy 100 USDC
        return {
            "symbol": SYMBOL,
            "side": "buy",
            "notional_quote_units": str(notional),
            "max_slippage_bps": BUY_SLIP_CAP_BPS,
        }

    def _sell_order(self, state, slip_cap, reason):
        held = state.positions.get(SYMBOL)
        if held is None:
            return None
        return {
            "symbol": SYMBOL,
            "side": "sell",
            "qty": str(held.qty),
            "max_slippage_bps": slip_cap,
        }


def main():
    strategy = Strategy()
    makefun_bars.run(strategy.on_batch)


if __name__ == "__main__":
    main()
