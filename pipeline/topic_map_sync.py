#!/usr/bin/env python3
"""Auto-refresh of the V1 topic map («карта тем»).

Pipeline step (after build_memory_db.py):
  1. skip if V1_topic_map.json is newer than devin.db
  2. sqlite backup devin.db -> aspects\\memory_graph\\stand\\devin_stand.db
  3. run V1_topic_map.py then V1_hierarchy.py (experiments dir)

The stand DB is OUR copy (aspect-internal); devin.db is opened
read-only via sqlite backup API. Map artifacts land in
aspects\\memory_graph\\experiments\\V1_*.{md,json} and are read
by `devin_search.py --topics` / `--topics-deep`.
"""
import os
import sqlite3
import subprocess
import sys
import time

from _kit import ROOT  # noqa: E402

DEVIN_DB = os.path.join(ROOT, "memory", "devin.db")
ASPECT = os.environ.get(
    "DEVIN_ASPECT",
    os.path.join(ROOT, "holds", "_aspects", "memory_graph"))
STAND = os.path.join(ASPECT, "stand", "devin_stand.db")
EXPER = os.path.join(ASPECT, "experiments")
MAP_JSON = os.path.join(EXPER, "V1_topic_map.json")
SCRIPTS = [os.path.join(EXPER, "V1_topic_map.py"),
           os.path.join(EXPER, "V1_hierarchy.py")]


def main() -> int:
    if not os.path.exists(DEVIN_DB):
        print(f"{DEVIN_DB} not found -- run build_memory_db.py first",
              file=sys.stderr)
        return 1
    db_mt = os.path.getmtime(DEVIN_DB)
    if os.path.exists(MAP_JSON) and \
            os.path.getmtime(MAP_JSON) >= db_mt:
        print("topic map up-to-date (map newer than devin.db)")
        return 0

    t0 = time.time()
    os.makedirs(os.path.dirname(STAND), exist_ok=True)
    src = sqlite3.connect(DEVIN_DB)
    dst = sqlite3.connect(STAND)
    src.backup(dst)
    dst.close()
    src.close()
    print(f"stand refreshed ({os.path.getsize(STAND)//2**20} MB)",
          flush=True)

    for script in SCRIPTS:
        print(f"--- {os.path.basename(script)} ---", flush=True)
        r = subprocess.run([sys.executable, script], cwd=EXPER)
        if r.returncode != 0:
            print(f"FAILED: {script} rc={r.returncode}", file=sys.stderr)
            return r.returncode
    print(f"topic map rebuilt in {time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
