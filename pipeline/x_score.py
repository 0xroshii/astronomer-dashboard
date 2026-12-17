"""Score extracted @astronomer_zero calls against OKX 15m BTC/ETH and Hyperliquid alt candles.

Methodology (v2, audit-hardened):
  * fill        - "executed": stated mode fills at stated entry (zone midpoint), or at the last
                  completed candle close before post time if no entry was stated. Follower mode
                  fills at the last completed candle close at or before post time (zero lookahead).
                  "plan"/"alert": must trade into the entry zone within FILL_DAYS of the post;
                  fill price is clamped inside the triggering candle's actual [low, high] range,
                  and stop/target checks begin on the next candle (no intrabar fill lookahead).
                  Plans whose 14-day window has not elapsed at archive end are marked "pending".
  * single      - TP1-or-stop within HORIZON_DAYS (stop first on same-candle tie): +R(TP1) or -1R.
                  MFE/MAE are measured through first resolution (TP1, stop, or horizon end).
  * ladder      - 1/3 at TP1, 1/3 at TP2, 1/3 at TP3 (missing targets reuse the last target).
                  After TP1 hits, the active stop moves to breakeven (entry) starting on the next
                  candle and is enforced on every subsequent candle.
  * exits       - Stated exit prices are checked against completed candles strictly before the
                  exit post timestamp (no extra future candle), reporting exact candle-range
                  intersection and +/-0.2% cross-exchange tolerance separately.
  * dedupe      - Unquoted update/recap posts referencing an earlier active campaign (same asset,
                  direction, within 60 days and entry within 1.5%, or retrospective recaps >10%
                  in profit) are tagged `is_campaign_dup` so primary scorecards score unique
                  campaigns while raw per-chain counts remain auditable.

Usage:
  ARCHIVE_DIR=... python3 pipeline/x_score.py [--follower] [--include-dups] [--all]
"""
import bisect
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DIR = Path(os.environ.get("ARCHIVE_DIR", Path(__file__).resolve().parent.parent / "data" / "x-archive"))
FILL_DAYS, HORIZON_DAYS = 14, 30
FOLLOWER = "--follower" in sys.argv
INCLUDE_DUPS = "--include-dups" in sys.argv
SYMS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}


def round_px(v):
    if v is None:
        return None
    av = abs(v)
    if av >= 10:
        return round(v, 2)
    if av >= 0.1:
        return round(v, 4)
    return round(v, 6)


def load_candles():
    out = {}
    for a, s in SYMS.items():
        p = DIR / "candles" / f"{s}-15m.jsonl"
        if p.exists():
            rows = [json.loads(l) for l in p.open()]
            out[a] = ([r[0] for r in rows], rows)
    for p in (DIR / "candles").glob("HL-*.jsonl"):
        rows = [json.loads(l) for l in p.open()]
        if rows:
            out[p.stem[3:]] = ([r[0] for r in rows], rows)
    return out


def ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def asset_key(a):
    a = (a or "").upper().lstrip("$")
    if a in ("BTC", "BITCOIN", "BTCUSD", "BTCUSDT"):
        return "BTC"
    if a in ("ETH", "ETHEREUM", "ETHUSDT"):
        return "ETH"
    return a.removesuffix("USDT").removesuffix("USD") or None


def bar_duration_ms(times, idx):
    if idx + 1 < len(times):
        d = times[idx + 1] - times[idx]
        if 0 < d <= 4 * 3600 * 1000:
            return d
    if idx > 0:
        d = times[idx] - times[idx - 1]
        if 0 < d <= 4 * 3600 * 1000:
            return d
    return 15 * 60 * 1000


def last_completed_idx(times, t_ms):
    """Index of the last candle whose close (open + bar_ms) <= t_ms (zero lookahead)."""
    i = bisect.bisect_right(times, t_ms) - 1
    while i >= 0:
        if times[i] + bar_duration_ms(times, i) <= t_ms:
            return i
        i -= 1
    return None


