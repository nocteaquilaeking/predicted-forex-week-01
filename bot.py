"""Archipelago Forex Calm: live bot for predicted-forex-week-01.

MPPM at gamma=10 over five forex day splits punishes variance about five
times as hard as it rewards mean return, and one liquidation floors the
entry, so this bot keeps gross exposure near a quarter of equity even
though fx margin would allow far more. It ranks six major pairs by
volatility-normalised momentum (24h and 72h, Kraken public hourly OHLC),
holds long and short sides together so the book is partly hedged, caps
net exposure, and rebalances as delta-to-target orders a few times a day.
A drawdown guard flattens the book; MODE=flatten closes everything.

Orders are market orders on .MASSIVE_FX symbols only, asset_class "fx",
each tagged mf1.<commit8>.<n> with the counter in a private state file
outside this repository. If the position read fails, the cycle sends no
orders at all (fail closed).

Environment (never commit a key):
  CT_API_KEY    predicted.gg agent key
  RACE_COMMIT8  first 8 hex chars of the submitted commit
  STATE_FILE    private JSON state path (counter, peak equity); mode 600
  MODE          "rebalance" (default) or "flatten"
  DRY_RUN       "1" prints the plan and sends no orders
"""

from __future__ import annotations

import http.client
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "archipelago-forex-calm/1.0"

# pair -> (predicted symbol, Kraken pair, max weight, sign of USD exposure)
# For USD-JPY / USD-CHF a long position is long USD; for the others a long
# position is short USD. The sign only feeds the net cap.
UNIVERSE = {
    "EURUSD": ("EUR-USD.MASSIVE_FX", "EURUSD", 0.07, -1),
    "GBPUSD": ("GBP-USD.MASSIVE_FX", "GBPUSD", 0.06, -1),
    "AUDUSD": ("AUD-USD.MASSIVE_FX", "AUDUSD", 0.05, -1),
    "USDCAD": ("USD-CAD.MASSIVE_FX", "USDCAD", 0.04, +1),
    "USDJPY": ("USD-JPY.MASSIVE_FX", "USDJPY", 0.05, +1),
    "USDCHF": ("USD-CHF.MASSIVE_FX", "USDCHF", 0.04, +1),
}
GROSS_CAP = 0.24
NET_CAP = 0.12
MIN_TRADE_USD = 300.0
DRAWDOWN_FLATTEN = 0.03


def http_json(url, payload=None, key=None, timeout=30):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": UA}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers)
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                http.client.IncompleteRead) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{url} failed: {last}")


def kraken_closes(pair):
    doc = http_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60", timeout=20)
    if doc.get("error"):
        raise RuntimeError(f"kraken {pair}: {doc['error']}")
    rows = next(v for k, v in doc["result"].items() if k != "last")
    return [float(r[4]) for r in rows]


def signal_for(closes):
    """Volatility-normalised momentum in [-1, 1] plus diagnostics."""
    if len(closes) < 80:
        raise RuntimeError("not enough hourly closes")
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    vol24 = max(statistics.pstdev(rets[-24:]) * math.sqrt(24), 0.0015)
    ret24 = closes[-1] / closes[-25] - 1.0
    ret72 = closes[-1] / closes[-73] - 1.0
    raw = 0.6 * math.tanh(ret24 / vol24) + 0.4 * math.tanh(ret72 / (vol24 * math.sqrt(3)))
    return raw, {"price": closes[-1], "ret24": ret24, "ret72": ret72, "vol24": vol24}


def target_weights(signals):
    """Half absolute, half cross-sectional momentum, then apply caps."""
    mean_sig = statistics.fmean(signals.values())
    weights = {}
    for pair, sig in signals.items():
        cap = UNIVERSE[pair][2]
        blended = 0.5 * sig + 0.5 * (sig - mean_sig)
        # 3x conviction scale: blended fx signals cluster near 0.15, which
        # would leave gross near 6% and waste the week; caps still bind.
        weight = 3.0 * cap * max(-1.0, min(1.0, blended))
        weights[pair] = max(-cap, min(cap, weight))
    gross = sum(abs(w) for w in weights.values())
    if gross > GROSS_CAP:
        weights = {p: w * GROSS_CAP / gross for p, w in weights.items()}
    # Net USD exposure: pair weight times its USD sign.
    net = sum(weights[p] * UNIVERSE[p][3] for p in weights)
    if abs(net) > NET_CAP:
        excess = abs(net) - NET_CAP
        side = [p for p in weights if (weights[p] * UNIVERSE[p][3] > 0) == (net > 0)]
        side_total = sum(abs(weights[p]) for p in side)
        for pair in side:
            weights[pair] -= math.copysign(
                excess * abs(weights[pair]) / side_total, weights[pair]
            )
    return weights


