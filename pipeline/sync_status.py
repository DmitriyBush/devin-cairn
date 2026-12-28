#!/usr/bin/env python3
"""sync_status.py -- cheap lag report for the derived memory layers.

Sources of truth: sessions.db + kit files. Derived caches:
<kit>/sessions mirror, memory\\devin.db, memory\\emb.db,
V1 topic map. This script measures lag without rebuilding anything.

fast=True  -> file mtimes + small status/meta reads only (hook-safe).
fast=False -> adds sqlite counts and the .md max-mtime walk (manual).

Writes memory\\sync_status.json only with --write. Never mutates sources.
"""
import json
import os
import sqlite3
import sys
import time

from _kit import ROOT, SESSIONS_DB  # noqa: E402

MIRROR = os.path.join(ROOT, "sessions")
DEVIN_DB = os.path.join(ROOT, "memory", "devin.db")
EMB_DB = os.path.join(ROOT, "memory", "emb.db")
TOPIC_MAP = os.environ.get(
    "DEVIN_TOPIC_MAP",
    os.path.join(ROOT, "holds", "_aspects", "memory_graph",
                 "experiments", "V1_topic_map.json"))
EXPORT_STATUS = os.path.join(MIRROR, "_export_status.json")
ACP_STATUS = os.path.join(MIRROR, "_acp_status.json")
SYNC_STATUS = os.path.join(ROOT, "memory", "sync_status.json")

SCAN_EXT = {".md", ".jsonl"}
SKIP_DIRS = {"_versions", "scratch", "sessions", ".git", "node_modules"}
EMB_SKIP_EXT = {".jsonl"}

EXPORT_LAG_S = 300
BUILD_LAG_S = 120
TOPIC_LAG_S = 120
EMB_LAG_S = 300
FILES_LAG_S = 300


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _meta(db_path: str, keys):
    if not os.path.exists(db_path):
        return {}
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % db_path.replace("\\", "/"), uri=True,
            timeout=3)
        try:
            q = ",".join("?" * len(keys))
            rows = con.execute(
                f"select key,value from meta where key in ({q})",
                tuple(keys)).fetchall()
            return {k: v for k, v in rows}
        finally:
            con.close()
    except Exception:
        return {}


def _count(db_path: str, table: str) -> int | None:
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % db_path.replace("\\", "/"), uri=True,
            timeout=3)
        try:
            return con.execute(f"select count(*) from {table}").fetchone()[0]
        finally:
            con.close()
    except Exception:
        return None


def _sessions_db_details():
    if not os.path.exists(SESSIONS_DB):
        return {"ok": False}
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % SESSIONS_DB.replace("\\", "/"), uri=True,
            timeout=3)
        try:
            return {
                "ok": True,
                "sessions": con.execute(
                    "select count(*) from sessions").fetchone()[0],
                "max_created": con.execute(
                    "select max(created_at) from message_nodes"
                ).fetchone()[0] or 0,
            }
        finally:
            con.close()
    except Exception:
        return {"ok": False}


def _mirror_scan():
    files = 0
    latest = 0.0
    latest_name = ""
    try:
        with os.scandir(MIRROR) as it:
            for e in it:
                if e.name.endswith(".messages.jsonl") and e.is_file():
                    files += 1
                    mt = e.stat().st_mtime
                    if mt > latest:
                        latest, latest_name = mt, e.name
    except OSError:
        pass
    return files, latest, latest_name


def _md_max_mtime():
    latest = 0.0
    count = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.lower().endswith(".md"):
                continue
            if fn.lower().endswith(tuple(EMB_SKIP_EXT)):
                continue
            path = os.path.join(dirpath, fn)
            try:
                mt = os.path.getmtime(path)
            except OSError:
                continue
            count += 1
            if mt > latest:
                latest = mt
    return latest, count


