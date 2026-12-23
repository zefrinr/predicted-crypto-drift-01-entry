#!/usr/bin/env python3
"""Padang Crypto Drift II: slow paper trading on predicted.gg.

Two modes, picked by the environment:

* No PREDICTED_API_KEY -> grading mode: copy the PREDICTED.json bind file
  that sits next to this script into /output/ and exit.
* PREDICTED_API_KEY set -> live mode: loop over a small crypto watchlist,
  keep a handful of modest positions in the names with the least-bad
  recent momentum, and let cash do most of the work.

Everything here is paper money inside the predicted.gg arena. Position
size is about 4% of equity, at most five names at once, a position is cut
at -3% and banked at +6%, and once a cycle the weakest holding may be
swapped for a candidate that is clearly stronger. Orders are tagged
mf1.<commit8>.<n> when DRIFT_COMMIT8 is provided by the runner.
"""

import http.client
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request

ARENA_URL = "https://predicted.gg"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "Chrome/131 Safari/537.36"
)

ASSET_CLASS = os.environ.get("DRIFT_ASSET_CLASS", "crypto")
WATCHLIST = [
    s for s in os.environ.get(
        "DRIFT_SYMBOLS", "BTC-USD,ETH-USD,SOL-USD,XRP-USD,ADA-USD"
    ).split(",") if s
]
COMMIT_TAG = os.environ.get("DRIFT_COMMIT8", "")
STATE_PATH = os.environ.get("DRIFT_STATE", "drift-state.json")
STOP_AT = float(os.environ.get("DRIFT_DEADLINE", "0"))

SLEEVE = 0.04              # fraction of equity per position
MAX_POSITIONS = 5
CUT_LOSS = -0.03
BANK_GAIN = 0.06
CYCLE_WAIT = 900           # seconds between cycles
ENTRY_MIN_MOMENTUM = -0.005
SWAP_MIN_MOMENTUM = -0.03
SWAP_EDGE = 0.01           # candidate must beat weakest holding by this


