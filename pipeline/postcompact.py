#!/usr/bin/env python3
"""postcompact.py -- PostCompaction hook for Devin.

additionalContext is NOT officially supported for PostCompaction
(docs: only UserPromptSubmit/SessionStart/PostToolUse). So this hook
logs the event and drops a pending flag; inject.py consumes the flag
on the next real prompt and prepends a re-read pointer (carryover +
last_checkpoint + holds INDEX).

Silent always -- must never block the session.
"""
import json
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from _kit import ROOT  # noqa: E402
LOG = os.path.join(ROOT, "memory", "compaction_log.jsonl")
FLAG = os.path.join(ROOT, "memory", ".postcompact_pending")


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    rec = {
        "ts": int(time.time()),
        "session_id": data.get("session_id"),
        "summary_len": len(data.get("summary") or ""),
    }
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        with open(FLAG, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rec, f, ensure_ascii=False)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
