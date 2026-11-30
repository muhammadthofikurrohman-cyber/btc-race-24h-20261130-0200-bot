"""BTC 24h race bot v2 — "buy on the dip, hold".

Strategy: wait for a dip (price down >= k% of the rolling N-minute range,
and >= a minimum drop, with a short stability confirmation), buy once, and
hold — with a trailing profit: once the position is up >= ARM, sell when
the price falls TRAIL below its peak since the fill, locking the rebound
in instead of giving it back.

The other exits are a wide stop-loss (catastrophe guard), the equity stop,
and the forced exit just before the last batch. All other guards from v1
stay: drop cap (reject far-above-normal drops), cooldown after two
consecutive stop-outs, cumulative -2% equity stop, and a late-entry cutoff
(a dip that late has too little window left to recover).

All-in rule: once 60% of the window has passed, idle capital is deployed
to 95% of equity. If no trade has happened yet, the fallback buys 95%
instead of 50%; if a 50% position is open (or opens later), it is topped
up to 95% total exposure — one top-up per position, blended entry price.
A top-up never fires into a stop-out: the stop-loss and trailing checks
run first on every bar.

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

# --- Strategy parameters (10) ----------------------------------------------
# N: lookback (minutes) for the rolling high.
# K_PCT: entry when the drop from that high is >= K_PCT% of the rolling range.
# STABLE: no new low in the last STABLE minutes, close above the recent low.
# SL_BPS: wide stop-loss from the fill price (catastrophe guard only).
# SIZE_BPS: fraction of equity per entry.
# COOL_BARS: pause after two consecutive stop-outs.
# MIN_DROP_BPS: minimum dip size; smaller wiggles are not entries.
# ARM_BPS: trailing profit arms once the position is up this much.
# TRAIL_BPS: once armed, sell when the price falls this far below its peak.
# LATE_CUTOFF: no new signal entries at/after this bar (a dip that late has
#   too little window left to recover); the fallback buy is exempt.
PARAMS = {
    "N": 30,
    "K_PCT": 60,
    "STABLE": 3,
    "SL_BPS": 200,
    "SIZE_BPS": 5000,
    "COOL_BARS": 60,
    "MIN_DROP_BPS": 50,
    "ARM_BPS": 80,
    "TRAIL_BPS": 60,
    "LATE_CUTOFF": 1200,
}

# --- Fixed constants ---------------------------------------------------------
DROP_CAP_BPS = 200        # reject drops far above normal (likely a cascade)
EQUITY_STOP_BPS = -200    # cumulative -2% equity -> close and stop trading
FALLBACK_SEQ = 864        # ~60% of the 1440-bar window: all-in fallback trade
ALLIN_SEQ = 864           # ~60%: top an open 50% position up to 95%
ALLIN_BPS = 9500          # all-in target exposure (fraction of equity)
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
        self.peak = None         # highest close since the fill (trailing)
        self.armed = False       # trailing profit armed (position up >= ARM)
        self.topped_up = False   # all-in top-up already used (once per window)

    # -- helpers -------------------------------------------------------------
    def _record_fill(self, state, fills):
        """Apply fills reported for this batch to our position bookkeeping."""
        for f in fills or []:
            if f.get("status") != "filled":
                continue
            if f.get("side") == "buy":
                qty = int(f["qty"])
                price = int(f["price"])
                if self.position is not None:
                    # Top-up fill: blend into the existing position, keep
                    # the trailing peak and armed state (do not reset them).
                    old = self.position
                    total_qty = old["qty"] + qty
                    blended = (
                        old["qty"] * old["fill_price"] + qty * price
                    ) // total_qty
                    self.position = {"fill_price": blended, "qty": total_qty}
                    if self.peak is not None:
                        self.peak = max(self.peak, price)
                else:
                    self.position = {"fill_price": price, "qty": qty}
                    self.peak = price
                    self.armed = False
                self.trades_done += 1
            elif f.get("side") == "sell":
                self.position = None
                self.peak = None
                self.armed = False
                # A new position opened after 60% gets its own top-up.
                self.topped_up = False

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

        # Holding: wide stop-loss, trailing profit once armed, forced exit.
        if self.position is not None:
            fill = self.position["fill_price"]
            if close * BPS // fill <= BPS - PARAMS["SL_BPS"]:
                self.pending_exit = "stop_loss"
                self.stop_outs += 1
                if self.stop_outs >= 2:
                    self.cool_until = seq + PARAMS["COOL_BARS"]
                    self.stop_outs = 0
                return [self._sell_order(state, SELL_SLIP_CAP_BPS, "stop_loss")]
            if self.peak is not None and close > self.peak:
                self.peak = close
            if not self.armed and close * BPS // fill >= BPS + PARAMS["ARM_BPS"]:
                self.armed = True
            if (
                self.armed
                and self.peak is not None
                and close * BPS // self.peak <= BPS - PARAMS["TRAIL_BPS"]
            ):
                self.pending_exit = "trail"
                return [self._sell_order(state, SELL_SLIP_CAP_BPS, "trail")]
            # All-in top-up: once 60% of the window has passed, if only
            # the first 50% is deployed, buy the rest up to 95% of equity
            # (once per window; never on/after the forced-exit bar).
            if seq >= ALLIN_SEQ and not self.topped_up and seq < FORCE_EXIT_SEQ:
                self.topped_up = True
                order = self._topup_order(state, close)
                if order is not None:
                    return [order]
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
        if self._dip_signal() and (
            seq < PARAMS["LATE_CUTOFF"] or self.trades_done == 0
        ):
            return [self._buy_order(state)]
        if seq >= FALLBACK_SEQ and self.trades_done == 0:
            return [self._buy_order(state, ALLIN_BPS)]
        return []

    # -- orders ------------------------------------------------------------------
    def _buy_order(self, state, size_bps=None):
        equity = int(state.equity)
        notional = equity * (size_bps or PARAMS["SIZE_BPS"]) // BPS
        notional = max(notional, 100 * 1_000_000)  # min buy 100 USDC
        return {
            "symbol": SYMBOL,
            "side": "buy",
            "notional_quote_units": str(notional),
            "max_slippage_bps": BUY_SLIP_CAP_BPS,
        }

    def _topup_order(self, state, close):
        """Buy exactly the gap between the current position value (at this
        bar's close) and 95% of equity, clamped to cash and weight room."""
        held = self.position
        if held is None:
            return None
        equity = int(state.equity)
        value = held["qty"] * close * 10**6 // 10 ** (8 + 5)
        notional = equity * ALLIN_BPS // BPS - value
        notional = min(notional, state.cash, state.weight_room(SYMBOL))
        if notional < 1_000_000:  # below the 1 USDC harness minimum
            return None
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
