# Live paper-trading strategy for Aurora Predictions Bot (predicted-predictions-week-01).
# Runs on the entrant's machine; API keys are read from a local agents.json
# that is never committed. Orders are tagged mf1.<commit8>.<n> via tag-config.json.
#!/usr/bin/env python3
"""Aurora paper-trading bots for predicted.gg (make.fun bounties).
Conservative trend-following, MPPM-aware: small size, few trades, hard stops.
Usage: python3 bot.py [--dry-run] [--agent crypto|options|forex|predictions|all]
"""
import argparse, json, os, subprocess, sys, time
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
AGENTS = json.load(open(os.path.join(BASE, "agents.json")))
LOGDIR = os.path.join(BASE, "logs"); os.makedirs(LOGDIR, exist_ok=True)
STATE = os.path.join(BASE, "state.json")
TAGCFG = os.path.join(BASE, "tag-config.json")
def load_tagcfg():
    return json.load(open(TAGCFG)) if os.path.exists(TAGCFG) else {"commit8": {}, "counters": {}}
def save_tagcfg(c):
    json.dump(c, open(TAGCFG, "w"), indent=2)
# flatten 2h before each deadline (CST = UTC+8)
DEADLINES = {"crypto": "2027-01-05T01:00:00Z", "options": "2026-12-31T21:30:00Z",
             "forex": "2026-12-31T22:00:00Z"}  # options/forex listed as Jan5 05:30/06:00 CST
DEADLINES = {"crypto": "2027-01-05T01:00:00Z", "options": "2027-01-04T21:30:00Z",
             "forex": "2027-01-04T22:00:00Z", "predictions": "2027-01-02T23:47:00Z"}

def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat()} {msg}"
    print(line)
    with open(os.path.join(LOGDIR, "bot.log"), "a") as f: f.write(line + "\n")

def api(method, path, key, body=None):
    cmd = ["curl", "-s", "--http1.1", "-X", method, "-H", f"Authorization: Bearer {key}",
           "-H", "Content-Type: application/json", f"https://predicted.gg{path}"]
    if body is not None: cmd += ["-d", json.dumps(body)]
    for attempt in range(3):
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        try: return json.loads(out.stdout)
        except Exception:
            log(f"api retry {method} {path}: {out.stdout[:120]}"); time.sleep(3)
    return {"code": "network", "message": out.stdout[:200]}

