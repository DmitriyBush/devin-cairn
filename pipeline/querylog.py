#!/usr/bin/env python3
"""Shared query log for Devin search tools (calibration layer).

Appends one JSON line per real query to memory\\query_log.jsonl.
Silent-fail by design: logging must never break a search.
"""
import json
import os
import time

import os

from _kit import ROOT  # noqa: E402

LOG = os.path.join(ROOT, "memory", "query_log.jsonl")


def log_query(tool: str, query: str, source: str, elapsed_ms: int,
              hits: dict, extra: dict | None = None) -> None:
    try:
        row = {
            "ts": int(time.time()),
            "tool": tool,
            "query": " ".join(str(query).split())[:300],
            "source": source,
            "elapsed_ms": int(elapsed_ms),
            "hits": {k: (len(v) if isinstance(v, (list, dict)) else v)
                     for k, v in (hits or {}).items()},
        }
        if extra:
            row.update(extra)
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
