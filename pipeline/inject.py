#!/usr/bin/env python3
"""Injective memory v0 for Devin -- UserPromptSubmit hook.

Reads hook JSON on stdin ({"prompt": ..., "session_id": ..., "prompt_id": ...}),
searches <kit>/memory/devin.db (FTS5), and prints hookSpecificOutput
additionalContext when relevant own-layer memory exists. Silent otherwise --
must never block or delay the session meaningfully.

Recall-injection hook: searches devin.db (FTS5+stem) and prints
harness: FTS-only, single camera (raw prompt), budget ~2500 chars.
"""
import json
import os
import re
import sqlite3
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from expand import (expand_terms, qexpr, stem_terms,
                        window_snippet)
except Exception:  # expansion must never break injection
    expand_terms = lambda ts: ts  # noqa: E731
    stem_terms = lambda ts: ts  # noqa: E731
    window_snippet = lambda t, q, w=320: " ".join(t.split()[:40])  # noqa
    def qexpr(ts, mode):  # noqa: E731
        return (" AND " if mode == "and" else " OR ").join(
            '"%s"*' % t.replace('"', '""') for t in ts)

from _kit import ROOT  # noqa: E402
DB = os.path.join(ROOT, "memory", "devin.db")
LOG = os.path.join(ROOT, "memory", "inject_log.jsonl")
POSTCOMPACT_FLAG = os.path.join(ROOT, "memory", ".postcompact_pending")
POSTCOMPACT_DONE = os.path.join(ROOT, "memory", ".postcompact_consumed")
POSTCOMPACT_NOTE = ("Post-compaction: контекст сжат. Перед продолжением "
                    "перечитай carryover.md, "
                    "autonomy\\last_checkpoint.md и holds\\INDEX.md.")
CHARTER = os.path.join(ROOT, "autonomy", "active_charter.md")
CHARTER_NOTE = ("Active charter: autonomy\\active_charter.md "
                "(approved) — работать только в его scope/allowed; "
                "на yellow/red границе CHECKPOINT.md + стоп.")
SYNC_NOTE_LAST = os.path.join(ROOT, "memory", ".sync_note_last")
SYNC_NOTE_COOLDOWN = 1800

MAX_CHARS = 2500          # injection budget (chars), tunable budget
MAX_RESULTS = 4
SNIPPET_TOKENS = 14
TIMEOUT_BUDGET = 8.0      # seconds; abort search if exceeded

STOPWORDS = {
    # ru
    "и", "в", "во", "на", "с", "со", "по", "за", "из", "у", "о", "об", "от",
    "до", "для", "не", "ни", "а", "но", "да", "что", "как", "это", "этот",
    "эта", "эти", "тот", "так", "же", "бы", "ли", "мы", "вы", "он", "она",
    "они", "я", "ты", "мне", "нам", "вам", "его", "её", "их", "быть", "есть",
    "был", "была", "будет", "буду", "можно", "нужно", "надо", "пожалуйста",
    "скажи", "расскажи", "покажи", "сделай", "давай", "теперь", "ещё", "уже",
    "только", "очень", "когда", "где", "кто", "почему", "зачем", "если", "или",
    "чтобы", "про", "при", "без", "под", "над", "между", "через", "весь",
    "вся", "все", "всё", "мой", "моя", "наш", "ваш", "свой", "своя", "сам",
    "сама", "то", "вот", "там", "тут", "здесь", "сейчас", "потом", "пока",
    # en
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "is", "are", "was", "were", "be", "been", "it", "its", "this", "that",
    "you", "your", "i", "me", "my", "we", "our", "they", "them", "their",
    "do", "does", "did", "have", "has", "had", "can", "could", "will",
    "would", "should", "may", "might", "not", "no", "yes", "what", "how",
    "when", "where", "who", "why", "if", "then", "than", "so", "such",
    "please", "tell", "show", "make", "let", "lets", "now", "just", "also",
    "into", "about", "from", "up", "down", "out", "off", "over", "under",
}

SKIP_EXACT = {
    "да", "нет", "ок", "ok", "ага", "угу", "yes", "no", "y", "n", "продолжай",
    "continue", "далее", "дальше", "го", "go", "стоп", "stop", "хватит",
    "отбой", "отмена", "cancel", "привет", "hi", "hello",
    # workflow words: continuation context comes from carryover, not FTS
    "продолжим", "продолжаем", "продолжай", "вперёд", "вперед", "дальше",
    "поехали", "погнали", "окей", "okay", "понял", "понятно", "ясно",
}


def log_event(**kw):
    try:
        kw["ts"] = int(time.time())
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except OSError:
        pass