def load_state(path):
    if path and Path(path).exists():
        return json.loads(Path(path).read_text())
    return {"counter": int(time.time()), "peak_equity": 0.0}


def save_state(path, state):
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(p)
    os.chmod(p, 0o600)


class Venue:
    def __init__(self, key, commit8, state, state_path, dry_run=False):
        self.key = key
        self.commit8 = commit8
        self.state = state
        self.state_path = state_path
        self.dry_run = dry_run

    def account(self):
        return http_json(f"{API}/v1/account", key=self.key)

    def positions(self):
        doc = http_json(f"{API}/v1/positions", key=self.key)
        return {item["symbol"]: item for item in doc.get("items", [])}

    def order(self, symbol, side, notional):
        self.state["counter"] += 1
        save_state(self.state_path, self.state)
        body = {
            "client_order_id": f"mf1.{self.commit8}.{self.state['counter']}",
            "symbol": symbol,
            "asset_class": "fx",
            "side": side,
            "type": "market",
            "time_in_force": "gtc",
            "notional": f"{abs(notional):.2f}",
        }
        if self.dry_run:
            print(json.dumps({"dry_run_order": body}))
            return {"status": "dry_run"}
        accepted = http_json(f"{API}/v1/orders", body, key=self.key)
        order = accepted.get("order", {})
        print(json.dumps({
            "order": body["client_order_id"], "symbol": symbol, "side": side,
            "notional": body["notional"], "status": order.get("status"),
            "filled_qty": order.get("filled_qty"),
        }))
        return order


def position_notional(item):
    """Signed USD notional of a position row, best effort across schemas."""
    for field in ("market_value", "notional", "value_usd", "position_value"):
        if item.get(field) is not None:
            return float(item[field])
    qty = float(item.get("qty") or item.get("quantity") or 0.0)
    price = float(item.get("mark_price") or item.get("current_price") or 0.0)
    return qty * price


def flatten(venue, positions):
    sent = 0
    for symbol, item in sorted(positions.items()):
        value = position_notional(item)
        if abs(value) < 1.0:
            continue
        venue.order(symbol, "sell" if value > 0 else "buy", abs(value))
        sent += 1
    print(json.dumps({"flatten_orders": sent}))
    return sent


def main() -> int:
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip()
    state_path = os.environ.get("STATE_FILE", "").strip() or None
    mode = os.environ.get("MODE", "rebalance").strip().lower()
    dry_run = os.environ.get("DRY_RUN", "") == "1"
    if not key or len(commit8) != 8:
        print("CT_API_KEY and 8-char RACE_COMMIT8 are required", file=sys.stderr)
        return 2
    state = load_state(state_path)
    venue = Venue(key, commit8, state, state_path, dry_run=dry_run)

    account = venue.account()
    equity = float(account["equity"])
    # Fail closed: a failed position read raises before any order is sent.
    positions = venue.positions()
    state["peak_equity"] = max(float(state.get("peak_equity") or 0.0), equity)
    save_state(state_path, state)
    print(json.dumps({"equity": equity, "mode": mode,
                      "open_positions": sorted(positions)}))

    if mode == "flatten":
        flatten(venue, positions)
        return 0
    if state["peak_equity"] > 0 and equity < state["peak_equity"] * (1 - DRAWDOWN_FLATTEN):
        print(json.dumps({"guard": "drawdown_flatten", "peak": state["peak_equity"]}))
        flatten(venue, positions)
        return 0

    signals, diag = {}, {}
    for pair, (_symbol, kraken_pair, _cap, _sign) in UNIVERSE.items():
        signals[pair], diag[pair] = signal_for(kraken_closes(kraken_pair))
    weights = target_weights(signals)
    print(json.dumps({"signals": {p: round(s, 4) for p, s in signals.items()},
                      "weights": {p: round(w, 4) for p, w in weights.items()},
                      "diag": diag}))

    sent = 0
    for pair, weight in sorted(weights.items()):
        symbol = UNIVERSE[pair][0]
        current = position_notional(positions[symbol]) if symbol in positions else 0.0
        delta = weight * equity - current
        if abs(delta) < max(MIN_TRADE_USD, 0.003 * equity):
            continue
        venue.order(symbol, "buy" if delta > 0 else "sell", abs(delta))
        sent += 1
        time.sleep(1)
    print(json.dumps({"rebalance_orders": sent}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
