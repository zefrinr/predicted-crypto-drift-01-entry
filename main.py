#!/usr/bin/env python3
"""Padang Crypto Drift II — a cautious paper-trading agent.

Runs in one of two ways depending on the environment:

* No PREDICTED_API_KEY: grading mode. The bind file sitting beside this
  script (PREDICTED.json) is copied to /output/PREDICTED.json, then exit.
* PREDICTED_API_KEY present: live mode. A slow loop trades the predicted.gg
  paper arena. It is paper money end to end; nothing real is ever at risk.

The approach is deliberately boring: hold at most five names, each sized
near 4% of equity, prefer symbols whose recent momentum is not negative,
cut any position down 3%, bank any position up 6%, and once per cycle
consider swapping the weakest holding for a clearly stronger candidate.
Most of the account stays in cash most of the time.
"""

import http.client
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request

ARENA = "https://predicted.gg"
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "Chrome/131 Safari/537.36"
)

ASSET_CLASS = os.environ.get("DRIFT_ASSET_CLASS", "crypto")
SYMBOLS = [s for s in os.environ.get(
    "DRIFT_SYMBOLS", "BTC-USD,ETH-USD,SOL-USD,XRP-USD,ADA-USD").split(",") if s]
COMMIT_TAG = os.environ.get("DRIFT_COMMIT8", "")
STATE_FILE = os.environ.get("DRIFT_STATE", "drift-state.json")
STOP_AT = float(os.environ.get("DRIFT_DEADLINE", "0"))

POSITION_FRACTION = 0.04
MAX_OPEN = 5
STOP_LOSS = -0.03
TAKE_PROFIT = 0.06
CYCLE_SECONDS = 900
ENTRY_FLOOR = -0.005       # entries need momentum above this
ROTATION_FLOOR = -0.03     # rotation candidates need momentum above this
ROTATION_GAP = 0.01        # and must beat the weakest holding by this much