def postcompact_note() -> str | None:
    """Consume pending post-compaction flag once; return pointer text."""
    try:
        if not os.path.exists(POSTCOMPACT_FLAG):
            return None
        os.replace(POSTCOMPACT_FLAG, POSTCOMPACT_DONE)
        return POSTCOMPACT_NOTE
    except OSError:
        return None


def charter_note() -> str | None:
    """Pointer to active approved charter; None when absent/closed."""
    try:
        with open(CHARTER, encoding="utf-8") as f:
            head = f.read(4000)
        if re.search(r"status:\s*approved", head):
            return CHARTER_NOTE
    except OSError:
        pass
    return None


def sync_note() -> str | None:
    """One-line sync-lag reminder; throttled, fail-open."""
    try:
        import sync_status
        st = sync_status.collect(fast=True)
    except Exception:
        return None
    if not st.get("needed"):
        return None
    try:
        with open(SYNC_NOTE_LAST, encoding="utf-8") as f:
            last = float(f.read().strip() or 0)
    except Exception:
        last = 0.0
    now = time.time()
    if now - last < SYNC_NOTE_COOLDOWN:
        return None
    try:
        with open(SYNC_NOTE_LAST, "w", encoding="utf-8") as f:
            f.write(str(int(now)))
    except OSError:
        pass
    parts = []
    for key, label in (("export", "mirror"), ("build", "devin.db"),
                       ("topic_map", "topic_map"), ("emb", "emb"),
                       ("emb_files", "emb_files")):
        v = (st.get("lags") or {}).get(key)
        if v:
            parts.append(f"{label} lag {int(v)}s")
    detail = ", ".join(parts) or str(st.get("next"))
    return ("Sync maintenance: " + detail +
            ". Derived-слои отстают; source = sessions.db + kit files. "
            "На ближайшем checkpoint/конце акта прогони "
            "`python pipeline/sync_status.py`, затем "
            "export_sessions→export_acp→build_memory_db→topic_map_sync→"
            "emb_sync→emb_files_sync (emb_files_sync можно откладывать "
            "по N19).")


def terms(prompt: str) -> list[str]:
    words = re.findall(r"[\w]+", prompt, flags=re.UNICODE)
    seen, out = set(), []
    for w in words:
        lw = w.lower()
        if len(lw) > 1 and lw not in STOPWORDS and lw not in seen:
            seen.add(lw)
            out.append(lw)
    return out


def should_skip(prompt: str, ts: list[str]) -> str | None:
    p = re.sub(r"[^\w\s]", "", prompt.strip().lower())
    p = " ".join(p.split())
    if p in SKIP_EXACT:
        return "exact"
    if len(p) < 4:
        return "short"
    if not ts:
        return "no_terms"
    # single very short term => too noisy for FTS
    if len(ts) == 1 and len(ts[0]) < 6:
        return "single_short"
    return None


def fts_query(con, table: str, ts: list[str], mode: str, limit: int):
    expr = qexpr(ts, mode)
    disp = {
        "messages_fts": "session_id, role, node_id",
        "files_fts": "path, mtime",
        "messages_x": "session_id, role, node_id",
        "files_x": "path, mtime, orig",
    }[table]
    col = {"messages_fts": 3, "files_fts": 2,
           "messages_x": 3, "files_x": 2}[table]
    sel = disp
    if table.endswith("_fts"):
        sel += (f", snippet({table}, {col}, '>>>', '<<<', ' … ', "
                f"{SNIPPET_TOKENS}) AS snip")
    q = f"SELECT {sel} FROM {table} WHERE {table} MATCH ? ORDER BY rank LIMIT ?"
    return con.execute(q, (expr, limit)).fetchall()


def stem_search(con, ts: list[str], stems: list[str], stems_raw: list[str],
                seen: set, need: int,
                deadline: float | None = None) -> list[str]:
    """Stem-layer fallback: morphology/alias recall, window snippets."""
    lines = []
    for table in ("messages_x", "files_x"):
        if len(lines) >= need or (deadline is not None
                                  and time.time() > deadline):
            break
        rows = []
        try:
            rows = fts_query(con, table, stems_raw, "and", 3)
            if not rows and len(stems) >= 2:
                rows = fts_query(con, table, stems, "or", 2)
        except sqlite3.Error:
            continue
        for r in rows:
            if deadline is not None and time.time() > deadline:
                break
            if table == "messages_x":
                key = ("m", r["session_id"], r["node_id"])
                if key in seen:
                    continue
                seen.add(key)
                content = con.execute(
                    "select content from messages where session_id=?"
                    " and node_id=?",
                    (r["session_id"], r["node_id"])).fetchone()
                text = content[0] if content else ""
                tag = f"{r['session_id']}#{r['node_id']} {r['role']}"
            else:
                key = ("f", r["path"])
                if key in seen:
                    continue
                seen.add(key)
                text = r["orig"] or ""
                tag = r["path"]
            snip = " ".join(window_snippet(text, ts).split())
            if snip:
                lines.append(f"* [{tag}~stem] {snip}")
    return lines


