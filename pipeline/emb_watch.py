#!/usr/bin/env python3
"""Watcher for emb_sync.py (B1): polls emb.db until encoding done,
then writes memory\\emb_status.json (+ .jsonl history) -- the
"notification" layer (state file; Devin has no timer hook,
so the flag is read on next interaction).

Done condition: emb_sync process gone AND vec count stable, or
vec count >= corpus size (567 rule: main-chain user/assistant
len>20 in devin.db).
"""
import json
import os
import sqlite3
import sys
import time

from _kit import ROOT  # noqa: E402
EMB_DB = os.path.join(ROOT, "memory", "emb.db")
DEVIN_DB = os.path.join(ROOT, "memory", "devin.db")
STATUS = os.path.join(ROOT, "memory", "emb_status.json")
HIST = os.path.join(ROOT, "memory", "emb_status.jsonl")
POLL_S = 120


def vec_count():
    try:
        c = sqlite3.connect("file:%s?mode=ro" % EMB_DB.replace("\\", "/"),
                            uri=True)
        n = c.execute("select count(*) from vec").fetchone()[0]
        c.close()
        return n
    except sqlite3.Error:
        return 0


def corpus_size():
    try:
        c = sqlite3.connect("file:%s?mode=ro" % DEVIN_DB.replace(
            "\\", "/"), uri=True)
        n = c.execute(
            "select count(*) from messages where in_main_chain=1 "
            "and role in ('user','assistant') "
            "and length(coalesce(content,'')) > 20").fetchone()[0]
        c.close()
        return n
    except sqlite3.Error:
        return 0


def encoder_alive():
    try:
        import psutil
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cl = [str(c) for c in (p.info.get("cmdline") or [])]
                if ("python" in (p.info.get("name") or "").lower()
                        and any(c.endswith("emb_sync.py") for c in cl)):
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except ImportError:
        pass
    return False


def write_status(state, count, total):
    row = {"ts": int(time.time()), "state": state,
           "vectors": count, "corpus": total}
    with open(STATUS, "w", encoding="utf-8") as f:
        json.dump(row, f, ensure_ascii=False)
    with open(HIST, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"[emb_watch] {state}: {count}/{total}", flush=True)


def main():
    total = corpus_size()
    prev = -1
    stable = 0
    while True:
        n = vec_count()
        alive = encoder_alive()
        if n >= total and total:
            write_status("done", n, total)
            return 0
        if not alive:
            if n == prev:
                stable += 1
            else:
                stable = 0
            prev = n
            if stable >= 2:  # two polls, no encoder, count frozen
                state = "done" if n >= total else "stopped_early"
                write_status(state, n, total)
                return 0
        else:
            stable = 0
            prev = n
            write_status("running", n, total)
        time.sleep(POLL_S)


if __name__ == "__main__":
    sys.exit(main())
