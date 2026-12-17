"""Backfill @astronomer_zero's full X history via TwitterAPI.io advanced search.

Walks month windows (newest first), paginates each, and appends raw tweets to
data/x-archive/tweets.jsonl (deduped by id). Resumable: finished months are recorded in
data/x-archive/done.json. Read-only against X.
Usage: TWITTERAPI_KEY=... python3 x_backfill.py [--since 2021-05-01]
"""
import json, os, sys, time, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

USER = "astronomer_zero"
OUT = Path(os.environ.get("ARCHIVE_DIR", Path(__file__).resolve().parent.parent / "data" / "x-archive"))
OUT.mkdir(parents=True, exist_ok=True)
TWEETS, DONE = OUT / "tweets.jsonl", OUT / "done.json"
KEY = os.environ["TWITTERAPI_KEY"]


def get(params, tries=10):
    url = "https://api.twitterapi.io/twitter/tweet/advanced_search?" + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"X-API-Key": KEY})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 402:
                sys.exit("402: out of credits")
            if i == tries - 1:
                raise
        except Exception:
            if i == tries - 1:
                raise
        time.sleep(min(60, 3 * (i + 1)))


def months(since):
    y, m = date.today().year, date.today().month
    while (y, m) >= (since.year, since.month):
        ny, nm = (y + (m == 12), m % 12 + 1)
        yield f"{y}-{m:02d}-01", f"{ny}-{nm:02d}-01"
        y, m = (y - (m == 1), (m - 2) % 12 + 1)


def main():
    since = date.fromisoformat(sys.argv[sys.argv.index("--since") + 1]) if "--since" in sys.argv else date(2021, 5, 1)
    seen = set()
    if TWEETS.exists():
        seen = {json.loads(l)["id"] for l in TWEETS.open()}
    done = set(json.loads(DONE.read_text())) if DONE.exists() else set()
    this_month = date.today().strftime("%Y-%m-01")
    total_new = 0
    with TWEETS.open("a") as out:
        for start, end in months(since):
            if start in done and start != this_month:
                continue
            cursor, n, pages = "", 0, 0
            while True:
                p = {"query": f"from:{USER} since:{start} until:{end}", "queryType": "Latest"}
                if cursor:
                    p["cursor"] = cursor
                d = get(p)
                pages += 1
                for t in d.get("tweets") or []:
                    if t["id"] not in seen:
                        seen.add(t["id"]); out.write(json.dumps(t) + "\n"); n += 1
                cursor = d.get("next_cursor") or ""
                if not d.get("has_next_page") or not cursor or not d.get("tweets"):
                    break
            out.flush()
            done.add(start); DONE.write_text(json.dumps(sorted(done)))
            total_new += n
            print(f"{start}: +{n} ({pages} pages) total={len(seen)}", flush=True)
    print(f"DONE new={total_new} total={len(seen)} est_cost=${len(seen) * 0.15 / 1000:.2f}", flush=True)


if __name__ == "__main__":
    main()
