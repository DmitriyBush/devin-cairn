#!/usr/bin/env python3
"""sync_once.py -- one-shot orchestrator for the derived memory layers.

Replaces "run 4-6 scripts by hand and hope" with a single bounded pass:
checks lag via sync_status.collect(fast=True), runs only the stages
that are actually needed, under a lock file and a wall-clock budget.

Pipeline order (each stage is an existing script, no args):
    export_sessions.py -> export_acp.py -> build_memory_db.py
    -> topic_map_sync.py -> [emb_sync.py with --emb]

emb_files_sync.py is intentionally NOT a stage: it is the heaviest
layer (~5.5s/chunk + bge RAM) and stays manual per N19.

Modes:
    (default)        full pass up to --max-seconds (default 600)
    --quick          SessionEnd hook: same stages, budget 180s
    --export-only    SessionStart catch-up: exports only, budget 120s
    --emb            also run emb_sync.py if budget remains
    --force          run all core stages regardless of lag
    --dry-run        print plan, execute nothing

Lock: memory\\.sync_once.lock (O_EXCL); stale after 3600s is broken.
Every run appends one JSON line to memory\\sync_once_log.jsonl.
Fail-open: stage errors are logged, exit code stays 0 unless --strict.
"""
import json
import os
import subprocess
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
from _kit import ROOT  # noqa: E402
MEM = os.path.join(ROOT, "memory")
LOCK = os.path.join(MEM, ".sync_once.lock")
LOG = os.path.join(MEM, "sync_once_log.jsonl")
LOCK_STALE_S = 3600

# est = measured/typical seconds (2026-12-04 sync_once run):
# export_sessions 23.3, export_acp 10.9, build_memory_db 516.6,
# topic_map_sync ~109 (older stand). A stage is skipped when its est
# exceeds the remaining budget -- killing build_memory_db mid-write
# would leave devin.db half-rebuilt (it writes in place, no temp+swap).
STAGES = [
    ("export_sessions.py", "export", 30.0),
    ("export_acp.py", "export", 20.0),
    ("build_memory_db.py", "build", 560.0),
    ("topic_map_sync.py", "topic_map", 160.0),
]
EMB_STAGE = ("emb_sync.py", "emb", 600.0)
EXPORT_LAG_S = 300  # mirror of sync_status thresholds


def log_line(**kw):
    try:
        os.makedirs(MEM, exist_ok=True)
        kw["ts"] = int(time.time())
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except OSError:
        pass


def acquire_lock():
    os.makedirs(MEM, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(LOCK) > LOCK_STALE_S:
                    os.remove(LOCK)
                    continue
            except OSError:
                pass
            return False
        except OSError:
            return False
    return False


def release_lock():
    try:
        os.remove(LOCK)
    except OSError:
        pass


def needed_scripts():
    """Set of script basenames sync_status says are needed."""
    try:
        sys.path.insert(0, HERE)
        import sync_status
        st = sync_status.collect(fast=True)
        return set(st.get("needed") or []), st.get("lags") or {}
    except Exception as e:
        log_line(tool="sync_once", action="status_error", err=str(e))
        return set(), {}


def run_stage(script, budget_left):
    path = os.path.join(HERE, script)
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            [sys.executable, path], cwd=HERE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=max(1, int(budget_left)),
            encoding="utf-8", errors="replace")
        dur = round(time.monotonic() - t0, 1)
        tail = (p.stdout or "")[-400:]
        ok = p.returncode == 0
        return {"stage": script, "ok": ok, "rc": p.returncode,
                "sec": dur, "tail": tail if not ok else ""}
    except subprocess.TimeoutExpired:
        return {"stage": script, "ok": False, "rc": None,
                "sec": round(time.monotonic() - t0, 1),
                "tail": "timeout"}
    except Exception as e:
        return {"stage": script, "ok": False, "rc": None,
                "sec": round(time.monotonic() - t0, 1),
                "tail": str(e)}


def main() -> int:
    args = set(sys.argv[1:])
    quick = "--quick" in args
    export_only = "--export-only" in args
    emb = "--emb" in args
    force = "--force" in args
    dry = "--dry-run" in args

    budget = 120.0 if export_only else (180.0 if quick else 600.0)
    for a in args:
        if a.startswith("--max-seconds="):
            try:
                budget = float(a.split("=", 1)[1])
            except ValueError:
                pass

    needed, lags = needed_scripts()
    plan = []
    est = {}
    if export_only or quick:
        # hook modes stay light: exports only (~35s measured). build is
        # ~517s and writes devin.db in place -- never inside a hook.
        # build/topic_map/emb run via manual `sync_once` at act end
        # (or a future idle watcher, pending owner).
        if force or lags.get("export", 0) > EXPORT_LAG_S or not needed:
            plan = [s for s, _t, _e in STAGES[:2]]
    else:
        for script, _tag, _e in STAGES:
            if force or script in needed:
                plan.append(script)
        if emb and (force or EMB_STAGE[0] in needed):
            plan.append(EMB_STAGE[0])
    for script, _t, e in STAGES:
        est[script] = e
    est[EMB_STAGE[0]] = EMB_STAGE[2]

    summary = {"mode": ("export-only" if export_only else
                        "quick" if quick else "full"),
               "budget_s": budget, "lags": lags, "plan": plan,
               "ran": [], "skipped_budget": False}
    if dry:
        summary["dry"] = True
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    if not plan:
        summary["note"] = "nothing needed"
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0

    if not acquire_lock():
        summary["note"] = "locked"
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0

    t_start = time.monotonic()
    try:
        for script in plan:
            left = budget - (time.monotonic() - t_start)
            if est.get(script, 60.0) > left:
                # chain is ordered: skipping a stage invalidates
                # everything downstream (fresh mirror -> old db etc.)
                summary.setdefault("skipped_est", []).append(script)
                summary["skipped_est_rest"] = plan[plan.index(script) + 1:]
                break
            if left < 5:
                summary["skipped_budget"] = True
                break
            res = run_stage(script, left)
            summary["ran"].append(res)
            log_line(tool="sync_once", action="stage", **res)
            if not res["ok"] and res["rc"] not in (None,):
                # hard failure -> stop the chain, downstream would be stale
                summary["stopped_on_error"] = script
                break
    finally:
        release_lock()

    summary["elapsed_s"] = round(time.monotonic() - t_start, 1)
    log_line(tool="sync_once", action="done", mode=summary["mode"],
             ran=[(r["stage"], r["ok"], r["sec"]) for r in summary["ran"]],
             elapsed=summary["elapsed_s"])
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
