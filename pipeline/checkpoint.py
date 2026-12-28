#!/usr/bin/env python3
"""checkpoint.py -- durable state snapshot for crash recovery.

One command = latest CHECKPOINT.md + audit line in
memory\\checkpoint_log.jsonl. Used at end of phases, before risky
steps, before pauses -- so a crash loses at most the cadence window.

Usage:
  python checkpoint.py --hold <name> --done "..." --next "..."
  python checkpoint.py --global --done "..." --next "..."

--hold writes holds\\<name>\\CHECKPOINT.md (hold dir must exist).
--global (or no --hold) writes autonomy\\last_checkpoint.md.
--done/--next/--note are repeatable. Nothing is deleted: previous
CHECKPOINT content is replaced, history lives in checkpoint_log.jsonl.
"""
import argparse
import json
import os
import sys
import time

from _kit import ROOT  # noqa: E402
LOG = os.path.join(ROOT, "memory", "checkpoint_log.jsonl")


def render(title, items_done, items_next, notes, ts):
    lines = [f"# CHECKPOINT — {title}", "", f"Обновлено: {ts}", ""]
    if items_done:
        lines += ["## Сделано", ""]
        lines += [f"- {d}" for d in items_done] + [""]
    if items_next:
        lines += ["## Следующий шаг", ""]
        lines += [f"- {n}" for n in items_next] + [""]
    if notes:
        lines += ["## Заметки", ""]
        lines += [f"- {n}" for n in notes] + [""]
    lines += [
        "## Resume (после краха)",
        "",
        "1. Прочитать `carryover.md` + этот файл + `autonomy\\active_charter.md`.",
        "2. Продолжить с 'Следующий шаг'; не выдумывать completed steps.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="durable checkpoint snapshot")
    ap.add_argument("--hold", help="hold name -> holds\\<name>\\CHECKPOINT.md")
    ap.add_argument("--global", action="store_true",
                    help="write autonomy\\last_checkpoint.md")
    ap.add_argument("--done", action="append", default=[],
                    help="completed item (repeatable)")
    ap.add_argument("--next", action="append", default=[],
                    help="next step (repeatable)")
    ap.add_argument("--note", action="append", default=[],
                    help="extra note (repeatable)")
    args = ap.parse_args()

    notes = list(args.note)
    try:
        import sync_status
        st = sync_status.collect(fast=True)
        nxt = st.get("next")
        if nxt:
            lags = st.get("lags") or {}
            lag_s = ",".join(f"{k}={int(v)}s"
                             for k, v in lags.items() if v)
            notes.append("sync lag: next=" + str(nxt) +
                         (f" ({lag_s})" if lag_s else ""))
    except Exception:
        pass

    if args.hold:
        hold_dir = os.path.join(ROOT, "holds", args.hold)
        if not os.path.isdir(hold_dir):
            print(f"hold not found: {hold_dir}", file=sys.stderr)
            return 1
        path = os.path.join(hold_dir, "CHECKPOINT.md")
        title = f"holds\\{args.hold}"
    else:
        path = os.path.join(ROOT, "autonomy", "last_checkpoint.md")
        title = "global (autonomy)"

    ts = time.strftime("%Y-%m-%d %H:%M")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(render(title, args.done, args.next, notes, ts))

    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({
            "ts": int(time.time()), "time": ts,
            "hold": args.hold or "global", "path": path,
            "done": args.done, "next": args.next, "notes": notes,
        }, ensure_ascii=False) + "\n")

    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
