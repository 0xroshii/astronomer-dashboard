"""Group @astronomer_zero's original posts into self-quote chains and write extraction batches.

A chain = a root post plus every later original post that quotes it (directly or via another
post in the chain). Output: data/x-archive/chains.jsonl and data/x-archive/batches/NNN.json
(~BATCH_CHARS of post text each). Read-only on tweets.jsonl.
"""
import json, os, re, sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ME = "astronomer_zero"
DIR = Path(os.environ.get("ARCHIVE_DIR", Path(__file__).resolve().parent.parent / "data" / "x-archive"))
BATCH_CHARS = 60_000


def ts(t):
    return datetime.strptime(t["createdAt"], "%a %b %d %H:%M:%S %z %Y")


def media(t):
    return [m.get("media_url_https") for m in (t.get("extendedEntities") or {}).get("media") or [] if m.get("media_url_https")]


def main():
    T = [json.loads(l) for l in (DIR / "tweets.jsonl").open()]
    orig = {t["id"]: t for t in T if not t.get("isReply") and not t.get("isRetweet")}
    parent = {}
    for t in orig.values():
        q = t.get("quoted_tweet") or {}
        if ((q.get("author") or {}).get("userName") or "").lower() == ME and q.get("id"):
            parent[t["id"]] = q["id"]

    def root(i, seen=()):
        while i in parent and parent[i] in orig and i not in seen:
            seen += (i,)
            i = parent[i]
        return i

    chains = defaultdict(list)
    for i in orig:
        chains[root(i)].append(i)

    out = []
    for r, members in chains.items():
        posts = sorted((orig[i] for i in members), key=ts)
        rt = orig[r]
        # Quoted-but-missing root (deleted/outside archive): keep its text from the quote payload.
        missing = None
        if r in parent and parent[r] not in orig:
            q = rt["quoted_tweet"]
            missing = {"id": q.get("id"), "at": q.get("createdAt"), "text": q.get("text", "")}
        out.append({
            "chain_id": r,
            "start": ts(posts[0]).isoformat(),
            "quoted_missing_root": missing,
            "posts": [{"id": p["id"], "at": ts(p).isoformat(), "url": p["url"], "quotes": parent.get(p["id"]),
                       "text": p["text"], "charts": media(p)} for p in posts],
        })
    out.sort(key=lambda c: c["start"])
    with (DIR / "chains.jsonl").open("w") as f:
        for c in out:
            f.write(json.dumps(c) + "\n")

    bdir = DIR / "batches"
    bdir.mkdir(exist_ok=True)
    for old in bdir.glob("*.json"):
        old.unlink()
    batch, size, n = [], 0, 0
    for c in out:
        s = sum(len(p["text"]) for p in c["posts"])
        if batch and size + s > BATCH_CHARS:
            (bdir / f"{n:03d}.json").write_text(json.dumps(batch)); n += 1; batch, size = [], 0
        batch.append(c); size += s
    if batch:
        (bdir / f"{n:03d}.json").write_text(json.dumps(batch)); n += 1

    lens = Counter(min(len(c["posts"]), 10) for c in out)
    print(f"originals={len(orig)} chains={len(out)} batches={n}")
    print("chain length (10=10+):", dict(sorted(lens.items())))
    print("longest chain:", max(len(c["posts"]) for c in out))


if __name__ == "__main__":
    main()
