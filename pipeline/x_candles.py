"""Download OKX USDT-perp 15m candles for scoring (public endpoint, no key).

Writes data/x-archive/candles/<SYMBOL>-15m.jsonl rows [open_ms, o, h, l, c], oldest first.
Resumable: continues after the last stored candle. Uses OKX public history-candles API.
Usage: python3 x_candles.py [BTCUSDT ETHUSDT ...]
"""
import json, os, sys, time, urllib.request
from pathlib import Path

DIR = Path(os.environ.get("ARCHIVE_DIR", Path(__file__).resolve().parent.parent / "data" / "x-archive")) / "candles"
DIR.mkdir(parents=True, exist_ok=True)
START_MS = 1619827200000  # 2021-05-01
STEP = 15 * 60 * 1000
INST = {"BTCUSDT": "BTC-USDT-SWAP", "ETHUSDT": "ETH-USDT-SWAP"}


def fetch(inst, before_ms):
    """Up to 100 confirmed candles strictly newer than before_ms (OKX `before` = newer than)."""
    url = (f"https://www.okx.com/api/v5/market/history-candles?instId={inst}&bar=15m"
           f"&before={before_ms}&after={before_ms + 101 * STEP}&limit=100")
    for i in range(8):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.7.1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            if d.get("code") == "0":
                return sorted(([int(k[0])] + [float(x) for x in k[1:5]] for k in d["data"] if k[8] == "1"),
                              key=lambda k: k[0])
        except Exception:
            pass
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"okx failed {inst} {before_ms}")


def main():
    for sym in sys.argv[1:] or ["BTCUSDT", "ETHUSDT"]:
        path = DIR / f"{sym}-15m.jsonl"
        last = START_MS - STEP
        if path.exists():
            with path.open() as f:
                for line in f:
                    last = json.loads(line)[0]
        now = int(time.time() * 1000)
        n = 0
        with path.open("a") as f:
            cur = last
            while cur < now - 2 * STEP:
                rows = [k for k in fetch(INST[sym], cur) if k[0] > last]
                for k in rows:
                    f.write(json.dumps(k) + "\n")
                n += len(rows)
                if rows:
                    last = rows[-1][0]
                cur += 100 * STEP  # advance even across exchange gaps
                time.sleep(0.12)   # OKX limit: 20 req / 2 s
        print(f"{sym}: +{n} candles, last={time.strftime('%Y-%m-%d %H:%M', time.gmtime(last / 1000))}", flush=True)


if __name__ == "__main__":
    main()