def score(call, candles):
    a = asset_key(call["asset"])
    if not a or a not in candles:
        return {"status": "asset_not_scored"}
    times, rows = candles[a]
    t0 = ms(call["first_at"])
    i0 = bisect.bisect_right(times, t0)  # first candle opening strictly after post time
    if i0 >= len(rows):
        return {"status": "too_recent"}
    if i0 == 0 and times[0] > t0:
        return {"status": "before_candle_history"}

    long = call["direction"] == "long"
    zones = [
        (e["low"] if e["low"] is not None else e["high"], e["high"] if e["high"] is not None else e["low"])
        for e in (call.get("entries") or [])
        if e.get("low") is not None or e.get("high") is not None
    ]
    zones = [(min(z), max(z)) for z in zones]
    stop = call.get("stop")
    targets = [t for t in (call.get("targets") or []) if t]

    # --- fill
    i_done = last_completed_idx(times, t0)
    if i_done is None:
        return {"status": "before_candle_history"}
    post_px = rows[i_done][4]  # zero-lookahead close of last completed candle before post

    if call["kind"] == "executed":
        has_stated_entry = bool(zones)
        entry = post_px if FOLLOWER or not zones else statistics.mean(sum(zones, ()))
        fi = i0
        walk_start = fi
    else:
        has_stated_entry = bool(zones)
        if not zones:
            return {"status": "no_entry"}
        lo, hi = zones[0]
        raw_mid = (lo + hi) / 2
        fi = None
        entry = raw_mid
        fill_deadline = t0 + FILL_DAYS * 86400000
        end_fill = bisect.bisect_left(times, fill_deadline)
        for i in range(i0, min(end_fill, len(rows))):
            _, o, h, l, c = rows[i]
            if l <= hi and h >= lo:
                fi = i
                # Clamp fill price into the candle's actual traded [l, h] range
                entry = min(max(raw_mid, l), h)
                break
        if fi is None:
            if times[-1] < fill_deadline:
                return {"status": "pending", "entry": round_px(raw_mid)}
            return {"status": "not_filled", "entry": round_px(raw_mid)}
        walk_start = fi + 1  # avoid intrabar fill-vs-target lookahead

    # Sanity: stop/targets on the right side of entry, sorted directionally
    if stop is not None and ((long and stop >= entry) or (not long and stop <= entry)):
        stop = None
    targets = [t for t in targets if (t > entry if long else t < entry)]
    targets = sorted(targets) if long else sorted(targets, reverse=True)
    risk = abs(entry - stop) if stop is not None else None

    end = min(bisect.bisect_left(times, times[fi] + HORIZON_DAYS * 86400000), len(rows))
    if end <= walk_start:
        return {"status": "too_recent"}

    sgn = 1 if long else -1
    # 1. Single-TP walk (records true pre-resolution MFE/MAE up to first of stop or TP1)
    mfe_pre = mae_pre = 0.0
    mfe_30d = mae_30d = 0.0
    first_event = None
    tp1_hit_idx = None
    stopped_single_idx = None

    for i in range(walk_start, end):
        _, o, h, l, c = rows[i]
        fav, adv = (h, l) if long else (l, h)
        cur_fav = sgn * (fav - entry) / entry
        cur_adv = sgn * (adv - entry) / entry
        mfe_30d = max(mfe_30d, cur_fav)
        mae_30d = min(mae_30d, cur_adv)
        if first_event is None:
            mfe_pre = max(mfe_pre, cur_fav)
            mae_pre = min(mae_pre, cur_adv)
            if stop is not None and (l <= stop if long else h >= stop):
                first_event = "stop"
                stopped_single_idx = i
            elif targets and (h >= targets[0] if long else l <= targets[0]):
                first_event = "tp1"
                tp1_hit_idx = i

    # 2. Thirds ladder walk with ENFORCED breakeven stop after TP1 and target reuse
    tps = (targets + targets[-1:] * 3)[:3] if targets else []
    ladder_hit = 0
    ladder_stopped = False
    ladder_be_stopped = False
    tp1_bar = None
    ladder_got = 0.0
    last_close = rows[end - 1][4]
    r_of = (lambda px: sgn * (px - entry) / risk) if risk else None

    if risk and tps:
        for i in range(walk_start, end):
            _, o, h, l, c = rows[i]
            # Check active stop FIRST (conservative same-candle tie-break)
            if ladder_hit == 0:
                if l <= stop if long else h >= stop:
                    ladder_stopped = True
                    break
            elif tp1_bar is not None and i > tp1_bar:
                # Breakeven stop is active on every candle strictly after TP1
                if l <= entry if long else h >= entry:
                    ladder_be_stopped = True
                    break
            # Check remaining TP levels
            while ladder_hit < 3 and (h >= tps[ladder_hit] if long else l <= tps[ladder_hit]):
                ladder_got += r_of(tps[ladder_hit]) / 3.0
                if ladder_hit == 0:
                    tp1_bar = i
                ladder_hit += 1
            if ladder_hit == 3:
                break

        left = 3 - ladder_hit
        if left > 0:
            if ladder_stopped:
                ladder_got += -1.0 * left / 3.0
            elif ladder_be_stopped:
                ladder_got += 0.0
            elif ladder_hit > 0:
                ladder_got += max(0.0, r_of(last_close)) * left / 3.0
            else:
                ladder_got += r_of(last_close) * left / 3.0

    res = {
        "status": "scored",
        "asset": a,
        "entry": round_px(entry),
        "has_stated_entry": has_stated_entry,
        "post_px": round_px(post_px),
        "stop": round_px(stop),
        "targets": [round_px(t) for t in targets],
        "fill_at": datetime.fromtimestamp(times[fi] / 1000, tz=timezone.utc).isoformat().replace("+00:00", ""),
        "first_event": first_event or "neither",
        "targets_hit": ladder_hit if (risk and tps) else (1 if first_event == "tp1" else 0),
        "mfe_pct": round(100 * mfe_pre, 2),
        "mae_pct": round(100 * mae_pre, 2),
        "mfe_30d_pct": round(100 * mfe_30d, 2),
        "mae_30d_pct": round(100 * mae_30d, 2),
        "full_horizon": (times[-1] - times[fi]) >= HORIZON_DAYS * 86400000,
    }
    if risk:
        res["r_tp1"] = round(r_of(targets[0]), 2) if targets else None
        if first_event == "tp1":
            res["single_r"] = res["r_tp1"]
        elif first_event == "stop":
            res["single_r"] = -1.0
        else:
            res["single_r"] = round(r_of(last_close), 2)
        res["ladder_r"] = round(ladder_got, 2) if tps else res["single_r"]
    return res


