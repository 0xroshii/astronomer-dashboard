"""Run call extraction over data/x-archive/batches/*.json with headless Claude (no tools, no MCP).

Writes data/x-archive/calls/NNN.json per batch; skips batches already done (resumable).
Usage: python3 x_extract.py [--only 000] [--jobs 3] [--model sonnet]
"""
import json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent
DIR = Path(os.environ.get("ARCHIVE_DIR", ROOT.resolve().parent / "data" / "x-archive"))
OUT = DIR / "calls"
OUT.mkdir(exist_ok=True)
PROMPT = (ROOT / "extract_prompt.md").read_text()
SCHEMA = (ROOT / "extract_schema.json").read_text()


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


MODEL = arg("--model", "sonnet")


def run(batch: Path, only_ids=None):
    dest = OUT / batch.name
    if dest.exists() and only_ids is None:
        return f"{batch.stem}: skip"
    chains = json.loads(batch.read_text())
    if only_ids is not None:
        chains = [c for c in chains if c["chain_id"] in only_ids]
    payload = json.dumps([{**c, "posts": [{k: p[k] for k in ("id", "at", "quotes", "text")} for p in c["posts"]]} for c in chains])
    cmd = ["claude", "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--output-format", "json", "--json-schema", SCHEMA, "--system-prompt", PROMPT]
    for attempt in range(3):
        r = subprocess.run(cmd, input=payload, capture_output=True, text=True, timeout=1800)
        try:
            env = json.loads(r.stdout)
            data = env.get("structured_output") or json.loads(env.get("result") or "{}")
            got = {c["chain_id"] for c in data["chains"]}
            missing = [c["chain_id"] for c in chains if c["chain_id"] not in got]
            data["_meta"] = {"batch": batch.stem, "model": MODEL, "missing_chains": missing,
                             "cost_usd": env.get("total_cost_usd")}
            if only_ids is not None:  # merge refill into the existing batch file
                old = json.loads(dest.read_text())
                old["chains"] += [c for c in data["chains"] if c["chain_id"] in only_ids]
                old["_meta"]["missing_chains"] = missing
                old["_meta"]["cost_usd"] = (old["_meta"].get("cost_usd") or 0) + (env.get("total_cost_usd") or 0)
                data = old
            dest.write_text(json.dumps(data, indent=1))
            ncalls = sum(len(c["calls"]) for c in data["chains"])
            return f"{batch.stem}: chains={len(chains)} calls={ncalls} missing={len(missing)}"
        except Exception as e:
            err = f"{type(e).__name__}: {e} | {r.stderr[-300:]} | {r.stdout[-300:]}"
    return f"{batch.stem}: FAILED {err}"


def main():
    batches = sorted((DIR / "batches").glob("*.json"))
    if "--fill-missing" in sys.argv:  # re-run only chains a previous run dropped
        todo = []
        for f in sorted(OUT.glob("*.json")):
            m = json.loads(f.read_text())["_meta"].get("missing_chains") or []
            if m:
                todo.append((DIR / "batches" / f.name, set(m)))
        with ThreadPoolExecutor(int(arg("--jobs", "3"))) as ex:
            for line in ex.map(lambda t: run(*t), todo):
                print("refill", line, flush=True)
        print("DONE", flush=True)
        return
    if "--only" in sys.argv:
        batches = [DIR / "batches" / f"{arg('--only', '')}.json"]
    with ThreadPoolExecutor(int(arg("--jobs", "3"))) as ex:
        for line in ex.map(run, batches):
            print(line, flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
