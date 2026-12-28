#!/usr/bin/env python3
"""B3: mine query_log.jsonl for alias candidates (scale-design v1).

Heuristic (deterministic, no LLM):
- group logged queries into episodes (gap <= 15 min);
- inside an episode find miss -> hit transitions (a query whose
  hits are all zero, followed by one with hits);
- terms present in the HIT query but absent from the MISS query
  (compared by stem) are candidate vocabulary the FTS layer
  lacked -> alias-group candidates for memory\\aliases.json.

Output: memory\\alias_candidates.json + console summary.
Candidates are PROPOSALS only -- aliases.json is edited by hand
(after owner review), never automatically.
"""
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand import stem  # noqa: E402

from _kit import ROOT  # noqa: E402
LOG = os.path.join(ROOT, "memory", "query_log.jsonl")
OUT = os.path.join(ROOT, "memory", "alias_candidates.json")
GAP_S = 15 * 60
MAX_NOVEL = 4


def tokens(query: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[\w]+", query, re.UNICODE)
            if len(w) > 1]


def hit_count(hits) -> int:
    if not isinstance(hits, dict):
        return 0
    return sum(v for v in hits.values()
               if isinstance(v, (int, float)))


def episodes(rows):
    cur = []
    prev_ts = None
    for r in rows:
        ts = r.get("ts", 0)
        if prev_ts is not None and ts - prev_ts > GAP_S:
            yield cur
            cur = []
        cur.append(r)
        prev_ts = ts
    if cur:
        yield cur


def main() -> int:
    rows = []
    try:
        with open(LOG, encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    except OSError as e:
        print(f"cannot read {LOG}: {e}", file=sys.stderr)
        return 1
    rows.sort(key=lambda r: r.get("ts", 0))

    cand = Counter()          # frozenset(surface terms) -> count
    examples = {}             # key -> first example dict
    n_miss = n_trans = 0

    for ep in episodes(rows):
        prev = None
        for r in ep:
            q = r.get("query") or ""
            toks = tokens(q)
            stems = {stem(t) for t in toks}
            is_hit = hit_count(r.get("hits")) > 0
            if prev is not None and not prev["hit"] and is_hit:
                n_trans += 1
                novel_stems = stems - prev["stems"]
                novel_stems -= {"w", "devin", "memory"}
                if 1 <= len(novel_stems) <= MAX_NOVEL:
                    # surface forms for novel stems
                    surf = []
                    for t in toks:
                        if stem(t) in novel_stems and t not in surf:
                            surf.append(t)
                    if surf:
                        key = tuple(sorted(surf))
                        cand[key] += 1
                        examples.setdefault(key, {
                            "miss": prev["query"],
                            "hit": q,
                            "ts": r.get("ts"),
                        })
            if not is_hit:
                n_miss += 1
            prev = {"hit": is_hit, "stems": stems, "query": q}

    out = {
        "generated_at": int(__import__("time").time()),
        "log_rows": len(rows),
        "miss_queries": n_miss,
        "miss_to_hit_transitions": n_trans,
        "candidates": [
            {"terms": list(k), "count": c, "example": examples[k]}
            for k, c in cand.most_common()
        ],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"query_log rows={len(rows)} miss={n_miss} "
          f"transitions={n_trans} candidates={len(cand)}")
    for k, c in cand.most_common(10):
        print(f"  {c}x  {' + '.join(k)}")
        ex = examples[k]
        print(f"      miss: {ex['miss'][:80]}")
        print(f"      hit : {ex['hit'][:80]}")
    print(f"-> {OUT}  (proposals only; aliases.json edited by hand)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
