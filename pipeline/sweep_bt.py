"""Liquidity-sweep detector + walk-forward backtest (layers 1-3 of the Astronomer agent).

Levels (no lookahead): previous day / week (Mon open) / month high+low, and confirmed daily pivots
(k bars each side, active only after confirmation). A level is consumed the first time price
trades through it.

Signal on 1h bars: price runs through a level by >= depth, then a 1h candle CLOSES back on the
original side within `reclaim` bars (the sweep bar itself counts) -> fade the run.
  long  = support swept and reclaimed, short = resistance swept and reclaimed.

Trade (one at a time): entry at the reclaim close ("close") or a resting limit at the level within
12h ("retest"); stop beyond the sweep extreme + buffer; TP1/2/3 = tp1R x (1, 1.75, 2.5); thirds,
stop -> breakeven after TP1, 14-day horizon. Walked on 15m candles, stop first when both hit in one
candle. Fees: 0.06% of notional per round trip, charged in R.

Train 2021-05 .. 2024-12, test 2025-01 .. now. Baseline = same direction, stop %, and targets at
random times (chance). Also checks how many of Astronomer's BTC entries sat on a detector level.
Usage: python3 sweep_bt.py [BTCUSDT]
"""
import bisect, itertools, json, os, random, statistics as st, sys
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

DIR = Path(os.environ.get("ARCHIVE_DIR", Path(__file__).resolve().parent.parent / "data" / "x-archive"))
OUT = DIR / "sweep"
OUT.mkdir(exist_ok=True)
SYM = sys.argv[1] if len(sys.argv) > 1 else "BTCUSDT"
SPLIT = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
HOUR, DAY = 3600_000, 86400_000
FEE = 0.0006
HORIZON = 14 * DAY
LADDER = (1.0, 1.75, 2.5)

M = [json.loads(l) for l in (DIR / "candles" / f"{SYM}-15m.jsonl").open()]
MT = [r[0] for r in M]


def bars(rows, key):
    out, cur = [], None
    for t, o, h, l, c in rows:
        k = key(t)
        if cur and cur[0] == k:
            cur[3], cur[4], cur[5] = max(cur[3], h), min(cur[4], l), c
        else:
            if cur:
                out.append(cur)
            cur = [k, t, o, h, l, c]
    out.append(cur)
    return out  # [key, open_ms, o, h, l, c]


