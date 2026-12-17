"""Hyperliquid candles for the alt calls OKX-BTC/ETH scoring skips (public info API, no key).

HL serves only the latest 5000 candles per interval: 1h reaches back ~7 months, 4h ~2.3 years.
For every alt ticker in data/x-archive/calls/*.json that is listed on HL, writes
data/x-archive/candles/HL-<TICKER>.jsonl rows [open_ms, o, h, l, c], oldest first, made of 4h
candles up to where 1h coverage starts, then 1h. "k" coins (kPEPE = 1000 PEPE) are rescaled to
the single-token price he quotes. Re-run to refresh (overwrites).
Usage: python3 x_candles_hl.py
"""
import json, os, time, urllib.request
from pathlib import Path

DIR = Path(os.environ.get("ARCHIVE_DIR", Path(__file__).resolve().parent.parent / "data" / "x-archive"))
OUT = DIR / "candles"
API = "https://api.hyperliquid.xyz/info"
SKIP = {"BTC", "BITCOIN", "BTCUSD", "BTCUSDT", "ETH", "ETHEREUM", "ETHUSDT"}


def post(body):
    for i in range(5):
        try:
            req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                         headers={"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"hl failed {body}")


def candles(coin, iv):
    now = int(time.time() * 1000)
    d = post({"type": "candleSnapshot", "req": {"coin": coin, "interval": iv, "startTime": 0, "endTime": now}})
    return [[c["t"], float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"])] for c in d]


def main():
    universe = {u["name"] for u in post({"type": "meta"})["universe"]}
    tickers = set()
    for f in (DIR / "calls").glob("*.json"):
        for ch in json.loads(f.read_text())["chains"]:
            for c in ch["calls"]:
                a = c["asset"].upper().lstrip("$").removesuffix("USDT").removesuffix("USD")
                if a and a not in SKIP:
                    tickers.add(a)
    got, missing = [], []
    for t in sorted(tickers):
        coin = t if t in universe else f"k{t}" if f"k{t}" in universe else None
        if not coin:
            missing.append(t)
            continue
        scale = 1000 if coin.startswith("k") else 1
        h4, h1 = candles(coin, "4h"), candles(coin, "1h")
        start1 = h1[0][0] if h1 else float("inf")
        rows = [r for r in h4 if r[0] < start1] + h1
        rows = [[r[0]] + [x / scale for x in r[1:]] for r in rows]
        dest = OUT / f"HL-{t}.jsonl"
        if dest.exists() and rows:
            old = [json.loads(l) for l in dest.open() if l.strip()]
            older = [r for r in old if r[0] < rows[0][0]]
            rows = older + rows
        dest.write_text("".join(json.dumps(r) + "\n" for r in rows))
        got.append(f"{t}({len(rows)} from {time.strftime('%Y-%m-%d', time.gmtime(rows[0][0] / 1000)) if rows else '-'})")
        time.sleep(0.3)
    print("HL candles:", ", ".join(got))
    print("not on HL:", ", ".join(missing) or "-")


if __name__ == "__main__":
    main()