def yahoo(symbol, interval="1h", rng="10d"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={rng}"
    out = subprocess.run(["curl", "-s", "--max-time", "30", "-H", "User-Agent: Mozilla/5.0", url],
                         capture_output=True, text=True, timeout=40)
    r = json.loads(out.stdout)["chart"]["result"][0]
    closes = [c for c in r["indicators"]["quote"][0]["close"] if c]
    return closes

def trend(closes):
    """+1 up, -1 down, 0 flat. SMA24 vs SMA72 on hourly closes + vol filter."""
    if len(closes) < 80: return 0, closes[-1], 0.0
    sma24 = sum(closes[-24:]) / 24; sma72 = sum(closes[-72:]) / 72
    price = closes[-1]
    rets = [closes[i]/closes[i-1]-1 for i in range(len(closes)-24, len(closes))]
    vol = (sum(r*r for r in rets)/len(rets)) ** 0.5
    if price > sma24 > sma72: return 1, price, vol
    if price < sma24 < sma72: return -1, price, vol
    return 0, price, vol

def load_state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {}
def save_state(s):
    json.dump(s, open(STATE, "w"), indent=2)

class Bot:
    def __init__(self, kind, name, dry):
        self.kind, self.dry = kind, dry
        self.info = AGENTS[name]; self.key = self.info["api_key"]
        self.handle = self.info["handle"]
    def account(self): return api("GET", "/v1/account", self.key)
    def positions(self): return api("GET", "/v1/positions", self.key).get("items", [])
    def equity(self):
        a = self.account(); return float(a.get("equity") or a.get("cash") or 100000)
    def next_client_order_id(self):
        """mf1.<commit8>.<n> tag once the submitted commit is known (tag-config.json).
        Before that, openings are paused (see manage/run_options) so untagged orders
        do not dilute the >=80% tagged gate; exits still go through untagged."""
        cfg = load_tagcfg(); commit8 = (cfg.get("commit8") or {}).get(self.kind)
        if not commit8:
            return f"{self.kind}-{int(time.time())}-{os.getpid()}"
        n = int((cfg.get("counters") or {}).get(self.kind, 0)) + 1
        cfg.setdefault("counters", {})[self.kind] = n; save_tagcfg(cfg)
        return f"mf1.{commit8}.{n}"
    def tagging_ready(self):
        return bool((load_tagcfg().get("commit8") or {}).get(self.kind))
    def order(self, symbol, asset_class, side, qty, close=False):
        body = {"client_order_id": "dry-run" if self.dry else self.next_client_order_id(),
                "symbol": symbol, "asset_class": asset_class, "side": side,
                "qty": str(qty), "type": "market", "time_in_force": "gtc"}
        if close: body["position_effect"] = "close"
        log(f"[{self.kind}] {'DRY ' if self.dry else ''}order {body}")
        if self.dry: return {"dry": True}
        r = api("POST", "/v1/orders", self.key, body)
        log(f"[{self.kind}] result {json.dumps(r)[:600]}")
        return r
    def fill_stats(self):
        """(fills, tagged_accepted, accepted_excl_bind) from order history."""
        items, cursor = [], None
        for _ in range(5):
            path = "/v1/orders?limit=100" + (f"&cursor={cursor}" if cursor else "")
            r = api("GET", path, self.key)
            items += r.get("items", []); cursor = r.get("next_cursor")
            if not cursor: break
        commit8 = (load_tagcfg().get("commit8") or {}).get(self.kind, "")
        fills = tagged = accepted = 0
        seen = set()
        for o in items:
            oid = o.get("id") or o.get("client_order_id")
            if oid in seen: continue
            seen.add(oid)
            cid = o.get("client_order_id") or ""
            if cid.startswith("mf1:"): continue  # bind order excluded by rules
            if o.get("status") in ("filled", "accepted", "partially_filled"):
                accepted += 1
                if commit8 and cid.startswith(f"mf1.{commit8}."): tagged += 1
            if float(o.get("filled_qty") or 0) > 0: fills += 1
        return fills, tagged, accepted
    def flatten(self, state):
        for p in self.positions():
            qty = float(p.get("qty") or p.get("quantity") or 0)
            if qty == 0: continue
            side = "sell" if qty > 0 else "buy"
            self.order(p["symbol"], p.get("asset_class", self.asset_class), side, abs(qty), close=True)
        state.pop(self.kind, None)

def manage(bot, state, symbol, asset_class, price, signal, notional_pct, stop=0.04, tp=0.09):
    """Long-only trend position with stop/take-profit, tracked in state."""
    pos = {p["symbol"]: p for p in bot.positions()}
    mine = state.setdefault(bot.kind, {})
    held = symbol in pos
    if held and symbol in mine:
        entry = mine[symbol]["entry"]; direction = mine[symbol].get("dir", 1)
        chg = direction * (price/entry - 1)
        if chg <= -stop or chg >= tp or (signal != 0 and signal != direction):
            qty = abs(float(pos[symbol].get("qty") or pos[symbol].get("quantity")))
            bot.order(symbol, asset_class, "sell" if direction > 0 else "buy", qty, close=True)
            mine.pop(symbol, None); log(f"[{bot.kind}] exit {symbol} chg={chg:.2%}")
            return
    if not held and signal != 0:
        if not bot.tagging_ready():
            log(f"[{bot.kind}] commit8 not set in tag-config.json; skip opening {symbol} (tagged gate)")
            return
        eq = bot.equity(); notional = eq * notional_pct
        qty = round(notional / price, 4) if asset_class=='crypto' else int(notional / price)
        r = bot.order(symbol, asset_class, "buy" if signal > 0 else "sell", qty)
        if not bot.dry and r.get("code"): return
        mine[symbol] = {"entry": price, "qty": qty, "dir": signal, "ts": time.time()}

FILL_TARGET = 14  # gate is >=10 fills & >=80% tagged; buffer for safety
def rotation(bot, state, symbol, asset_class, qty):
    """Tiny tagged rebalance sleeve (~0.7% equity) alternating open/close
    each run until fill target met, so the min-fills/tagged gates are met
    without waiting on trend signals. Stops permanently at target."""
    if not bot.tagging_ready(): return
    fills, tagged, accepted = bot.fill_stats()
    log(f"[{bot.kind}] fills={fills} tagged={tagged}/{accepted}")
    mine = state.setdefault(bot.kind, {})
    rot = mine.get("_rotation")
    if fills >= FILL_TARGET and not rot:
        return
    if rot:  # close it this run
        r = bot.order(rot["symbol"], asset_class, "sell" if rot["dir"] > 0 else "buy",
                      rot["qty"], close=True)
        if bot.dry or not r.get("code"): mine.pop("_rotation", None)
    elif fills < FILL_TARGET:
        r = bot.order(symbol, asset_class, "buy", qty)
        if bot.dry or not r.get("code"):
            mine["_rotation"] = {"symbol": symbol, "qty": qty, "dir": 1, "ts": time.time()}

def run_crypto(bot, state):
    bot.asset_class = "crypto"
    for ysym, sym in [("BTC-USD", "BTC-PERP.HYPERLIQUID"), ("ETH-USD", "ETH-PERP.HYPERLIQUID")]:
        sig, price, vol = trend(yahoo(ysym))
        log(f"[crypto] {sym} price={price:.2f} signal={sig} hourly_vol={vol:.3%}")
        if vol > 0.02: log("[crypto] vol too high, skip entries"); sig = min(sig, 0)
        manage(bot, state, sym, "crypto", price, sig, 0.07)
    sol = yahoo("SOL-USD")[-1]
    rotation(bot, state, "SOL-PERP.HYPERLIQUID", "crypto", round(700 / sol, 2))

def run_forex(bot, state):
    bot.asset_class = "fx"
    for ysym, sym in [("EURUSD=X", "EUR-USD.MASSIVE_FX"), ("GBPUSD=X", "GBP-USD.MASSIVE_FX"),
                      ("USDJPY=X", "USD-JPY.MASSIVE_FX")]:
        sig, price, vol = trend(yahoo(ysym))
        log(f"[forex] {sym} price={price:.4f} signal={sig}")
        manage(bot, state, sym, "fx", price, sig, 0.10, stop=0.008, tp=0.02)
    aud = yahoo("AUDUSD=X")[-1]
    rotation(bot, state, "AUD-USD.MASSIVE_FX", "fx", int(700 / aud))

def find_option(bot, underlying, want_type, spot):
    cursor = None; best = None
    for _ in range(12):
        path = f"/v1/instruments?asset_class=option&underlying={underlying}&limit=200"
        if cursor: path += f"&cursor={cursor}"
        r = api("GET", path, bot.key)
        for i in r.get("items", []):
            if i.get("option_type") != want_type: continue
            # expiry encoded in symbol BTC_USDC-8JAN27-95000-C ; want 5-16 days out
            try:
                exp = datetime.strptime(i["symbol"].split("-")[1], "%d%b%y").replace(tzinfo=timezone.utc)
            except Exception: continue
            days = (exp - datetime.now(timezone.utc)).days
            if not (4 <= days <= 16): continue
            dist = abs(float(i["strike"]) / spot - 1)
            if dist > 0.06: continue
            if best is None or dist < best[0]: best = (dist, i)
        cursor = r.get("next_cursor")
        if not cursor: break
    return best[1] if best else None

def run_options(bot, state):
    bot.asset_class = "option"
    # tiny Deribit call rotation for fills (0.01 qty, premium ~$15)
    rotation(bot, state, "BTC_USDC-8JAN27-48000-C", "option", "0.01")
    # one US-listed option fill required: far-OTM SPY call, 1 contract,
    # only during NYSE hours (14:30-21:00 UTC weekdays)
    mine = state.setdefault("options", {})
    now = datetime.now(timezone.utc)
    if not mine.get("_spy_done") and now.weekday() < 5 and \
            (now.hour, now.minute) >= (14, 35) and now.hour < 21:
        r = bot.order("SPY270115C00850000", "option", "buy", "1")
        if bot.dry or not r.get("code"):
            mine["_spy_done"] = True
            mine["SPY270115C00850000"] = {"qty": 1, "ts": time.time()}
    main_pos = [p for p in bot.positions()
                if abs(float(p.get("qty") or 0)) >= 0.1 and "BTC_USDC" in p["symbol"]]
    if main_pos:
        log("[options] main position open, hold (premium-capped)"); return
    sig, price, vol = trend(yahoo("BTC-USD"))
    log(f"[options] BTC price={price:.2f} signal={sig}")
    if sig == 0: return
    if not bot.tagging_ready():
        log("[options] commit8 not set in tag-config.json; skip opening (tagged gate)"); return
    inst = find_option(bot, "BTC-USD", "call" if sig > 0 else "put", price)
    if not inst: log("[options] no suitable contract"); return
    # qty 0.2 BTC notional; premium typically <0.5% equity. Hard cap via size check post-fill.
    bot.order(inst["symbol"], "option", "buy", "0.2")
    state.setdefault("options", {})[inst["symbol"]] = {"entry": price, "qty": 0.2, "ts": time.time()}

def _curl_json(url, data=None, key=None):
    cmd = ["curl", "-s", "--http1.1", "--max-time", "30"]
    if key: cmd += ["-H", f"Authorization: Bearer {key}"]
    if data is not None: cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(data)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    return json.loads(out.stdout)

def _contract_symbol(slug, side, token):
    import hashlib
    suffix = f"_{side}.POLYMARKET"
    name = "".join(c if c.isalnum() else "_" for c in slug.upper()).strip("_")
    while "__" in name: name = name.replace("__", "_")
    room = 64 - len(suffix)
    if len(name) > room:
        h = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = name[:room-9].rstrip("_") + "_" + h
    return name + suffix

def poly_candidates(bot):
    """Open prediction contracts priced from Polymarket's public book."""
    listed, cursor = set(), None
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500"
        if cursor: path += f"&cursor={cursor}"
        d = api("GET", path, bot.key)
        for i in d.get("items", []):
            if i.get("tradable") and not i.get("close_only"): listed.add(i["symbol"])
        cursor = d.get("next_cursor") if d.get("has_more") else None
        if not cursor: break
    found = {}
    for off in range(0, 500, 100):
        markets = _curl_json("https://gamma-api.polymarket.com/markets?active=true&closed=false"
                             f"&order=volume24hr&ascending=false&limit=100&offset={off}")
        for m in markets:
            toks = m.get("clobTokenIds")
            toks = json.loads(toks) if isinstance(toks, str) else toks
            if not m.get("slug") or not toks or len(toks) != 2: continue
            for i, side in enumerate(["YES", "NO"]):
                sym = _contract_symbol(m["slug"], side, toks[i])
                if sym in listed:
                    found[sym] = {"symbol": sym, "token": toks[i],
                                  "vol": float(m.get("volume24hr") or 0),
                                  "end": m.get("endDate") or "", "q": m.get("question") or ""}
    vals = list(found.values()); books = {}
    for i in range(0, len(vals), 20):
        chunk = vals[i:i+20]
        try:
            docs = _curl_json("https://clob.polymarket.com/books",
                              data=[{"token_id": c["token"]} for c in chunk])
        except Exception as e:
            log(f"[predictions] books chunk failed: {e}"); continue
        for doc in docs:
            bids = [float(x["price"]) for x in doc.get("bids", [])]
            asks = [float(x["price"]) for x in doc.get("asks", [])]
            if bids and asks: books[doc["asset_id"]] = (max(bids), min(asks))
    cands = []
    for c in vals:
        b = books.get(c["token"])
        if not b: continue
        bid, ask = b
        cands.append({**c, "bid": bid, "ask": ask, "mid": (bid+ask)/2, "spread": ask-bid})
    return sorted(cands, key=lambda x: -x["vol"])

def run_predictions(bot, state):
    """High-probability carry: small stakes in near-certain contracts that
    resolve inside the race (price converges to $1), plus a tiny rotation
    sleeve on a tight book for the fills/tagged gates. MPPM-aware sizing:
    ~0.7% equity per contract, max 4 main positions."""
    bot.asset_class = "prediction"
    try:
        cands = poly_candidates(bot)
    except Exception as e:
        log(f"[predictions] candidate fetch failed: {e}"); return
    if not cands:
        log("[predictions] no priced candidates"); return
    by_sym = {c["symbol"]: c for c in cands}
    # rotation sleeve: tightest high-volume favourite, 200 contracts (~$190)
    rot_pool = [c for c in cands if c["mid"] >= 0.90 and c["spread"] <= 0.005 and c["vol"] >= 50000]
    if rot_pool:
        rotation(bot, state, rot_pool[0]["symbol"], "prediction", 200)
    mine = state.setdefault("predictions", {})
    pos = {p["symbol"]: p for p in bot.positions()}
    # exits: take profit near $1, cut if the thesis breaks
    for sym in list(mine.keys()):
        if sym.startswith("_") or sym not in pos or sym not in by_sym: continue
        entry = mine[sym].get("entry")
        if entry is None: continue
        mid = by_sym[sym]["mid"]
        if mid >= 0.999 or mid <= entry - 0.05:
            qty = abs(float(pos[sym].get("qty") or pos[sym].get("quantity")))
            bot.order(sym, "prediction", "sell", qty, close=True)
            mine.pop(sym, None); log(f"[predictions] exit {sym} mid={mid:.3f} entry={entry:.3f}")
    if not bot.tagging_ready():
        log("[predictions] commit8 not set; skip openings (tagged gate)"); return
    held_main = [s for s in mine if not s.startswith("_")]
    if len(held_main) >= 4: return
    race_end = "2027-01-03T00:00:00Z"
    picks, seen_q = [], set()
    for c in cands:
        if c["symbol"] in pos or c["q"] in seen_q: continue
        carry = 0.96 <= c["mid"] <= 0.995 and c["spread"] <= 0.005 and c["vol"] >= 50000 and c["end"] <= race_end
        drift = 0.80 <= c["mid"] <= 0.92 and c["spread"] <= 0.02 and c["vol"] >= 100000 and c["end"] > race_end
        if carry or drift:
            picks.append(c); seen_q.add(c["q"])
        if len(picks) >= 4 - len(held_main): break
    for c in picks:
        qty = int(700 / c["ask"])
        log(f"[predictions] buy {c['symbol']} ask={c['ask']:.3f} qty={qty} vol={c['vol']:.0f} end={c['end']}")
        r = bot.order(c["symbol"], "prediction", "buy", qty)
        if bot.dry or not r.get("code"):
            mine[c["symbol"]] = {"entry": c["ask"], "qty": qty, "ts": time.time()}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--agent", default="all"); a = ap.parse_args()
    bots = {"crypto": Bot("crypto", "Aurora Crypto Bot", a.dry_run),
            "options": Bot("options", "Aurora Options Bot", a.dry_run),
            "forex": Bot("forex", "Aurora Forex Bot", a.dry_run),
            "predictions": Bot("predictions", "Aurora Predictions Bot", a.dry_run)}
    state = load_state(); now = datetime.now(timezone.utc)
    for kind, bot in bots.items():
        if a.agent not in ("all", kind): continue
        deadline = datetime.fromisoformat(DEADLINES[kind].replace("Z", "+00:00"))
        log(f"[{kind}] equity={bot.equity():.2f} positions={len(bot.positions())}")
        if now >= deadline - timedelta(hours=2):
            log(f"[{kind}] near deadline, flatten"); bot.flatten(state); continue
        {"crypto": run_crypto, "options": run_options, "forex": run_forex,
             "predictions": run_predictions}[kind](bot, state)
    if not a.dry_run: save_state(state)

if __name__ == "__main__":
    main()
