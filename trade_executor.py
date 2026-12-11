"""
Trade Executor — Places orders, monitors positions, logs trades.
Every long position is protected by a GTC stop.
"""

import json
import logging
import time
from datetime import datetime
from typing import Optional
import requests
from config import (
    ALPACA_HEADERS,
    ALPACA_BASE_URL,
    TRADES_FILE,
    DRY_RUN,
    STOP_ATR_MULT,
    STOP_MIN_PCT,
    STOP_MAX_PCT,
)
from market_data import get_account, get_atr, get_positions
from sizing import starter_shares
from buy_rules import buy_blocked

logger = logging.getLogger(__name__)


def stop_price(price: float, atr: Optional[float]) -> float:
    """Protective stop level for a long. Without an ATR, use the widest stop."""
    pct = STOP_MAX_PCT
    if atr is not None:
        pct = min(max(STOP_ATR_MULT * atr / price, STOP_MIN_PCT), STOP_MAX_PCT)
    return round(price * (1 - pct), 2)


class TradeExecutor:
    """Manages order execution on Alpaca paper account."""

    def __init__(self):
        self.base_url = ALPACA_BASE_URL
        self.headers = ALPACA_HEADERS
        self.trades_log = self._load_trades_log()

    def execute_trade(
        self,
        symbol: str,
        qty: int,
        side: str,
        entry_price: float,
        stop_loss_price: float,
        take_profit_price: float,
        reasoning: str = "",
        rule: str = "",
    ) -> dict:
        """
        Buys place a market order that carries its own GTC stop.
        Sells exit shares already held (see _execute_sell).

        Args:
            symbol: Stock ticker
            qty: Quantity to trade (capped: buys by sizing.py, sells by shares held)
            side: "buy" or "sell"
            entry_price: Current price (for reference)
            stop_loss_price: Ignored; the stop comes from stop_price()
            take_profit_price: Ignored; positions carry no fixed target
            reasoning: Trade rationale for logging
            rule: Exit rule that triggered a sell

        Returns:
            Dict with order status, order IDs, or error
        """
        if side not in ("buy", "sell"):
            logger.error(f"Invalid side: {side}")
            return {"status": "error", "reason": "Invalid side"}

        if side == "sell":
            return self._execute_sell(symbol, qty, entry_price, reasoning, rule)

        refused = buy_blocked(symbol)
        if not refused:
            qty, refused = self._size_buy(symbol, qty, entry_price)
        if refused:
            logger.warning(f"Buy refused for {symbol}: {refused}")
            return {"status": "error", "symbol": symbol, "reason": refused}

        stop = stop_price(entry_price, get_atr(symbol))

        if DRY_RUN:
            logger.info(
                f"[DRY RUN] Would buy {qty} {symbol} @ ${entry_price:.2f} "
                f"(SL: ${stop:.2f})"
            )
            return {"status": "dry_run", "symbol": symbol, "qty": qty, "side": side}

        try:
            # Entry triggers a stop (OTO); GTC so the stop outlives today
            main_order = {
                "symbol": symbol,
                "qty": qty,
                "side": side,
                "type": "market",
                "time_in_force": "gtc",
                "order_class": "oto",
                "stop_loss": {"stop_price": stop},
            }

            response = requests.post(
                f"{self.base_url}/v2/orders",
                headers=self.headers,
                json=main_order,
            )

            if response.status_code not in (200, 201):
                error_msg = response.text
                logger.error(
                    f"Failed to place buy order for {symbol}: {error_msg}"
                )
                return {
                    "status": "error",
                    "symbol": symbol,
                    "reason": error_msg,
                }

            order_data = response.json()
            order_id = order_data.get("id")

            trade_record = {
                "timestamp": datetime.now().isoformat(),
                "symbol": symbol,
                "qty": qty,
                "side": side,
                "entry_price": entry_price,
                "stop_loss": stop,
                # No target; 0.0 because daily_summary formats it as a float
                "take_profit": 0.0,
                "order_id": order_id,
                "status": "submitted",
                "reasoning": reasoning,
            }

            self.trades_log.append(trade_record)
            self._save_trades_log()

            logger.info(
                f"✅ Order placed: {side.upper()} {qty} {symbol} @ ${entry_price:.2f} "
                f"(SL: ${stop:.2f})"
            )

            return {
                "status": "success",
                "symbol": symbol,
                "order_id": order_id,
                "qty": qty,
                "side": side,
            }

        except Exception as e:
            logger.error(f"Exception placing order for {symbol}: {e}")
            return {"status": "error", "symbol": symbol, "reason": str(e)}

    def _size_buy(self, symbol: str, qty: int, price: float) -> tuple:
        """
        Return (shares, "") or (0, reason) from a fresh read of the account, since
        earlier buys in the same cycle change it. The advisor's qty can only cut size.
        """
        try:
            response = requests.get(
                f"{self.base_url}/v2/orders",
                headers=self.headers,
                params={"status": "open", "limit": 500},
            )
            if response.status_code != 200:
                raise RuntimeError(f"could not list open orders: {response.text}")
            # An unfilled buy is not in positions yet, so its size would be missed
            if any(o["side"] == "buy" for o in response.json()):
                return 0, "another buy is still unfilled"

            allowed, refused = starter_shares(
                symbol, price, float(get_account()["equity"]), get_positions()
            )
            return min(qty, allowed), refused
        except Exception as e:
            return 0, f"could not check the limits: {e}"

    def _execute_sell(
        self, symbol: str, qty: int, price: float, reasoning: str, rule: str
    ) -> dict:
        """
        Sell shares already held: cancel the symbol's open orders (bracket legs
        reserve the shares), wait for the shares to free up, then send a plain
        market sell. Never sells more than is held, so it cannot open a short.
        """
        canceled = 0
        try:
            held, _ = self._get_shares(symbol)
            qty = min(qty, held)
            if qty <= 0:
                return self._sell_error(symbol, "no shares held")

            response = requests.get(
                f"{self.base_url}/v2/orders",
                headers=self.headers,
                params={"status": "open", "symbols": symbol, "limit": 500},
            )
            if response.status_code != 200:
                return self._sell_error(
                    symbol, f"could not list open orders: {response.text}"
                )
            open_orders = response.json()

            if DRY_RUN:
                logger.info(
                    f"[DRY RUN] Would cancel {len(open_orders)} open order(s) and "
                    f"sell {qty} {symbol} @ ~${price:.2f}"
                )
                return {"status": "dry_run", "symbol": symbol, "qty": qty, "side": "sell"}

            for order in open_orders:
                # 404/422: already gone, e.g. canceled along with its sibling leg
                response = requests.delete(
                    f"{self.base_url}/v2/orders/{order['id']}", headers=self.headers
                )
                if response.status_code in (200, 204):
                    canceled += 1

            # Cancels settle asynchronously
            for _ in range(5):
                _, available = self._get_shares(symbol)
                if available >= qty:
                    break
                time.sleep(1)
            else:
                return self._sell_error(
                    symbol, f"only {available} of {qty} shares free to sell", canceled
                )

            response = requests.post(
                f"{self.base_url}/v2/orders",
                headers=self.headers,
                json={
                    "symbol": symbol,
                    "qty": qty,
                    "side": "sell",
                    "type": "market",
                    "time_in_force": "day",
                },
            )
            if response.status_code not in (200, 201):
                return self._sell_error(symbol, response.text, canceled)

            order_id = response.json().get("id")
            self.trades_log.append({
                "timestamp": datetime.now().isoformat(),
                "symbol": symbol,
                "qty": qty,
                "side": "sell",
                "entry_price": price,
                # An exit has neither; 0.0 because daily_summary formats both as floats
                "stop_loss": 0.0,
                "take_profit": 0.0,
                "order_id": order_id,
                "status": "submitted",
                "reasoning": reasoning,
                "rule": rule,
            })
            self._save_trades_log()

            logger.info(f"✅ Order placed: SELL {qty} {symbol} @ ~${price:.2f}")
            return {
                "status": "success",
                "symbol": symbol,
                "order_id": order_id,
                "qty": qty,
                "side": "sell",
            }

        except Exception as e:
            return self._sell_error(symbol, str(e), canceled)

    def _get_shares(self, symbol: str) -> tuple:
        """Return (held, available) whole long shares; (0, 0) if no position."""
        response = requests.get(
            f"{self.base_url}/v2/positions/{symbol}", headers=self.headers
        )
        if response.status_code == 404:
            return 0, 0
        if response.status_code != 200:
            raise RuntimeError(f"could not read position: {response.text}")
        position = response.json()
        return int(float(position["qty"])), int(float(position["qty_available"]))

    def _sell_error(self, symbol: str, reason: str, canceled: int = 0) -> dict:
        """Log a failed sell, flagging any protective orders already canceled."""
        if canceled:
            reason += f" (canceled {canceled} open order(s): position may have NO STOP)"
        logger.error(f"Failed to sell {symbol}: {reason}")
        return {"status": "error", "symbol": symbol, "reason": reason}

    def reconcile_stops(self):
        """
        Give every long position a live GTC stop for any shares not already
        covered by one. Never cancels an order and never touches a short.
        """
        try:
            positions = get_positions()
            response = requests.get(
                f"{self.base_url}/v2/orders",
                headers=self.headers,
                params={"status": "open", "limit": 500},
            )
            if response.status_code != 200:
                raise RuntimeError(f"could not list open orders: {response.text}")
            open_orders = response.json()
        except Exception as e:
            logger.error(f"Stop reconcile failed, positions not checked: {e}")
            return

        for position in positions:
            symbol = position["symbol"]
            try:
                self._ensure_stop(position, open_orders)
            except Exception as e:
                logger.error(f"🚨 {symbol}: NO STOP on some or all shares: {e}")

    def _ensure_stop(self, position: dict, open_orders: list):
        """Place a GTC stop for a position's uncovered shares. Raises if it can't."""
        symbol = position["symbol"]
        held = int(float(position["qty"]))
        if held < 0:
            logger.error(f"🚨 {symbol}: SHORT {held} shares, not managed by this robot")
            return

        covered = sum(
            int(float(o["qty"])) - int(float(o["filled_qty"]))
            for o in open_orders
            if o["symbol"] == symbol
            and o["side"] == "sell"
            and o["type"] in ("stop", "stop_limit", "trailing_stop")
        )
        # Shares reserved by another order (e.g. a pending sell) can't take a stop
        available = int(float(position["qty_available"]))
        qty = min(held - covered, available)
        if held - covered > available:
            logger.warning(
                f"⚠️ {symbol}: {held - covered - available} shares have NO STOP "
                f"(reserved by another open order)"
            )
        if qty <= 0:
            return

        price = float(position["current_price"])
        stop = stop_price(price, get_atr(symbol))
        if DRY_RUN:
            logger.info(
                f"[DRY RUN] Would place GTC stop: sell {qty} {symbol} @ ${stop:.2f} "
                f"({stop / price - 1:.1%} from ${price:.2f})"
            )
            return

        response = requests.post(
            f"{self.base_url}/v2/orders",
            headers=self.headers,
            json={
                "symbol": symbol,
                "qty": qty,
                "side": "sell",
                "type": "stop",
                "stop_price": stop,
                "time_in_force": "gtc",
            },
        )
        if response.status_code not in (200, 201):
            raise RuntimeError(response.text)
        logger.info(f"🛡️ GTC stop placed: sell {qty} {symbol} @ ${stop:.2f}")

    def close_position(self, symbol: str) -> dict:
        """
        Close an existing position (sell if long, buy to cover if short).

        Args:
            symbol: Stock ticker

        Returns:
            Dict with close status or error
        """
        if DRY_RUN:
            logger.info(f"[DRY RUN] Would close {symbol}")
            return {"status": "dry_run", "symbol": symbol}

        try:
            response = requests.delete(
                f"{self.base_url}/v2/positions/{symbol}",
                headers=self.headers,
                params={"cancel_orders": True},
            )

            if response.status_code not in (200, 204):
                error_msg = response.text
                logger.error(f"Failed to close {symbol}: {error_msg}")
                return {"status": "error", "symbol": symbol, "reason": error_msg}

            logger.info(f"✅ Position closed: {symbol}")
            return {"status": "success", "symbol": symbol}

        except Exception as e:
            logger.error(f"Exception closing position {symbol}: {e}")
            return {"status": "error", "symbol": symbol, "reason": str(e)}

    def get_open_orders(self) -> list:
        """Fetch all open orders from Alpaca."""
        try:
            response = requests.get(
                f"{self.base_url}/v2/orders",
                headers=self.headers,
                params={"status": "open"},
            )

            if response.status_code == 200:
                return response.json()
            else:
                logger.warning(f"Failed to fetch open orders: {response.text}")
                return []

        except Exception as e:
            logger.error(f"Exception fetching open orders: {e}")
            return []

    def _load_trades_log(self) -> list:
        """Load trade history from JSON file."""
        try:
            with open(TRADES_FILE, "r") as f:
                return json.load(f)
        except FileNotFoundError:
            return []
        except Exception as e:
            logger.warning(f"Failed to load trades log: {e}")
            return []

    def _save_trades_log(self):
        """Save trade history to JSON file."""
        try:
            with open(TRADES_FILE, "w") as f:
                json.dump(self.trades_log, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save trades log: {e}")
