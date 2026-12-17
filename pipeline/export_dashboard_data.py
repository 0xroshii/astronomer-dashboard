"""Export sanitized public study & candle JSON for the Lightweight Charts dashboard.

Reads the local x-archive outputs (scored*.jsonl, scorecard*.json, liqtest/results.json,
sweep/BTCUSDT-grid.json, sweep/BTCUSDT-summary.json, and OKX 15m candles) and writes
compact, privacy-safe JSON files to docs/data/ with zero raw tweet text dumps, zero
credentials, zero local paths, and zero hardcoded statistics.

Usage:
  ARCHIVE_DIR=/path/to/data/x-archive python3 pipeline/export_dashboard_data.py
"""
import json
import os
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = Path(os.environ.get("ARCHIVE_DIR", ROOT / "data" / "x-archive"))
OUT = ROOT / "docs" / "data"
OUT.mkdir(parents=True, exist_ok=True)


def aggregate_candles(path: Path, bucket_sec: int, min_sec: int = 0):
    """Aggregate 15m [open_ms, o, h, l, c] JSONL into compact [unix_sec, o, h, l, c] bars."""
    bars = []
    cur = None
    with path.open() as f:
        for line in f:
            ms, o, h, l, c = json.loads(line)
            sec = ms // 1000
            if sec < min_sec:
                continue
            b = (sec // bucket_sec) * bucket_sec
            if cur is not None and cur[0] == b:
                if h > cur[2]:
                    cur[2] = h
                if l < cur[3]:
                    cur[3] = l
                cur[4] = c
            else:
                if cur is not None:
                    bars.append([cur[0], round(cur[1], 2), round(cur[2], 2), round(cur[3], 2), round(cur[4], 2)])
                cur = [b, o, h, l, c]
    if cur is not None:
        bars.append([cur[0], round(cur[1], 2), round(cur[2], 2), round(cur[3], 2), round(cur[4], 2)])
    return bars


def quartiles(vals):
    if not vals:
        return None
    n = len(vals)
    if n >= 2:
        q25, med, q75 = statistics.quantiles(vals, n=4, method="inclusive")
    else:
        q25 = med = q75 = vals[0]
    return {
        "n": n,
        "q25": round(q25, 2),
        "median": round(med, 2),
        "q75": round(q75, 2),
        "mean": round(statistics.mean(vals), 2),
    }


def compute_subset_stats(stated_rows, follower_rows, include_dups=False):
    status_counts = Counter()
    exits_ok_exact = 0
    exits_ok_tol = 0
    exits_checked = 0
    outcomes = Counter()
    ev_counts = Counter()
    first_partials_actual = []
    leverages = []
    btc_lags = []
    dec_btc_lags = []
    stops_pct_s, stops_pct_f = [], []
    r_tp1_s, r_tp1_f = [], []
    matched_s, matched_f = [], []
    matched_lad_s, matched_lad_f = [], []

    for rs, rf in zip(stated_rows, follower_rows):
        if not include_dups and rs.get("is_campaign_dup"):
            continue
        ss, sf = rs["score"], rf["score"]
        status = ss.get("status", "unknown")
        status_counts[status] += 1
        exits_ok_exact += ss.get("exits_ok_exact", 0)
        exits_ok_tol += ss.get("exits_ok_tol", 0)
        exits_checked += ss.get("exits_checked", 0)

        evs = rs.get("events") or []
        first_partial_seen = False
        for e in evs:
            ev_counts[e["type"]] += 1
            if e["type"] == "partial" and not first_partial_seen:
                first_partial_seen = True
                if e.get("pct") is not None:
                    first_partials_actual.append(e["pct"])
        if rs.get("leverage"):
            leverages.append(rs["leverage"])

        if status == "scored":
            outcomes[rs.get("outcome_stated", "unknown")] += 1
            if ss.get("stop") is not None and ss.get("entry"):
                stops_pct_s.append(abs(ss["entry"] - ss["stop"]) / ss["entry"] * 100)
            if sf.get("stop") is not None and sf.get("entry"):
                stops_pct_f.append(abs(sf["entry"] - sf["stop"]) / sf["entry"] * 100)
            if ss.get("r_tp1") is not None:
                r_tp1_s.append(ss["r_tp1"])
            if sf.get("r_tp1") is not None:
                r_tp1_f.append(sf["r_tp1"])
            if ss.get("single_r") is not None and sf.get("single_r") is not None:
                matched_s.append(ss["single_r"])
                matched_f.append(sf["single_r"])
                matched_lad_s.append(ss["ladder_r"])
                matched_lad_f.append(sf["ladder_r"])
            if rs["kind"] == "executed" and ss.get("asset") == "BTC" and ss.get("has_stated_entry") and ss.get("entry") and ss.get("post_px"):
                sgn = 1 if rs["direction"] == "long" else -1
                lag = round(sgn * (ss["post_px"] - ss["entry"]) / ss["entry"] * 100, 2)
                btc_lags.append(lag)
                if rs["first_at"] >= "2026-12-04T00:00:00+00:00":
                    dec_btc_lags.append(lag)

    return {
        "status_counts": dict(status_counts),
        "exits_ok_exact": exits_ok_exact,
        "exits_ok_tol": exits_ok_tol,
        "exits_checked": exits_checked,
        "outcomes_scored": dict(outcomes),
        "matched": {
            "n": len(matched_s),
            "stated_mean_r": round(statistics.mean(matched_s), 2) if matched_s else None,
            "stated_median_r": round(statistics.median(matched_s), 2) if matched_s else None,
            "stated_ladder_r": round(statistics.mean(matched_lad_s), 2) if matched_lad_s else None,
            "follower_mean_r": round(statistics.mean(matched_f), 2) if matched_f else None,
            "follower_median_r": round(statistics.median(matched_f), 2) if matched_f else None,
            "follower_ladder_r": round(statistics.mean(matched_lad_f), 2) if matched_lad_f else None,
        },
        "lag": {
            "btc_executed_n": len(btc_lags),
            "median_pct": round(statistics.median(btc_lags), 2) if btc_lags else None,
            "mean_pct": round(statistics.mean(btc_lags), 2) if btc_lags else None,
            "gt_0_pct": round(100 * sum(x > 0 for x in btc_lags) / len(btc_lags), 1) if btc_lags else None,
            "gt_1_pct": round(100 * sum(x > 1 for x in btc_lags) / len(btc_lags), 1) if btc_lags else None,
            "dec_n": len(dec_btc_lags),
            "dec_median_pct": round(statistics.median(dec_btc_lags), 2) if dec_btc_lags else None,
            "values": btc_lags,
        },
        "trade_shape": {
            "stop_pct_stated": quartiles(stops_pct_s),
            "stop_pct_follower": quartiles(stops_pct_f),
            "r_tp1_stated": quartiles(r_tp1_s),
            "r_tp1_follower": quartiles(r_tp1_f),
            "first_partial_pct": quartiles(first_partials_actual),
            "leverage": quartiles(leverages),
            "events": dict(ev_counts),
        },
    }


def main():
    stated_rows = [json.loads(l) for l in (ARCHIVE / "scored.jsonl").open()]
    follower_rows = [json.loads(l) for l in (ARCHIVE / "scored_follower.jsonl").open()]
    assert len(stated_rows) == len(follower_rows), "scored.jsonl and scored_follower.jsonl length mismatch"

    sc_stated = json.loads((ARCHIVE / "scorecard.json").read_text())
    sc_follower = json.loads((ARCHIVE / "scorecard_follower.json").read_text())
    sc_stated_raw = json.loads((ARCHIVE / "scorecard_raw.json").read_text()) if (ARCHIVE / "scorecard_raw.json").exists() else sc_stated
    sc_follower_raw = json.loads((ARCHIVE / "scorecard_follower_raw.json").read_text()) if (ARCHIVE / "scorecard_follower_raw.json").exists() else sc_follower

    tweet_count = sum(1 for _ in (ARCHIVE / "tweets.jsonl").open()) if (ARCHIVE / "tweets.jsonl").exists() else 0
    chains_count = 0
    originals_count = 0
    multi_post_chains = 0
    min_at, max_at = None, None
    if (ARCHIVE / "chains.jsonl").exists():
        for line in (ARCHIVE / "chains.jsonl").open():
            ch = json.loads(line)
            posts = ch.get("posts") or []
            chains_count += 1
            originals_count += len(posts)
            if len(posts) > 1:
                multi_post_chains += 1
            for p in posts:
                at = p.get("at")
                if at:
                    if min_at is None or at < min_at:
                        min_at = at
                    if max_at is None or at > max_at:
                        max_at = at

    chart_unique = 0
    chart_kept = 0
    if (ARCHIVE / "chart_levels.jsonl").exists():
        seen_ck = {}
        for line in (ARCHIVE / "chart_levels.jsonl").open():
            r = json.loads(line)
            seen_ck[r["key"]] = r
        chart_unique = len(seen_ck)
        chart_kept = sum(1 for r in seen_ck.values() if r.get("visible") in ("position_tool", "labelled_lines"))

    chart_applied = {
        "entries": sum(1 for r in stated_rows if r.get("entry_src") == "chart"),
        "stops": sum(1 for r in stated_rows if r.get("stop_src") == "chart"),
        "targets": sum(1 for r in stated_rows if r.get("targets_src") == "chart"),
    }

    primary_stats = compute_subset_stats(stated_rows, follower_rows, include_dups=False)
    raw_stats = compute_subset_stats(stated_rows, follower_rows, include_dups=True)

    public_calls = []
    for idx, (rs, rf) in enumerate(zip(stated_rows, follower_rows)):
        ss, sf = rs["score"], rf["score"]
        status = ss.get("status", "unknown")
        lag_pct = None
        if status == "scored" and rs["kind"] == "executed" and ss.get("has_stated_entry") and ss.get("entry") and ss.get("post_px"):
            sgn = 1 if rs["direction"] == "long" else -1
            lag_pct = round(sgn * (ss["post_px"] - ss["entry"]) / ss["entry"] * 100, 2)

        asset_norm = ss.get("asset") or (rs.get("asset") or "").upper().lstrip("$")
        pid = rs.get("first_post_id") or ""
        public_calls.append({
            "id": idx + 1,
            "post_id": pid,
            "post_url": f"https://x.com/astronomer_zero/status/{pid}" if pid else None,
            "at": rs["first_at"],
            "asset": asset_norm,
            "direction": rs["direction"],
            "kind": rs["kind"],
            "status": status,
            "is_campaign_dup": bool(rs.get("is_campaign_dup")),
            "dup_of": rs.get("dup_of"),
            "has_stated_entry": bool(ss.get("has_stated_entry")),
            "full_horizon": bool(ss.get("full_horizon")),
            "levels_src": rs.get("levels_src", "text"),
            "entry_src": rs.get("entry_src", "text"),
            "stop_src": rs.get("stop_src", "text"),
            "targets_src": rs.get("targets_src", "text"),
            "confidence": rs.get("confidence", "low"),
            "timeframe": rs.get("timeframe"),
            "leverage": rs.get("leverage"),
            "outcome_stated": rs.get("outcome_stated", "unknown"),
            "setup_tags": rs.get("setup_tags") or [],
            "thesis": (rs.get("thesis") or "")[:240],
            "stated_entry": ss.get("entry") if status == "scored" else ss.get("entry"),
            "follower_entry": sf.get("entry") if status == "scored" else None,
            "post_px": ss.get("post_px"),
            "lag_pct": lag_pct,
            "stated": {
                "stop": ss.get("stop"),
                "targets": ss.get("targets") or [],
                "first_event": ss.get("first_event"),
                "r_tp1": ss.get("r_tp1"),
                "single_r": ss.get("single_r"),
                "ladder_r": ss.get("ladder_r"),
                "mfe_pct": ss.get("mfe_pct"),
                "mae_pct": ss.get("mae_pct"),
                "mfe_30d_pct": ss.get("mfe_30d_pct"),
                "mae_30d_pct": ss.get("mae_30d_pct"),
            },
            "follower": {
                "stop": sf.get("stop"),
                "targets": sf.get("targets") or [],
                "first_event": sf.get("first_event"),
                "r_tp1": sf.get("r_tp1"),
                "single_r": sf.get("single_r"),
                "ladder_r": sf.get("ladder_r"),
                "mfe_pct": sf.get("mfe_pct"),
                "mae_pct": sf.get("mae_pct"),
                "mfe_30d_pct": sf.get("mfe_30d_pct"),
                "mae_30d_pct": sf.get("mae_30d_pct"),
            },
        })

    public_calls.sort(key=lambda c: c["at"], reverse=True)

    # Sanitized Liquidity Test (strict prior-hour k>=1, executed deduped only)
    liq_public = None
    liq_path = ARCHIVE / "liqtest" / "results.json"
    if liq_path.exists():
        raw_liq = json.loads(liq_path.read_text())
        liq_rows = []
        for r in raw_liq.get("rows") or []:
            if r.get("at_pct") is None:
                continue
            pid = r.get("post_id")
            liq_rows.append({
                "at": r["at"],
                "post_url": f"https://x.com/astronomer_zero/status/{pid}" if pid else None,
                "direction": r["direction"],
                "kind": r["kind"],
                "entry": r["entry"],
                "mark": r["mark"],
                "dist_pct": r["dist_pct"],
                "hours_before_post": r.get("hours_before_post"),
                "at_pct": round(r["at_pct"], 1),
                "at_usd": r["at_usd"],
                "run_pct": round(r["run_pct"], 1),
                "run_usd": r["run_usd"],
                "biggest_band": r.get("biggest_band"),
                "biggest_usd": r.get("biggest_usd"),
                "entry_vs_biggest_pct": r.get("entry_vs_biggest_pct"),
                "first_event": r.get("first_event"),
                "has_stop": bool(r.get("has_stop")),
                "has_target": bool(r.get("has_target")),
                "tags": r.get("tags") or [],
            })
        liq_public = {
            "generated_at": raw_liq.get("generated_at"),
            "method": raw_liq.get("method"),
            "summary": raw_liq.get("summary"),
            "rows": liq_rows,
        }

    # Dynamic Mechanical Sweep Summary (zero hardcoded stats)
    sweep_public = None
    sweep_path = ARCHIVE / "sweep" / "BTCUSDT-grid.json"
    sweep_sum_path = ARCHIVE / "sweep" / "BTCUSDT-summary.json"
    if sweep_path.exists() and sweep_sum_path.exists():
        grid = json.loads(sweep_path.read_text())
        ssum = json.loads(sweep_sum_path.read_text())
        ok = [g for g in grid if (g.get("train") or {}).get("n", 0) >= 40]
        ok.sort(key=lambda g: g["train"]["avgR"], reverse=True)
        tr = [g["train"]["avgR"] for g in ok]
        te = [g["test"]["avgR"] for g in ok]
        mt, me = statistics.mean(tr), statistics.mean(te)
        cov = sum((a - mt) * (b - me) for a, b in zip(tr, te))
        den = (sum((a - mt) ** 2 for a in tr) * sum((b - me) ** 2 for b in te)) ** 0.5
        corr = round(cov / den, 2) if den else 0.0
        sweep_public = {
            "total_configs": len(grid),
            "qualified_configs": len(ok),
            "positive_train": sum(x > 0 for x in tr),
            "positive_test": sum(x > 0 for x in te),
            "mean_train_r": round(mt, 3),
            "mean_test_r": round(me, 3),
            "train_test_corr": corr,
            "best_config": ok[0] if ok else None,
            "top8": ok[:8],
            "random_baseline_test_r": ssum["random_baseline_test_r"],
            "random_baseline_n": ssum["random_baseline_n"],
            "random_baseline_pos_trade_pct": ssum["random_baseline_pos_trade_pct"],
            "level_alignment_historical": ssum["level_alignment_02pct_historical"],
            "level_alignment_unconsumed": ssum["level_alignment_02pct_unconsumed"],
            "scatter": [[round(g["train"]["avgR"], 3), round(g["test"]["avgR"], 3), g["levels"]] for g in ok],
        }

    study = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "coverage_start": (min_at or "2021-05-08")[:10],
            "coverage_end_utc": (max_at or "")[:19].replace("T", " "),
            "posts_archived": tweet_count,
            "originals": originals_count,
            "chains": chains_count,
            "multi_post_chains": multi_post_chains,
            "calls_total": len(stated_rows),
            "calls_unique_campaigns": sum(1 for r in stated_rows if not r.get("is_campaign_dup")),
            "calls_excluded_dups": sum(1 for r in stated_rows if r.get("is_campaign_dup")),
            "chart_unique_keys": chart_unique,
            "chart_kept": chart_kept,
            "chart_applied": chart_applied,
        },
        "primary": primary_stats,
        "raw": raw_stats,
        "scorecard": {
            "stated": sc_stated,
            "follower": sc_follower,
            "stated_raw": sc_stated_raw,
            "follower_raw": sc_follower_raw,
        },
        "calls": public_calls,
        "liqtest": liq_public,
        "sweep": sweep_public,
    }

    (OUT / "study.json").write_text(json.dumps(study, separators=(",", ":")))

    btc_15m = ARCHIVE / "candles" / "BTCUSDT-15m.jsonl"
    eth_15m = ARCHIVE / "candles" / "ETHUSDT-15m.jsonl"
    if btc_15m.exists():
        btc_1d = aggregate_candles(btc_15m, 86400)
        btc_4h = aggregate_candles(btc_15m, 4 * 3600, min_sec=int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()))
        (OUT / "candles-btc-1d.json").write_text(json.dumps(btc_1d, separators=(",", ":")))
        (OUT / "candles-btc-4h.json").write_text(json.dumps(btc_4h, separators=(",", ":")))
        print(f"Exported BTC candles: 1D={len(btc_1d)} bars, 4H(2024+)={len(btc_4h)} bars")
    if eth_15m.exists():
        eth_1d = aggregate_candles(eth_15m, 86400)
        (OUT / "candles-eth-1d.json").write_text(json.dumps(eth_1d, separators=(",", ":")))
        print(f"Exported ETH candles: 1D={len(eth_1d)} bars")

    print(
        f"Exported study.json: total={len(public_calls)}, unique={study['meta']['calls_unique_campaigns']}, "
        f"scored_primary={primary_stats['status_counts'].get('scored')}, matched_R_n={primary_stats['matched']['n']}"
    )


if __name__ == "__main__":
    main()
