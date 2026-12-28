#!/usr/bin/env python3
"""Golden-set eval for devin_search (scale-design measurement).

Runs each item of reports\\search_golden.json through
devin_search.py and checks whether an expected target appears
in the top-k HIT HEADERS ([FILE path] / [MSG slug#nid ...]).

Usage:
  python search_eval.py                     # --sem-merge, all items
  python search_eval.py --extra "--clean"   # extra devin_search args
  python search_eval.py --ids g01,g04 --k 5
  python search_eval.py --json out.json

Header-only matching is deliberate: it measures WHICH document
was retrieved, not whether query terms appear in a snippet
(self-echo would game snippet matching).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

from _kit import ROOT  # noqa: E402
GOLDEN = os.path.join(ROOT, "reports", "search_golden.json")
SEARCH = os.path.join(ROOT, "pipeline", "devin_search.py")

HIT_RE = re.compile(r"^\[\d+\]\s+\[(.*?)\]\s+rrf=", re.M)
PLAIN_FILE_RE = re.compile(r"^\[(FILE .+?)\]\s*$")
PLAIN_MSG_RE = re.compile(r"^\[([^\]]*#(?:acp)?-?\d+[^\]]*)\]\s*$")


def norm(s: str) -> str:
    return s.lower().replace("/", "\\")


def parse_headers(out: str, use_merge: bool) -> list[str]:
    if use_merge:
        return [norm(m) for m in HIT_RE.findall(out)]
    heads = []
    for line in out.splitlines():
        line = line.strip()
        m = PLAIN_FILE_RE.match(line)
        if m:
            heads.append("file " + m.group(1))
            continue
        m = PLAIN_MSG_RE.match(line)
        if m:
            heads.append("msg " + m.group(1))
    return [norm(h) for h in heads]


def run_one(item: dict, extra: list[str], use_merge: bool = True) -> dict:
    k = int(item.get("k", 10))
    cmd = [sys.executable, SEARCH, item["q"]]
    if use_merge:
        cmd.append("--sem-merge")
    cmd += ["-n", str(k)] + extra
    t0 = time.time()
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             encoding="utf-8", errors="replace",
                             timeout=120).stdout
    except subprocess.TimeoutExpired:
        return {"id": item["id"], "q": item["q"], "hit": None,
                "matched": None, "error": "timeout", "ms": 120000}
    ms = int((time.time() - t0) * 1000)
    headers = parse_headers(out, use_merge)
    expects = [norm(e) for e in item.get("expect_any", [])]
    hit = None
    for rank, h in enumerate(headers, 1):
        for e in expects:
            if e in h:
                hit = {"rank": rank, "expect": e, "header": h}
                break
        if hit:
            break
    return {"id": item["id"], "q": item["q"], "hit": hit,
            "n_headers": len(headers), "ms": ms}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--extra", default="",
                    help="extra args appended to devin_search "
                         "(e.g. \"--clean\")")
    ap.add_argument("--ids", default="",
                    help="comma-separated item ids")
    ap.add_argument("--k", type=int, default=0,
                    help="override per-item k")
    ap.add_argument("--json", default="",
                    help="write full results to this path")
    ap.add_argument("--plain", action="store_true",
                    help="run without --sem-merge (plain FTS)")
    args = ap.parse_args()

    data = json.load(open(GOLDEN, encoding="utf-8"))
    items = data["items"]
    if args.ids:
        want = set(args.ids.split(","))
        items = [i for i in items if i["id"] in want]
    extra = args.extra.split() if args.extra else []

    results = []
    for it in items:
        if args.k:
            it = dict(it, k=args.k)
        r = run_one(it, extra, use_merge=not args.plain)
        results.append(r)
        status = (f"#{r['hit']['rank']}" if r["hit"] else "MISS")
        print(f"{r['id']:4s} {status:>5s}  {r['q'][:60]}", flush=True)

    n = len(results)
    hits = [r for r in results if r["hit"]]
    r5 = sum(1 for r in hits if r["hit"]["rank"] <= 5)
    ms = [r["ms"] for r in results if "ms" in r]
    print(f"\nrecall@5={r5}/{n}  recall@k={len(hits)}/{n}  "
          f"mean={sum(ms)/max(1,len(ms)):.0f}ms")
    for r in results:
        if not r["hit"]:
            print(f"  MISS {r['id']}: {r['q']}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"extra": extra, "plain": args.plain,
                       "results": results}, f,
                      ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