def call_json(url, api_key=None, payload=None):
    """GET or POST JSON with a few retries on transient failures."""
    headers = {"User-Agent": BROWSER_UA}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    retryable = (429, 502, 503, 504)
    last_error = None
    for attempt in range(4):
        request = urllib.request.Request(
            url, data=body, headers=headers,
            method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except Exception as error:
            last_error = error
            transient = (
                getattr(error, "code", None) in retryable
                or isinstance(error, (ConnectionError, TimeoutError,
                                      http.client.IncompleteRead,
                                      urllib.error.URLError)))
            if not transient:
                raise
            time.sleep(5 * (attempt + 1))
    raise last_error


def crypto_momentum(symbol):
    """Latest Coinbase close plus 24-hour momentum from hourly candles."""
    url = ("https://api.exchange.coinbase.com/products/"
           f"{symbol}/candles?granularity=3600")
    candles = sorted(call_json(url), key=lambda row: row[0])
    closes = [float(row[4]) for row in candles]
    if len(closes) < 25:
        return None
    return closes[-1], closes[-1] / closes[-25] - 1.0


def stock_momentum(symbol):
    """Latest Yahoo close plus momentum across the last five sessions."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{symbol}?range=1mo&interval=1d")
    chart = call_json(url)["chart"]["result"][0]
    closes = [c for c in chart["indicators"]["quote"][0]["close"] if c]
    if len(closes) < 6:
        return None
    return closes[-1], closes[-1] / closes[-6] - 1.0


def fetch_quote(symbol):
    if ASSET_CLASS == "crypto":
        return crypto_momentum(symbol)
    return stock_momentum(symbol)


def read_state():
    try:
        with open(STATE_FILE) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"counter": 0, "entries": {}}


def write_state(state):
    temporary = STATE_FILE + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(state, handle)
    os.replace(temporary, STATE_FILE)


def format_qty(qty):
    return f"{qty:.8f}".rstrip("0").rstrip(".") or "0"


def submit_order(api_key, state, symbol, side, qty):
    state["counter"] += 1
    if COMMIT_TAG:
        order_id = f"mf1.{COMMIT_TAG}.{state['counter']}"
    else:
        order_id = f"drift-{state['counter']}"
    result = call_json(ARENA + "/v1/orders", api_key=api_key, payload={
        "client_order_id": order_id,
        "symbol": symbol,
        "asset_class": ASSET_CLASS,
        "side": side,
        "qty": format_qty(qty),
        "type": "market",
        "time_in_force": "gtc",
    })
    write_state(state)
    return result


def open_positions(api_key):
    data = call_json(ARENA + "/v1/positions", api_key=api_key)
    rows = (data.get("items") or data.get("positions") or []) \
        if isinstance(data, dict) else data
    held = {}
    for row in rows or []:
        qty = float(row.get("qty", 0))
        if qty > 0:
            held[row["symbol"]] = {
                "qty": qty, "avg_cost": float(row.get("avg_cost", 0))}
    return held


def collect_quotes():
    quotes = {}
    for symbol in SYMBOLS:
        try:
            quote = fetch_quote(symbol)
        except Exception as error:
            print(f"quote {symbol} failed: {error}", flush=True)
            quote = None
        if quote:
            quotes[symbol] = quote
    return quotes


def run_exits(api_key, state, held, quotes):
    for symbol, position in list(held.items()):
        if symbol not in quotes or not position["avg_cost"]:
            continue
        move = quotes[symbol][0] / position["avg_cost"] - 1.0
        if STOP_LOSS < move < TAKE_PROFIT:
            continue
        print(f"sell {symbol} qty={position['qty']} change={move:.3%}",
              flush=True)
        try:
            submit_order(api_key, state, symbol, "sell", position["qty"])
        except Exception as error:
            print(f"sell {symbol} refused: {error}", flush=True)
            continue
        state["entries"].pop(symbol, None)
        held.pop(symbol, None)


def run_entries(api_key, state, held, quotes, equity):
    ranked = sorted(quotes.items(), key=lambda item: item[1][1], reverse=True)
    for symbol, (price, momentum) in ranked:
        if len(held) >= MAX_OPEN:
            break
        if symbol in held or momentum <= ENTRY_FLOOR:
            continue
        notional = equity * POSITION_FRACTION
        qty = notional / price
        print(f"buy {symbol} qty={qty:.8f} ~${notional:.0f} "
              f"momentum={momentum:.3%}", flush=True)
        try:
            submit_order(api_key, state, symbol, "buy", qty)
        except Exception as error:
            print(f"buy {symbol} refused: {error}", flush=True)
            continue
        state["entries"][symbol] = price
        held[symbol] = {"qty": qty, "avg_cost": price}


def run_rotation(api_key, state, held, quotes, equity):
    held_momentum = [(s, quotes[s][1]) for s in held if s in quotes]
    candidates = [(s, m) for s, (_p, m) in quotes.items()
                  if s not in held and m > ROTATION_FLOOR]
    if len(held) < 3 or not held_momentum or not candidates:
        return
    weakest, weakest_momentum = min(held_momentum, key=lambda item: item[1])
    strongest, strongest_momentum = max(candidates, key=lambda item: item[1])
    if strongest_momentum - weakest_momentum < ROTATION_GAP:
        return
    print(f"rotate sell {weakest} momentum={weakest_momentum:.3%} "
          f"-> {strongest} {strongest_momentum:.3%}", flush=True)
    try:
        submit_order(api_key, state, weakest, "sell", held[weakest]["qty"])
        state["entries"].pop(weakest, None)
        held.pop(weakest, None)
        price = quotes[strongest][0]
        qty = equity * POSITION_FRACTION / price
        submit_order(api_key, state, strongest, "buy", qty)
        state["entries"][strongest] = price
        held[strongest] = {"qty": qty, "avg_cost": price}
    except Exception as error:
        print(f"rotation refused: {error}", flush=True)


def trading_cycle(api_key, state):
    equity = float(call_json(ARENA + "/v1/account", api_key=api_key)["equity"])
    held = open_positions(api_key)
    quotes = collect_quotes()
    run_exits(api_key, state, held, quotes)
    run_entries(api_key, state, held, quotes, equity)
    run_rotation(api_key, state, held, quotes, equity)
    write_state(state)
    print(f"cycle done equity={equity:.2f} held={sorted(held)}", flush=True)


def grading_mode():
    beside = os.path.dirname(os.path.abspath(__file__))
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(os.path.join(beside, "PREDICTED.json"),
                    "/output/PREDICTED.json")
    print("PREDICTED.json copied to /output/PREDICTED.json")


def main():
    api_key = os.environ.get("PREDICTED_API_KEY", "")
    if not api_key:
        grading_mode()
        return 0
    state = read_state()
    while True:
        try:
            trading_cycle(api_key, state)
        except Exception as error:
            print(f"cycle error: {error}", flush=True)
        if STOP_AT and time.time() > STOP_AT:
            print("deadline reached, stopping", flush=True)
            return 0
        time.sleep(CYCLE_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