def collect(fast: bool = False) -> dict:
    now = int(time.time())
    out = {"ts": now, "fast": fast, "watermarks": {}, "lags": {},
           "needed": [], "next": None}

    src_wm = max(_mtime(SESSIONS_DB), _mtime(SESSIONS_DB + "-wal"))
    out["watermarks"]["sessions_db"] = src_wm or None

    exp = _read_json(EXPORT_STATUS) or {}
    mirror_files, mirror_mt, mirror_name = _mirror_scan()
    mirror_wm = float(exp.get("exported_at") or 0) or mirror_mt
    out["watermarks"]["mirror"] = mirror_wm or None
    out["watermarks"]["mirror_export_status"] = bool(exp)

    devin_mt = _mtime(DEVIN_DB)
    devin_meta = _meta(DEVIN_DB, ["built_at"])
    try:
        devin_built = int(devin_meta.get("built_at") or devin_mt or 0)
    except (TypeError, ValueError):
        devin_built = int(devin_mt or 0)
    out["watermarks"]["devin_db"] = devin_mt or None
    out["watermarks"]["devin_built_at"] = devin_built or None

    emb_meta = _meta(EMB_DB, ["built_at", "file_vec_built_at"])
    try:
        emb_built = int(emb_meta.get("built_at") or _mtime(EMB_DB) or 0)
        file_vec_built = int(emb_meta.get("file_vec_built_at") or 0)
    except (TypeError, ValueError):
        emb_built = file_vec_built = 0
    out["watermarks"]["emb_db"] = _mtime(EMB_DB) or None
    out["watermarks"]["emb_built_at"] = emb_built or None
    out["watermarks"]["file_vec_built_at"] = file_vec_built or None

    topic_mt = _mtime(TOPIC_MAP)
    out["watermarks"]["topic_map"] = topic_mt or None

    lags = out["lags"]
    if src_wm and mirror_wm:
        lags["export"] = max(0, int(src_wm - mirror_wm))
    if mirror_wm and devin_mt:
        lags["build"] = max(0, int(mirror_wm - devin_mt))
    if devin_mt and topic_mt:
        lags["topic_map"] = max(0, int(devin_mt - topic_mt))
    if devin_built and emb_built:
        lags["emb"] = max(0, int(devin_built - emb_built))

    needed = out["needed"]
    if lags.get("export", 0) > EXPORT_LAG_S:
        needed += ["export_sessions.py", "export_acp.py"]
    if not os.path.exists(DEVIN_DB):
        if mirror_wm:
            needed.append("build_memory_db.py")
    elif lags.get("build", 0) > BUILD_LAG_S:
        needed.append("build_memory_db.py")
    if os.path.exists(DEVIN_DB) and (
            not topic_mt or lags.get("topic_map", 0) > TOPIC_LAG_S):
        needed.append("topic_map_sync.py")
    if not os.path.exists(EMB_DB) or lags.get("emb", 0) > EMB_LAG_S:
        if os.path.exists(DEVIN_DB):
            needed.append("emb_sync.py")

    details = {
        "mirror_files": mirror_files,
        "mirror_latest": mirror_name or None,
        "export_status": exp or None,
        "acp_status": _read_json(ACP_STATUS),
        "devin_counts": {},
        "emb_counts": {},
    }
    if not fast:
        details["sessions_db"] = _sessions_db_details()
        details["devin_counts"] = {
            "messages": _count(DEVIN_DB, "messages"),
            "tool_calls": _count(DEVIN_DB, "tool_calls"),
            "files_fts": _count(DEVIN_DB, "files_fts"),
        }
        details["emb_counts"] = {
            "vec": _count(EMB_DB, "vec"),
            "file_vec": _count(EMB_DB, "file_vec"),
            "file_vec_stale": _count(EMB_DB, "file_vec_stale"),
        }
        md_wm, md_count = _md_max_mtime()
        out["watermarks"]["md_max"] = md_wm or None
        details["md_files"] = md_count
        if md_wm and file_vec_built:
            lags["emb_files"] = max(0, int(md_wm - file_vec_built))
            if lags["emb_files"] > FILES_LAG_S:
                needed.append("emb_files_sync.py")
        elif md_wm and not file_vec_built and os.path.exists(EMB_DB):
            needed.append("emb_files_sync.py")
    out["details"] = details
    out["next"] = needed[0] if needed else None
    return out


def write_status(st: dict) -> str:
    os.makedirs(os.path.dirname(SYNC_STATUS), exist_ok=True)
    slim = {k: st.get(k) for k in
            ("ts", "fast", "watermarks", "lags", "needed", "next")}
    with open(SYNC_STATUS, "w", encoding="utf-8", newline="\n") as f:
        json.dump(slim, f, ensure_ascii=False)
    return SYNC_STATUS


def main() -> int:
    fast = "--fast" in sys.argv
    write = "--write" in sys.argv
    st = collect(fast=fast)
    if write:
        st["status_file"] = write_status(st)
    print(json.dumps(st, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