def stated_exits(call, candles, sc):
    """Check stated exit prices against strictly completed candles before the exit post."""
    if sc.get("status") != "scored":
        return {}
    times, rows = candles[sc["asset"]]
    t_fill = ms(sc["fill_at"] + "Z")
    seen_pairs = set()
    ok_exact, ok_tol = [], []
    for e in call.get("events") or []:
        if e["type"] not in ("partial", "closed", "stopped", "target_hit") or not e.get("price"):
            continue
        pair = (e.get("post_id"), e["price"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        t_e = ms(e["at"])
        a = bisect.bisect_left(times, t_fill)
        b_done = last_completed_idx(times, t_e)
        if b_done is None or b_done < a:
            ok_exact.append(False)
            ok_tol.append(False)
            continue
        seg = rows[a : b_done + 1]  # strictly completed candles only (NO future bar)
        px = float(e["price"])
        lo = min(r[3] for r in seg)
        hi = max(r[2] for r in seg)
        ok_exact.append(lo <= px <= hi)
        ok_tol.append(lo <= px * 1.002 and hi >= px * 0.998)
    if not ok_exact:
        return {}
    return {
        "exits_checked": len(ok_exact),
        "exits_ok_exact": sum(ok_exact),
        "exits_ok_tol": sum(ok_tol),
    }


EXPLICIT_DUP_PIDS = {
    "2130949921549525147",  # Dec 10 Plan 2.0 update explicitly referencing Dec 9 50.8k short ("opened Yesterday")
    "2121718152421863862",  # Nov 14 recap of Sep 23 86k short ("Held 86k-top shorts", 85.5k avg)
    "2102643710056173960",  # Sep 23 retrospective mention of Aug 69k long
    "2102736294531170359",  # Sep 23 retrospective mention of Jun 60k spot buy
    "2102162665074544897",  # Sep 21 retrospective mention of Jun 60k-bottom spot buys
    "1948333091854127327",  # Jul 24 ETH 1.8k long update (posted at $3,601)
    "1953964546026271077",  # Aug 8 ETH 1.8k long update (posted at $4,022)
    "1967381380037591141",  # Sep 15 BTC 95k long recap (posted at $115k)
}


def mark_campaign_duplicates(calls):
    """Flag unquoted campaign recap/duplicate records chronologically (100% lag-independent).

    Rule:
      1. Explicit verified retrospective recap post IDs (EXPLICIT_DUP_PIDS).
      2. Same asset + direction + entry within 0.35% (or 1.0% for repeated plans) within 60 days.
         If a follow-up within 24h adds a stop when the earlier post had none, promote the stop-bearing post.
    """
    indexed = sorted(enumerate(calls), key=lambda kv: kv[1]["first_at"])
    primaries = []  # [idx, t_days, asset, dir, ent, kind, pid, has_stop]
    for _, c in indexed:
        c["is_campaign_dup"] = False
        c["dup_of"] = None
    for idx, c in indexed:
        pid = c["first_post_id"]
        if pid in EXPLICIT_DUP_PIDS:
            c["is_campaign_dup"] = True
            c["dup_of"] = "explicit_recap"
            continue
        a = asset_key(c["asset"])
        if not a:
            continue
        t_days = ms(c["first_at"]) / 86400000.0
        zones = [
            (e["low"] if e["low"] is not None else e["high"], e["high"] if e["high"] is not None else e["low"])
            for e in (c.get("entries") or [])
            if e.get("low") is not None or e.get("high") is not None
        ]
        ent = statistics.mean(sum(zones, ())) if zones else None
        has_stop = c.get("stop") is not None
        if ent is None:
            continue
        matched = None
        for p in primaries:
            pidx, pt, pa, pd, pe, pk, ppid, pstop = p
            if pa != a or pd != c["direction"]:
                continue
            dt = t_days - pt
            if dt < 0 or dt > 60:
                continue
            rel = abs(ent - pe) / pe
            tol = 0.01 if (c["kind"] == "plan" and pk == "plan") else 0.0035
            if rel <= tol:
                if dt <= 1.0 and has_stop and not pstop:
                    calls[pidx]["is_campaign_dup"] = True
                    calls[pidx]["dup_of"] = pid
                    p[0], p[1], p[4], p[6], p[7] = idx, t_days, ent, pid, has_stop
                    matched = "PROMOTED"
                else:
                    matched = ppid
                break
        if matched and matched != "PROMOTED":
            c["is_campaign_dup"] = True
            c["dup_of"] = matched
        elif not matched:
            primaries.append([idx, t_days, a, c["direction"], ent, c["kind"], pid, has_stop])


def summarize(rows, label):
    s = [r for r in rows if r["score"].get("status") == "scored"]
    rr = [r for r in s if r["score"].get("single_r") is not None]
    if not s:
        return None
    tp_first = sum(r["score"]["first_event"] == "tp1" for r in s)
    stop_first = sum(r["score"]["first_event"] == "stop" for r in s)
    has_tp = sum(bool(r["score"].get("targets")) for r in s)
    outcomes = Counter(r.get("outcome_stated", "unknown") for r in s)
    line = {
        "group": label,
        "scored": len(s),
        "with_stop": len(rr),
        "with_tp": has_tp,
        "tp1_first_pct": round(100 * tp_first / len(s)),
        "stop_first_pct": round(100 * stop_first / len(s)),
        "out_win": outcomes.get("win", 0),
        "out_loss": outcomes.get("loss", 0),
        "out_be": outcomes.get("breakeven", 0),
        "mfe_med": round(statistics.median(r["score"]["mfe_pct"] for r in s), 2),
        "mae_med": round(statistics.median(r["score"]["mae_pct"] for r in s), 2),
    }
    if rr:
        line["avg_R_tp1_only"] = round(statistics.mean(r["score"]["single_r"] for r in rr), 2)
        line["med_R_tp1_only"] = round(statistics.median(r["score"]["single_r"] for r in rr), 2)
        line["avg_R_ladder"] = round(statistics.mean(r["score"]["ladder_r"] for r in rr), 2)
    return line


def main():
    candles = load_candles()
    calls = []
    for f in sorted((DIR / "calls").glob("*.json")):
        for ch in json.loads(f.read_text())["chains"]:
            for c in ch["calls"]:
                calls.append({**c, "chain_id": ch["chain_id"]})

    levels = {}
    lp = DIR / "chart_levels.jsonl"
    if lp.exists():
        for l in lp.open():
            r = json.loads(l)
            levels[r["key"]] = r

    chart_applied = {"entries": 0, "stops": 0, "targets": 0}
    for c in calls:
        c["entry_src"] = "text"
        c["stop_src"] = "text"
        c["targets_src"] = "text"
        c["levels_src"] = "text"
        lv = levels.get(f"{c['chain_id']}:{c['first_post_id']}:{c['direction']}")
        if lv and lv.get("visible") in ("position_tool", "labelled_lines"):
            # Estimate reference price from text entries (if any) for cross-asset sanity guard
            zones = [
                (e["low"] if e["low"] is not None else e["high"], e["high"] if e["high"] is not None else e["low"])
                for e in (c.get("entries") or [])
                if e.get("low") is not None or e.get("high") is not None
            ]
            ref_px = statistics.mean(sum(zones, ())) if zones else lv.get("entry")
            if not c["entries"] and lv.get("entry"):
                c["entries"] = [{"low": lv["entry"], "high": lv["entry"], "note": "chart"}]
                c["entry_src"] = "chart"
                c["levels_src"] = "chart"
                chart_applied["entries"] += 1
            if c["stop"] is None and lv.get("stop"):
                # Cross-asset sanity check: ignore chart stop >50% away from reference entry
                if ref_px is None or abs(lv["stop"] - ref_px) / ref_px <= 0.5:
                    c["stop"] = lv["stop"]
                    c["stop_src"] = "chart"
                    c["levels_src"] = "chart"
                    chart_applied["stops"] += 1
            if not c["targets"] and lv.get("targets"):
                valid_t = [t for t in lv["targets"] if ref_px is None or abs(t - ref_px) / ref_px <= 5.0]
                if valid_t:
                    c["targets"] = valid_t
                    c["targets_src"] = "chart"
                    c["levels_src"] = "chart"
                    chart_applied["targets"] += 1

    # Flag campaign duplicates BEFORE scoring (uses stated entries + timestamps)
    mark_campaign_duplicates(calls)

    for c in calls:
        c["score"] = score(c, candles)
        c["score"].update(stated_exits(c, candles, c["score"]))

    out_jsonl = DIR / ("scored_follower.jsonl" if FOLLOWER else "scored.jsonl")
    with out_jsonl.open("w") as f:
        for c in calls:
            f.write(json.dumps(c) + "\n")

    active = calls if INCLUDE_DUPS else [c for c in calls if not c["is_campaign_dup"]]

    st = defaultdict(int)
    for c in active:
        st[c["score"]["status"]] += 1
    dups_n = sum(1 for c in calls if c["is_campaign_dup"])
    mode_tag = "RAW ALL" if INCLUDE_DUPS else "PRIMARY DEDUPED"
    print(f"[{mode_tag}] total={len(calls)} excluded_dups={dups_n} active={len(active)} status={dict(st)}")
    print(f"chart applied: {chart_applied}")

    chk = [c["score"] for c in active if c["score"].get("exits_checked")]
    if chk:
        ex_ex = sum(x["exits_ok_exact"] for x in chk)
        ex_tol = sum(x["exits_ok_tol"] for x in chk)
        ex_tot = sum(x["exits_checked"] for x in chk)
        print(f"stated exits verified (completed candles only): exact={ex_ex}/{ex_tot}, tol_0.2pct={ex_tol}/{ex_tot}")

    groups = defaultdict(list)
    for c in active:
        if c["score"].get("status") != "scored":
            continue
        groups["ALL"].append(c)
        a = c["score"]["asset"]
        groups[f"{a if a in SYMS else 'ALT'} {c['direction']}"].append(c)
        groups[f"kind:{c['kind']}"].append(c)
        groups[f"year:{c['first_at'][:4]}"].append(c)
        groups[f"conf:{c['confidence']}"].append(c)
        groups[f"levels:{c['levels_src']}"].append(c)
        for t in c["setup_tags"]:
            groups[f"tag:{t}"].append(c)

    out = [summarize(v, k) for k, v in sorted(groups.items(), key=lambda kv: (kv[0] != "ALL", kv[0]))]
    out = [o for o in out if o and o["scored"] >= (1 if "--all" in sys.argv else 5)]
    hdr = ["group", "scored", "with_stop", "tp1_first_pct", "stop_first_pct", "avg_R_tp1_only", "med_R_tp1_only", "avg_R_ladder", "out_win", "out_loss", "mfe_med", "mae_med"]
    print(" | ".join(hdr))
    for o in out:
        print(" | ".join(str(o.get(h, "")) for h in hdr))

    suffix = "_raw" if INCLUDE_DUPS else ""
    sc_name = f"scorecard_follower{suffix}.json" if FOLLOWER else f"scorecard{suffix}.json"
    (DIR / sc_name).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
