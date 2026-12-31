#!/usr/bin/env python3
"""Build <kit>/memory/devin.db from the jsonl mirror + markdown files.

devin.db is a DERIVED index (помада): rebuilt from scratch every run.
Source of truth = <kit>/sessions/*.jsonl + markdown files on disk.
"""
import json
import os
import sqlite3
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand import stem_text

from _kit import ROOT  # noqa: E402
MIRROR = os.path.join(ROOT, "sessions")
DB = os.path.join(ROOT, "memory", "devin.db")
SCAN_EXT = {".md", ".jsonl"}
SKIP_DIRS = {"_versions", "scratch", "sessions", ".git", "node_modules"}

SCHEMA = """
CREATE TABLE sessions(
  slug TEXT PRIMARY KEY, title TEXT, working_directory TEXT, model TEXT,
  agent_mode TEXT, created_at INTEGER, last_activity_at INTEGER,
  main_chain_id INTEGER, exported_at INTEGER);
CREATE TABLE messages(
  session_id TEXT NOT NULL, node_id INTEGER NOT NULL,
  parent_node_id INTEGER, role TEXT, content TEXT,
  node_created_at INTEGER, in_main_chain INTEGER NOT NULL,
  PRIMARY KEY(session_id, node_id));
CREATE TABLE tool_calls(
  session_id TEXT NOT NULL, tool_call_id TEXT NOT NULL, title TEXT,
  kind TEXT, tool_call_json TEXT, tool_call_update_json TEXT,
  source_node_ids TEXT,
  PRIMARY KEY(session_id, tool_call_id));
CREATE VIRTUAL TABLE messages_fts USING fts5(
  session_id UNINDEXED, role UNINDEXED, node_id UNINDEXED, content);
CREATE VIRTUAL TABLE files_fts USING fts5(
  path UNINDEXED, mtime UNINDEXED, content);
CREATE VIRTUAL TABLE messages_x USING fts5(
  session_id UNINDEXED, role UNINDEXED, node_id UNINDEXED, x);
CREATE VIRTUAL TABLE messages_clean_fts USING fts5(
  session_id UNINDEXED, role UNINDEXED, node_id UNINDEXED, content);
CREATE VIRTUAL TABLE messages_clean_x USING fts5(
  session_id UNINDEXED, role UNINDEXED, node_id UNINDEXED, x);
CREATE VIRTUAL TABLE files_x USING fts5(
  path UNINDEXED, mtime UNINDEXED, x, orig UNINDEXED);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""

# session metadata lives only in sessions.db, not in the mirror; we keep a
# sidecar written by export_sessions.py? -> instead read titles from
# sessions table is impossible post-export. Solution: export_sessions also
# writes <slug>.session.json. Fallback: slug only.
SESSION_JSON = "{slug}.session.json"
ACP_INDEXED = {"agent_thought"}  # unique layer vs sessions.db mirror

MONTHS_RU_NOM = [
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
]
MONTHS_RU_PREP = [
    "январе", "феврале", "марте", "апреле", "мае", "июне",
    "июле", "августе", "сентябре", "октябре", "ноябре", "декабре",
]
MONTHS_RU_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


def ru_date(epoch) -> str:
    if not epoch:
        return ""
    try:
        dt = datetime.fromtimestamp(epoch)
    except (OverflowError, OSError, ValueError):
        return ""
    m = dt.month - 1
    return (
        f"{dt.day} {MONTHS_RU_GEN[m]} {dt.year} "
        f"({dt.date().isoformat()}; {MONTHS_RU_NOM[m]}/{MONTHS_RU_PREP[m]})"
    )


def rebuild_db() -> sqlite3.Connection:
    con = sqlite3.connect(DB)
    con.executescript("DROP TABLE IF EXISTS messages_fts;"
                      "DROP TABLE IF EXISTS files_fts;"
                      "DROP TABLE IF EXISTS messages_x;"
                      "DROP TABLE IF EXISTS files_x;"
                      "DROP TABLE IF EXISTS messages_clean_fts;"
                      "DROP TABLE IF EXISTS messages_clean_x;"
                      "DROP TABLE IF EXISTS messages;"
                      "DROP TABLE IF EXISTS tool_calls;"
                      "DROP TABLE IF EXISTS sessions;"
                      "DROP TABLE IF EXISTS meta;"
                      + SCHEMA)
    return con


def load_mirror(con: sqlite3.Connection) -> tuple[int, int, int]:
    nmsg = ntool = nthought = 0
    for fn in sorted(os.listdir(MIRROR)):
        if not fn.endswith(".messages.jsonl"):
            continue
        slug = fn[: -len(".messages.jsonl")]
        sj = os.path.join(MIRROR, SESSION_JSON.format(slug=slug))
        meta = {}
        if os.path.exists(sj):
            meta = json.load(open(sj, encoding="utf-8"))
        con.execute(
            "insert or replace into sessions values(?,?,?,?,?,?,?,?,?)",
            (slug, meta.get("title"), meta.get("working_directory"),
             meta.get("model"), meta.get("agent_mode"),
             meta.get("created_at"), meta.get("last_activity_at"),
             meta.get("main_chain_id"), int(time.time())),
        )
        created = ru_date(meta.get("created_at"))
        last = ru_date(meta.get("last_activity_at"))
        meta_text = " ".join(
            str(x) for x in (
                slug,
                meta.get("title") or "",
                meta.get("working_directory") or "",
                meta.get("model") or "",
                meta.get("agent_mode") or "",
                f"created {created}".strip(),
                f"last_activity {last}".strip(),
            ) if x
        )
        con.execute(
            "insert into files_fts values(?,?,?)",
            (f"sessions\\{slug}.session.json",
             meta.get("last_activity_at") or meta.get("created_at") or 0,
             meta_text),
        )
        con.execute(
            "insert into files_x values(?,?,?,?)",
            (f"sessions\\{slug}.session.json",
             meta.get("last_activity_at") or meta.get("created_at") or 0,
             stem_text(meta_text), meta_text),
        )
        bad = 0
        with open(os.path.join(MIRROR, fn), encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    bad += 1
                    continue
                con.execute(
                    "insert or replace into messages values(?,?,?,?,?,?,?)",
                    (slug, r["node_id"], r["parent_node_id"], r["role"],
                     r.get("content"), r.get("node_created_at"),
                     1 if r.get("in_main_chain") else 0),
                )
                if r.get("in_main_chain") and r.get("content"):
                    con.execute(
                        "insert into messages_fts values(?,?,?,?)",
                        (slug, r.get("role"), r["node_id"], r["content"]),
                    )
                    con.execute(
                        "insert into messages_x values(?,?,?,?)",
                        (slug, r.get("role"), r["node_id"],
                         stem_text(r["content"])),
                    )
                    # B4 clean layer: same corpus rule as emb_sync
                    # (main-chain user/assistant, len>20), whitespace
                    # normalized; no tool/system/agent_thought noise.
                    if (r.get("role") in ("user", "assistant")
                            and len(r["content"].strip()) > 20):
                        clean = " ".join(r["content"].split())
                        con.execute(
                            "insert into messages_clean_fts"
                            " values(?,?,?,?)",
                            (slug, r.get("role"), r["node_id"], clean),
                        )
                        con.execute(
                            "insert into messages_clean_x"
                            " values(?,?,?,?)",
                            (slug, r.get("role"), r["node_id"],
                             stem_text(clean)),
                        )
                # agent_thought layer: `thinking` field moved into
                # sessions.db message_nodes (Desktop dropped
                # acp-messages/). Same FTS role as legacy .acp.jsonl.
                th = r.get("thinking")
                if isinstance(th, dict):
                    th = th.get("thinking")
                if r.get("in_main_chain") and th:
                    con.execute(
                        "insert into messages_fts values(?,?,?,?)",
                        (slug, "agent_thought", r["node_id"], th),
                    )
                    con.execute(
                        "insert into messages_x values(?,?,?,?)",
                        (slug, "agent_thought", r["node_id"],
                         stem_text(th)),
                    )
                    nthought += 1
                nmsg += 1
        if bad:
            print(f"  warn: {fn}: skipped {bad} unparseable line(s)")
        tfile = os.path.join(MIRROR, f"{slug}.tools.jsonl")
        if os.path.exists(tfile):
            bad = 0
            with open(tfile, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except json.JSONDecodeError:
                        bad += 1
                        continue
                    tc = r.get("tool_call_json")
                    title = kind = None
                    if tc:
                        try:
                            d = json.loads(tc)
                            title, kind = d.get("title"), d.get("kind")
                        except Exception:
                            pass
                    con.execute(
                        "insert or replace into tool_calls values(?,?,?,?,?,?,?)",
                        (slug, r["tool_call_id"], title, kind, tc,
                         r.get("tool_call_update_json"),
                         r.get("source_node_ids")),
                    )
                    ntool += 1
            if bad:
                print(f"  warn: {tfile}: skipped {bad} unparseable line(s)")
    return nmsg, ntool, nthought


def load_acp(con: sqlite3.Connection) -> int:
    """Index agent_thought events from *.acp.jsonl into the FTS layers.

    node_id is stored NEGATIVE (-position-1) so it can never collide
    with real DAG node ids; devin_search resolves it back via the
    .acp.jsonl mirror.
    """
    n = 0
    for fn in sorted(os.listdir(MIRROR)):
        if not fn.endswith(".acp.jsonl"):
            continue
        slug = fn[: -len(".acp.jsonl")]
        bad = 0
        with open(os.path.join(MIRROR, fn), encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    bad += 1
                    continue
                if e.get("kind") not in ACP_INDEXED or not e.get("text"):
                    continue
                nid = -int(e["position"]) - 1
                con.execute(
                    "insert into messages_fts values(?,?,?,?)",
                    (slug, "agent_thought", nid, e["text"]),
                )
                con.execute(
                    "insert into messages_x values(?,?,?,?)",
                    (slug, "agent_thought", nid, stem_text(e["text"])),
                )
                n += 1
        if bad:
            print(f"  warn: {fn}: skipped {bad} unparseable line(s)")
    return n


def index_files(con: sqlite3.Connection) -> int:
    n = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.lower().endswith(tuple(SCAN_EXT)):
                continue
            path = os.path.join(dirpath, fn)
            try:
                st = os.stat(path)
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            rel = os.path.relpath(path, ROOT)
            con.execute(
                "insert into files_fts values(?,?,?)",
                (rel, st.st_mtime, text),
            )
            con.execute(
                "insert into files_x values(?,?,?,?)",
                (rel, st.st_mtime, stem_text(text), text),
            )
            n += 1
    return n


def main() -> int:
    if not os.path.isdir(MIRROR):
        print(f"mirror not found: {MIRROR} -- run export_sessions.py first",
              file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = rebuild_db()
    nmsg, ntool, nthought = load_mirror(con)
    nacp = load_acp(con)
    nfiles = index_files(con)
    con.execute(
        "insert or replace into meta values('built_at',?)",
        (str(int(time.time())),),
    )
    con.commit()
    print(f"devin.db rebuilt: messages={nmsg} tool_calls={ntool} "
          f"thoughts={nthought} acp_legacy={nacp} files={nfiles} -> {DB}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