def search(con, ts: list[str], deadline: float | None = None) -> list[str]:
    lines = []
    seen = set()
    expanded = expand_terms(ts)

    def expired() -> bool:
        return deadline is not None and time.time() > deadline

    # own memory layer first: messages (sessions) then files
    for table in ("messages_fts", "files_fts"):
        if expired():
            break
        rows = []
        try:
            rows = fts_query(con, table, ts, "and", MAX_RESULTS)
            weak = False
            if not rows and table == "messages_fts" and len(ts) >= 2:
                rows = fts_query(con, table, expanded, "or", 2)
                weak = bool(rows)
        except sqlite3.Error:
            continue
        for r in rows:
            if expired():
                break
            if table == "messages_fts":
                key = ("m", r["session_id"], r["node_id"])
                tag = f"{r['session_id']}#{r['node_id']} {r['role']}"
            else:
                key = ("f", r["path"])
                tag = r["path"]
            if key in seen:
                continue
            seen.add(key)
            snip = " ".join(str(r["snip"]).split()) \
                if "snip" in r.keys() else ""
            if not snip:
                continue
            lines.append(f"* [{tag}] {snip}")
        if rows:
            break  # one layer is enough for v0
    # stem layer only when orig recall was thin (keeps inject fast/quiet)
    if len(lines) < MAX_RESULTS and not expired():
        try:
            stems = stem_terms(expanded)
            stems_raw = stem_terms(ts)
            lines += stem_search(con, ts, stems, stems_raw, seen,
                                 MAX_RESULTS - len(lines), deadline)
        except Exception:
            pass
    return lines[:MAX_RESULTS]


def emit(context: str):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }, ensure_ascii=False))


def main() -> int:
    t0 = time.time()
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0  # no stdin / bad json -> silent
    prompt = data.get("prompt") or ""
    sid, pid = data.get("session_id"), data.get("prompt_id")
    if not prompt.strip():
        return 0

    ts = terms(prompt)
    why = should_skip(prompt, ts)
    if why:
        log_event(session_id=sid, prompt_id=pid, skip=why,
                  nterms=len(ts), ms=int((time.time() - t0) * 1000))
        return 0
    if not os.path.exists(DB):
        return 0

    try:
        deadline = t0 + TIMEOUT_BUDGET
        con = sqlite3.connect(
            "file:%s?mode=ro" % DB.replace("\\", "/"), uri=True, timeout=3)
        con.row_factory = sqlite3.Row
        con.set_progress_handler(
            lambda: 1 if time.time() > deadline else 0, 1000)
        lines = search(con, ts, deadline)
        con.close()
    except Exception:
        log_event(session_id=sid, prompt_id=pid, skip="db_error",
                  ms=int((time.time() - t0) * 1000))
        return 0

    ms = int((time.time() - t0) * 1000)
    if not lines:
        note = postcompact_note()
        cnote = charter_note()
        snote = sync_note()
        if note or cnote or snote:
            log_event(session_id=sid, prompt_id=pid, skip="pointer",
                      nterms=len(ts), ms=ms)
            emit("\n\n".join(x for x in (cnote, snote, note) if x))
            return 0
        log_event(session_id=sid, prompt_id=pid, skip="no_hits",
                  nterms=len(ts), ms=ms)
        return 0

    header = ("Recall (Devin memory, FTS, own layer -- может быть "
              "неполным; наследство (DEVIN_INHERITANCE) ищется отдельно):")
    body = "\n".join(lines)
    ctx = header + "\n" + body
    if len(ctx) > MAX_CHARS:
        ctx = ctx[:MAX_CHARS - 20] + "\n... (truncated)"
    cnote = charter_note()
    snote = sync_note()
    note = postcompact_note()
    prefix = "\n\n".join(x for x in (cnote, snote, note) if x)
    if prefix:
        ctx = prefix + "\n\n" + ctx
    log_event(session_id=sid, prompt_id=pid, skip=None, nterms=len(ts),
              hits=len(lines), ms=ms, ctx_len=len(ctx))
    emit(ctx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
