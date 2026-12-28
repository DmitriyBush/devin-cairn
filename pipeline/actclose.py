#!/usr/bin/env python3
"""actclose.py -- Stop hook: one-shot "document the act" gate.

Fires when the agent finishes a turn (Stop event). If the session did
real work (>= MIN_TOOL_CALLS tool calls in live sessions.db) and neither
carryover.md nor memory\\sessions.md was touched since the session
started, the FIRST stop is converted into a block with an instruction
to document the act. Exactly one nudge per session (flag file); the
`stop_hook_active` payload field and the flag both prevent loops.

Why: documentation discipline lived only in rules -- compaction/crash
could lose the intention. This makes the reminder mechanical (law 10:
stop carries reason + lawful path, never a silent wall). Second gate
(doc_, law 11): code files changed but no doc evidence under
reports/memory/holds -> one nudge.

stdin: hook event JSON {session_id, stop_hook_active, ...}
stdout: {} allow  |  {"decision":"block","reason":...} one nudge
Fail-open on any error (log to memory\\guard_log.jsonl).
"""
import json
import os
import sqlite3
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from _kit import ROOT, SESSIONS_DB  # noqa: E402
CARRYOVER = os.path.join(ROOT, "carryover.md")
SESSIONS_MD = os.path.join(ROOT, "memory", "sessions.md")
FLAGS = os.path.join(ROOT, "memory", ".actclose_flags")
GUARD_LOG = os.path.join(ROOT, "memory", "guard_log.jsonl")
MIN_TOOL_CALLS = 8

# --- doc gate (law 11): code without docs = unfinished work -----------
CODE_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".ps1", ".bat", ".sql",
            ".sh", ".css", ".html"}
DOC_EXT = {".md", ".rst", ".txt"}
SCAN_SKIP_DIRS = {"_versions", "scratch", "sessions", ".git",
                  "node_modules", "__pycache__", "secrets"}
DOC_MIN_PATHS = ("reports", "memory", "holds")
DOC_EXCLUDE_NAMES = {"sessions.md", "INDEX.md"}
SCAN_BUDGET_S = 8.0


def log(**kw):
    try:
        kw["ts"] = int(time.time())
        os.makedirs(os.path.dirname(GUARD_LOG), exist_ok=True)
        with open(GUARD_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except OSError:
        pass


def flag_path(sid: str, prefix: str = "") -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in sid)
    return os.path.join(FLAGS, prefix + safe)


def session_stats(sid: str):
    """(tool_calls, created_at) from live sessions.db, read-only."""
    try:
        con = sqlite3.connect(
            "file:" + SESSIONS_DB.replace("\\", "/") + "?mode=ro", uri=True,
            timeout=3)
        try:
            tc = con.execute(
                "select count(*) from tool_call_state where session_id=?",
                (sid,)).fetchone()[0]
            ca = con.execute(
                "select created_at from sessions where id=?",
                (sid,)).fetchone()
            return tc, (ca[0] if ca else 0)
        finally:
            con.close()
    except Exception as e:
        log(tool="actclose", action="db_error", err=str(e))
        return -1, 0


def docs_touched_since(created_at: int) -> bool:
    for p in (CARRYOVER, SESSIONS_MD):
        try:
            if os.path.getmtime(p) >= created_at:
                return True
        except OSError:
            pass
    return False


def scan_code_docs(created_at: int):
    """(code_changed, doc_changed) under ROOT since created_at.

    doc evidence = .md/.rst/.txt inside reports/, memory/, holds/,
    excluding sessions.md/INDEX.md (those satisfy the act gate only).
    Bounded by SCAN_BUDGET_S; on timeout returns (False, False) --
    fail-open, no nudge.
    """
    deadline = time.monotonic() + SCAN_BUDGET_S
    code_changed = doc_changed = False
    for dirpath, dirnames, filenames in os.walk(ROOT):
        if time.monotonic() > deadline:
            return False, False
        dirnames[:] = [d for d in dirnames
                       if d not in SCAN_SKIP_DIRS]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in CODE_EXT and ext not in DOC_EXT:
                continue
            path = os.path.join(dirpath, fn)
            try:
                if os.path.getmtime(path) < created_at:
                    continue
            except OSError:
                continue
            rel = os.path.relpath(path, ROOT)
            top = rel.split(os.sep)[0]
            if ext in CODE_EXT:
                code_changed = True
            elif (ext in DOC_EXT and top in DOC_MIN_PATHS
                    and fn not in DOC_EXCLUDE_NAMES):
                doc_changed = True
            if code_changed and doc_changed:
                return True, True
    return code_changed, doc_changed


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if data.get("stop_hook_active"):
        return 0
    sid = data.get("session_id") or ""
    if not sid:
        return 0

    fp = flag_path(sid)
    dfp = flag_path(sid, "doc_")

    tc, created_at = session_stats(sid)
    if tc < 0:
        return 0  # can't measure -> fail-open
    if tc < MIN_TOOL_CALLS:
        return 0  # chat-only session, nothing to document

    if not docs_touched_since(created_at) and not os.path.exists(fp):
        os.makedirs(FLAGS, exist_ok=True)
        with open(fp, "w") as f:
            f.write(str(int(time.time())))
        log(tool="actclose", action="nudge", session_id=sid,
            tool_calls=tc)
        print(json.dumps({
            "decision": "block",
            "reason":
                "Акт не задокументирован (guard/actclose): в сессии "
                f"{tc} tool_calls, но carryover.md и memory\\sessions.md "
                "не обновлялись. Прежде чем завершать: запиши в carryover.md "
                "что сделано/решено/открыто, добавь строку в "
                "memory\\sessions.md (дата, сессия, итог, вердикт), при "
                "наличии проблем -- в reports\\ или memory\\. Затем "
                "завершай ход нормально -- это единственное напоминание."},
            ensure_ascii=False))
        return 0

    # doc gate (law 11): code changed but no deep doc evidence
    if os.path.exists(dfp):
        return 0
    code_changed, doc_changed = scan_code_docs(created_at)
    if code_changed and not doc_changed:
        os.makedirs(FLAGS, exist_ok=True)
        with open(dfp, "w") as f:
            f.write(str(int(time.time())))
        log(tool="actclose", action="doc_nudge", session_id=sid,
            tool_calls=tc)
        print(json.dumps({
            "decision": "block",
            "reason":
                "Код без документации (закон 11): в сессии менялись "
                "кодовые файлы, но нет новой записи в reports\\, "
                "memory\\ или holds\\ (кроме sessions.md/INDEX.md). "
                "Добавь документацию: запись в reports\\pipeline_*.md, "
                "docstring, PROJECT.md/NOTES.md холда -- затем "
                "завершай. Единственное напоминание."},
            ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