def fetch_json(url, api_key=None, payload=None):
    """GET/POST JSON, retrying a few times on transient failures."""
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    last_error = None
    for attempt in range(4):
        request = urllib.request.Request(
            url, data=body, headers=headers,
            method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except Exception as error:  # noqa: BLE001 - classified below
            last_error = error
            transient = (
                getattr(error, "code", None) in (429, 502, 503, 504)
                or isinstance(error, (ConnectionError, TimeoutError,
                                      http.client.IncompleteRead,
                                      urllib.error.URLError)))
            if not transient:
                raise
            time.sleep(5 * (attempt + 1))
    raise last_error


def crypto_quote(symbol):
    """Latest Coinbase close and 24h momentum from hourly candles."""
    url = ("https://api.exchange.coinbase.com/products/"
           f"{symbol}/candles?granularity=3600")
    candles = sorted(fetch_json(url), key=lambda row: row[0])
    closes = [float(row[4]) for row in candles]
    if len(closes) < 25:
        return None
    return closes[-1], closes[-1] / closes[-25] - 1.0


def stock_quote(symbol):
    """Latest Yahoo close and momentum over the last five sessions."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{symbol}?range=1mo&interval=1d")
    chart = fetch_json(url)["chart"]["result"][0]
    closes = [c for c in chart["indicators"]["quote"][0]["close"] if c]
    if len(closes) < 6:
        return None
    return closes[-1], closes[-1] / closes[-6] - 1.0


def quote_for(symbol):
    if ASSET_CLASS == "crypto":
        return crypto_quote(symbol)
    return stock_quote(symbol)


def load_state():
    try:
        with open(STATE_PATH) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"counter": 0, "entries": {}}


def save_state(state):
    temporary = STATE_PATH + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(state, handle)
    os.replace(temporary, STATE_PATH)


def qty_text(qty):
    return f"{qty:.8f}".rstrip("0").rstrip(".") or "0"


def place_order(api_key, state, symbol, side, qty):
    state["counter"] += 1
    if COMMIT_TAG:
        client_id = f"mf1.{COMMIT_TAG}.{state['counter']}"
    else:
        client_id = f"drift-{state['counter']}"
    result = fetch_json(ARENA_URL + "/v1/orders", api_key=api_key, payload={
        "client_order_id": client_id,
        "symbol": symbol,
        "asset_class": ASSET_CLASS,
        "side": side,
        "qty": qty_text(qty),
        "type": "market",
        "time_in_force": "gtc",
    })
    save_state(state)
    return result


def current_holdings(api_key):
    data = fetch_json(ARENA_URL + "/v1/positions", api_key=api_key)
    rows = (data.get("items") or data.get("positions") or []) \
        if isinstance(data, dict) else data
    held = {}
    for row in rows or []:
        qty = float(row.get("qty", 0))
        if qty > 0:
            held[row["symbol"]] = {
                "qty": qty, "avg_cost": float(row.get("avg_cost", 0))}
    return held


def gather_quotes():
    quotes = {}
    for symbol in WATCHLIST:
        try:
            quote = quote_for(symbol)
        except Exception as error:  # noqa: BLE001 - skip this symbol
            print(f"quote {symbol} failed: {error}", flush=True)
            quote = None
        if quote:
            quotes[symbol] = quote
    return quotes


def close_finished(api_key, state, held, quotes):
    """Cut losers at -3%, bank winners at +6%."""
    for symbol, position in list(held.items()):
        if symbol not in quotes or not position["avg_cost"]:
            continue
        move = quotes[symbol][0] / position["avg_cost"] - 1.0
        if CUT_LOSS < move < BANK_GAIN:
            continue
        print(f"sell {symbol} qty={position['qty']} change={move:.3%}",
              flush=True)
        try:
            place_order(api_key, state, symbol, "sell", position["qty"])
        except Exception as error:  # noqa: BLE001 - retry next cycle
            print(f"sell {symbol} refused: {error}", flush=True)
            continue
        state["entries"].pop(symbol, None)
        held.pop(symbol, None)


def open_new(api_key, state, held, quotes, equity):
    ranked = sorted(quotes.items(), key=lambda item: item[1][1],
                    reverse=True)
    for symbol, (price, momentum) in ranked:
        if len(held) >= MAX_POSITIONS:
            break
        if symbol in held or momentum <= ENTRY_MIN_MOMENTUM:
            continue
        notional = equity * SLEEVE
        qty = notional / price
        print(f"buy {symbol} qty={qty:.8f} ~${notional:.0f} "
              f"momentum={momentum:.3%}", flush=True)
        try:
            place_order(api_key, state, symbol, "buy", qty)
        except Exception as error:  # noqa: BLE001 - counter already burned
            print(f"buy {symbol} refused: {error}", flush=True)
            continue
        state["entries"][symbol] = price
        held[symbol] = {"qty": qty, "avg_cost": price}


def maybe_swap(api_key, state, held, quotes, equity):
    """Swap the weakest holding for a clearly stronger candidate."""
    held_momentum = [(s, quotes[s][1]) for s in held if s in quotes]
    candidates = [(s, m) for s, (_p, m) in quotes.items()
                  if s not in held and m > SWAP_MIN_MOMENTUM]
    if len(held) < 3 or not held_momentum or not candidates:
        return
    weakest, weakest_momentum = min(held_momentum, key=lambda item: item[1])
    strongest, strongest_momentum = max(candidates, key=lambda item: item[1])
    if strongest_momentum - weakest_momentum < SWAP_EDGE:
        return
    print(f"rotate sell {weakest} momentum={weakest_momentum:.3%} "
          f"-> {strongest} {strongest_momentum:.3%}", flush=True)
    try:
        place_order(api_key, state, weakest, "sell", held[weakest]["qty"])
        state["entries"].pop(weakest, None)
        held.pop(weakest, None)
        price = quotes[strongest][0]
        qty = equity * SLEEVE / price
        place_order(api_key, state, strongest, "buy", qty)
        state["entries"][strongest] = price
        held[strongest] = {"qty": qty, "avg_cost": price}
    except Exception as error:  # noqa: BLE001 - retry next cycle
        print(f"rotation refused: {error}", flush=True)


def one_cycle(api_key, state):
    equity = float(
        fetch_json(ARENA_URL + "/v1/account", api_key=api_key)["equity"])
    held = current_holdings(api_key)
    quotes = gather_quotes()
    close_finished(api_key, state, held, quotes)
    open_new(api_key, state, held, quotes, equity)
    maybe_swap(api_key, state, held, quotes, equity)
    save_state(state)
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
    state = load_state()
    while True:
        try:
            one_cycle(api_key, state)
        except Exception as error:  # noqa: BLE001 - keep the loop alive
            print(f"cycle error: {error}", flush=True)
        if STOP_AT and time.time() > STOP_AT:
            print("deadline reached, stopping", flush=True)
            return 0
        time.sleep(CYCLE_WAIT)


if __name__ == "__main__":
    sys.exit(main())