H = bars(M, lambda t: t // HOUR)
D = bars(M, lambda t: t // DAY)


def month_key(t):
    d = datetime.fromtimestamp(t / 1000, timezone.utc)
    return d.year * 12 + d.month


def level_events(sources, k=3):
    """(activate_ms, price, side, src); side 'sup' (lows) or 'res' (highs)."""
    ev = []
    if "day" in sources:
        for i in range(len(D) - 1):
            ev += [(D[i + 1][1], D[i][4], "sup", "day"), (D[i + 1][1], D[i][3], "res", "day")]
    if "week" in sources:
        W = bars(M, lambda t: (t // DAY + 3) // 7)
        for i in range(len(W) - 1):
            ev += [(W[i + 1][1], W[i][4], "sup", "week"), (W[i + 1][1], W[i][3], "res", "week")]
    if "month" in sources:
        Mo = bars(M, month_key)
        for i in range(len(Mo) - 1):
            ev += [(Mo[i + 1][1], Mo[i][4], "sup", "month"), (Mo[i + 1][1], Mo[i][3], "res", "month")]
    if "piv" in sources:
        for i in range(k, len(D) - k - 1):
            hs, ls = [D[j][3] for j in range(i - k, i + k + 1)], [D[j][4] for j in range(i - k, i + k + 1)]
            act = D[i + k + 1][1]
            if D[i][3] == max(hs):
                ev.append((act, D[i][3], "res", "piv"))
            if D[i][4] == min(ls):
                ev.append((act, D[i][4], "sup", "piv"))
    return sorted(ev)


LEVELSETS = {"piv": ("piv",), "wm": ("week", "month"), "piv+wm": ("piv", "week", "month"),
             "all": ("day", "piv", "week", "month")}
EVENTS = {name: level_events(src) for name, src in LEVELSETS.items()}


def signals(levelset, depth, reclaim, maxdepth=0.04, life=180 * DAY):
    ev = EVENTS[levelset]
    active, pending, out, e = [], [], [], 0
    for j in range(1, len(H)):
        _, t, o, h, l, c = H[j]
        while e < len(ev) and ev[e][0] <= t:
            active.append(list(ev[e]))
            e += 1
        # pending sweeps: wait for a close back on the original side
        keep = []
        for p in pending:
            p["ext"] = min(p["ext"], l) if p["side"] == "sup" else max(p["ext"], h)
            L = p["L"]
            if abs(p["ext"] - L) / L > maxdepth:
                continue
            if (p["side"] == "sup" and c > L) or (p["side"] == "res" and c < L):
                out.append({"t": t + HOUR, "dir": "long" if p["side"] == "sup" else "short", "L": L,
                            "ext": p["ext"], "close": c, "src": p["src"], "swept_at": p["t"]})
            elif j - p["j"] < reclaim - 1:
                keep.append(p)
        pending = keep
        nxt = []
        for a in active:
            act, L, side, src = a
            if t - act > life:
                continue
            if side == "sup" and l < L:
                if l < L * (1 - depth) and H[j - 1][5] > L:
                    p = {"L": L, "side": side, "src": src, "j": j, "t": t, "ext": l}
                    if c > L:
                        out.append({"t": t + HOUR, "dir": "long", "L": L, "ext": l, "close": c, "src": src, "swept_at": t})
                    elif reclaim > 1:
                        pending.append(p)
                continue  # consumed
            if side == "res" and h > L:
                if h > L * (1 + depth) and H[j - 1][5] < L:
                    p = {"L": L, "side": side, "src": src, "j": j, "t": t, "ext": h}
                    if c < L:
                        out.append({"t": t + HOUR, "dir": "short", "L": L, "ext": h, "close": c, "src": src, "swept_at": t})
                    elif reclaim > 1:
                        pending.append(p)
                continue
            nxt.append(a)
        active = nxt
    return out


def walk(i, entry, stop, long, tp1R):
    """Walk 15m candles from index i. Returns (R gross, exit index)."""
    risk = abs(entry - stop)
    sg = 1 if long else -1
    tps = [entry + sg * m * tp1R * risk for m in LADDER]
    end_t = MT[i] + HORIZON
    got, hit, cur_stop = 0.0, 0, stop
    k = i
    while k < len(M) and M[k][0] < end_t:
        _, o, h, l, c = M[k]
        if (l <= cur_stop) if long else (h >= cur_stop):
            got += (3 - hit) / 3 * sg * (cur_stop - entry) / risk
            return got, k
        while hit < 3 and ((h >= tps[hit]) if long else (l <= tps[hit])):
            got += sg * (tps[hit] - entry) / risk / 3
            hit += 1
            cur_stop = entry
        if hit == 3:
            return got, k
        k += 1
    k = max(i, min(k - 1, len(M) - 1))
    return got + (3 - hit) / 3 * sg * (M[k][4] - entry) / risk, k


def trades(sigs, mode, buf, tp1R, maxrisk, minrisk=0.002):
    res, busy = [], 0
    for s in sigs:
        if s["t"] < busy:
            continue
        long = s["dir"] == "long"
        stop = s["ext"] * (1 - buf) if long else s["ext"] * (1 + buf)
        i = bisect.bisect_left(MT, s["t"])
        if i >= len(M):
            break
        if mode == "close":
            entry, fi = s["close"], i
        else:
            entry = s["L"] * (1.0005 if long else 0.9995)
            fi = None
            for k in range(i, min(i + 48, len(M))):
                if (M[k][3] <= entry) if long else (M[k][2] >= entry):
                    fi = k
                    break
            if fi is None:
                continue
        rp = abs(entry - stop) / entry
        if rp > maxrisk or rp < minrisk or (long and stop >= entry) or (not long and stop <= entry):
            continue
        r, xk = walk(fi, entry, stop, long, tp1R)
        r -= FEE / rp
        res.append({"t": MT[fi], "exit_t": MT[xk], "dir": s["dir"], "src": s["src"], "entry": entry, "stop": stop,
                    "risk_pct": round(100 * rp, 3), "R": round(r, 3)})
        busy = MT[xk]
    return res


def baseline(tr, tp1R, draws=20, seed=7):
    rng = random.Random(seed)
    out = []
    for x in tr:
        lo, hi = (0, bisect.bisect_left(MT, SPLIT)) if x["t"] < SPLIT else (bisect.bisect_left(MT, SPLIT), len(M) - 1400)
        for _ in range(draws):
            i = rng.randrange(lo, hi)
            e = M[i][4]
            long = x["dir"] == "long"
            rp = x["risk_pct"] / 100
            stop = e * (1 - rp) if long else e * (1 + rp)
            r, _ = walk(i + 1, e, stop, long, tp1R)
            out.append(r - FEE / rp)
    return out


def stats(tr):
    if not tr:
        return {"n": 0}
    rs = [x["R"] for x in tr]
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    gains, losses = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
    return {"n": len(rs), "win": round(100 * sum(r > 0 for r in rs) / len(rs)), "avgR": round(st.mean(rs), 3),
            "totR": round(sum(rs), 1), "maxDD_R": round(dd, 1), "PF": round(gains / losses, 2) if losses else None}


GRID_SIG = list(itertools.product(LEVELSETS, (0.0005, 0.002, 0.005), (1, 3, 6)))
GRID_TR = list(itertools.product(("close", "retest"), (0.001, 0.003), (1.5, 2.0, 3.0), (0.03, 0.05)))


def run_sig(cfg):
    ls, depth, rec = cfg
    sigs = signals(ls, depth, rec)
    rows = []
    for mode, buf, tp, mr in GRID_TR:
        tr = trades(sigs, mode, buf, tp, mr)
        trn = [x for x in tr if x["exit_t"] < SPLIT]
        tst = [x for x in tr if x["t"] >= SPLIT]
        rows.append({"levels": ls, "depth": depth, "reclaim": rec, "entry": mode, "buf": buf, "tp1R": tp,
                     "maxrisk": mr, "train": stats(trn), "test": stats(tst)})
    return rows


def astronomer_check(levelset="all", tol=0.002, life=180 * DAY, unconsumed_only=False, deduped=True):
    """Share of his BTC entries within tol of a level, vs random offsets."""
    ev = EVENTS[levelset]
    calls = [json.loads(l) for l in (DIR / "scored.jsonl").open()]
    calls = [
        c for c in calls
        if c["score"].get("status") == "scored"
        and c["score"]["asset"] == SYM[:3]
        and (not deduped or not c.get("is_campaign_dup"))
    ]
    calls.sort(key=lambda c: c["first_at"])
    rng = random.Random(1)
    hit = base = n = 0

    if unconsumed_only:
        # Walk 15m bars chronologically, retiring any level crossed by a completed bar
        active = []  # [act_ms, price, side]
        ei = mi = 0
        for c in calls:
            t = int(datetime.fromisoformat(c["first_at"].replace("Z", "+00:00")).timestamp() * 1000)
            while mi < len(M) and M[mi][0] + 900_000 <= t:
                mt, _, mh, ml, _ = M[mi]
                while ei < len(ev) and ev[ei][0] <= mt:
                    active.append((ev[ei][0], ev[ei][1], ev[ei][2]))
                    ei += 1
                active = [
                    a for a in active
                    if (mt - a[0] <= life) and not ((a[2] == "sup" and ml < a[1]) or (a[2] == "res" and mh > a[1]))
                ]
                mi += 1
            lv = [a[1] for a in active if t - a[0] <= life]
            if not lv:
                continue
            n += 1
            px = c["score"]["entry"]
            hit += any(abs(x - px) / px <= tol for x in lv)
            for _ in range(20):
                q = px * (1 + rng.uniform(-0.06, 0.06))
                base += any(abs(x - q) / q <= tol for x in lv) / 20
    else:
        times = [e[0] for e in ev]
        for c in calls:
            t = int(datetime.fromisoformat(c["first_at"].replace("Z", "+00:00")).timestamp() * 1000)
            i = bisect.bisect_right(times, t)
            lv = [e[1] for e in ev[max(0, i - 2000):i] if t - e[0] <= life]
            if not lv:
                continue
            n += 1
            px = c["score"]["entry"]
            hit += any(abs(x - px) / px <= tol for x in lv)
            for _ in range(20):
                q = px * (1 + rng.uniform(-0.06, 0.06))
                base += any(abs(x - q) / q <= tol for x in lv) / 20
    return {"calls": n, "on_level_pct": round(100 * hit / n) if n else 0, "chance_pct": round(100 * base / n) if n else 0}


def main():
    with Pool(6) as pool:
        rows = [r for rs in pool.map(run_sig, GRID_SIG) for r in rs]
    (OUT / f"{SYM}-grid.json").write_text(json.dumps(rows))
    ok = [r for r in rows if r["train"]["n"] >= 40]
    ok.sort(key=lambda r: r["train"]["avgR"], reverse=True)
    pos_train = sum(r["train"]["avgR"] > 0 for r in ok)
    pos_test = sum(r["test"].get("avgR", -9) > 0 for r in ok)
    print(f"{SYM}: {len(rows)} configs, {len(ok)} with >=40 train trades; avgR>0 in train {pos_train}, in test {pos_test}")
    print("top 8 by TRAIN avgR -> their TEST result:")
    for r in ok[:8]:
        print(f"  {r['levels']:7} d={r['depth']:<6} rec={r['reclaim']} {r['entry']:6} buf={r['buf']} tp1={r['tp1R']} maxrisk={r['maxrisk']}"
              f" | train {r['train']} | test {r['test']}")
    best = ok[0]
    sigs = signals(best["levels"], best["depth"], best["reclaim"])
    tr = trades(sigs, best["entry"], best["buf"], best["tp1R"], best["maxrisk"])
    tst = [x for x in tr if x["t"] >= SPLIT]
    bl = baseline(tst, best["tp1R"])
    bl_mean = round(st.mean(bl), 3)
    bl_pos = round(100 * sum(b > 0 for b in bl) / len(bl))
    print(f"best config test avgR {stats(tst).get('avgR')} vs random-entry baseline avgR {bl_mean} "
          f"(n={len(bl)}); share of baseline draws >0: {bl_pos}%")
    by = {}
    for x in tst:
        by.setdefault(f"{x['dir']}/{x['src']}", []).append(x)
    print("best config test by direction/level source:", {k: stats(v) for k, v in sorted(by.items())})
    (OUT / f"{SYM}-best-trades.json").write_text(json.dumps({"config": best, "trades": tr}, indent=1))

    align_hist = {
        "week_month": astronomer_check("wm", tol=0.002, unconsumed_only=False, deduped=True),
        "pivots": astronomer_check("piv", tol=0.002, unconsumed_only=False, deduped=True),
        "all_levels": astronomer_check("all", tol=0.002, unconsumed_only=False, deduped=True),
    }
    align_live = {
        "week_month": astronomer_check("wm", tol=0.002, unconsumed_only=True, deduped=True),
        "pivots": astronomer_check("piv", tol=0.002, unconsumed_only=True, deduped=True),
        "all_levels": astronomer_check("all", tol=0.002, unconsumed_only=True, deduped=True),
    }
    summary = {
        "random_baseline_test_r": bl_mean,
        "random_baseline_n": len(bl),
        "random_baseline_pos_trade_pct": bl_pos,
        "level_alignment_02pct_historical": align_hist,
        "level_alignment_02pct_unconsumed": align_live,
    }
    (OUT / f"{SYM}-summary.json").write_text(json.dumps(summary, indent=1))
    print("alignment (0.2%, deduped, historical 180d):", align_hist)
    print("alignment (0.2%, deduped, unconsumed live):", align_live)


if __name__ == "__main__":
    main()
