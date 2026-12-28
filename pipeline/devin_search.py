#!/usr/bin/env python3
"""Pull-recall over <kit>/memory/devin.db (FTS5 + stem layer).

Usage: python devin_search.py "поисковый запрос" [-n 10] [--files]
       [--sessions] [--no-expand]

v1 (search v1): query expansion -- Russian light stemmer (symmetric
stem tables *_x) + curated aliases (memory\\aliases.json).
Orig tables give readable snippets; stem tables give recall for
inflected/synonym formulations. Stem hits show a window of the
original text.

Cascade reminder (from AGENTS.md): this searches OUR layer only.
Optional read-only inheritance (DEVIN_INHERITANCE) is queried separately.
"""
import argparse
import json
import os
import re
import socket
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand import (expand_terms, qexpr, stem_terms,  # noqa: E402
                    window_snippet)
from querylog import log_query  # noqa: E402

from _kit import ROOT  # noqa: E402

DB = os.path.join(ROOT, "memory", "devin.db")
TOPIC_MAP = os.environ.get(
    "DEVIN_TOPIC_MAP",
    os.path.join(ROOT, "holds", "_aspects", "memory_graph",
                 "experiments", "V1_topic_map.json"))
HIER_MAP = os.environ.get(
    "DEVIN_HIER_MAP",
    os.path.join(ROOT, "holds", "_aspects", "memory_graph",
                 "experiments", "V1_hierarchy.json"))

# table -> (content column index for snippet, display columns)
TABLES = {
    "files_fts": (2, "path", "mtime"),
    "messages_fts": (3, "session_id", "role", "node_id"),
    "messages_clean_fts": (3, "session_id", "role", "node_id"),
}
# stem tables -> (x column index, display columns, orig column name|None)
XTABLES = {
    "files_x": (2, "path", "mtime", "orig"),
    "messages_x": (3, "session_id", "role", "node_id", None),
    "messages_clean_x": (3, "session_id", "role", "node_id", None),
}


def terms(query: str) -> list[str]:
    words = re.findall(r"[\w]+", query, flags=re.UNICODE)
    return [w for w in words if len(w) > 1]


def fts_rows(con, table: str, ts: list[str], expanded: list[str],
             limit: int) -> list[sqlite3.Row]:
    col, *disp = TABLES[table]
    sel = ", ".join(disp)
    sql = (f"SELECT rowid, {sel}, snippet({table}, {col}, '>>>', '<<<', "
           f"' … ', 18) AS snip FROM {table} WHERE {table} MATCH ? "
           f"ORDER BY rank LIMIT ?")
    out, seen = [], set()
    # AND on raw terms (precision); OR on expanded fills the remainder
    # (AND often returns only self-echo hits from our own transcripts)
    for mode, terms_q in (("and", ts), ("or", expanded)):
        if len(out) >= limit:
            break
        try:
            rows = con.execute(
                sql, (qexpr(terms_q, mode), limit)).fetchall()
        except sqlite3.OperationalError:
            return out
        for r in rows:
            if r["rowid"] not in seen:
                seen.add(r["rowid"])
                out.append(r)
    return out[:limit]


def xfts_rows(con, table: str, stems: list[str], stems_ex: list[str],
              limit: int) -> list[sqlite3.Row]:
    col, *rest = XTABLES[table]
    disp, orig_col = rest[:-1], rest[-1]
    sel = ", ".join(disp)
    if orig_col:
        sel += f", {orig_col} AS orig"
    sql = (f"SELECT rowid, {sel} FROM {table} WHERE {table} MATCH ? "
           f"ORDER BY rank LIMIT ?")
    out, seen = [], set()
    for mode, terms_q in (("and", stems), ("or", stems_ex)):
        if len(out) >= limit:
            break
        try:
            rows = con.execute(sql, (qexpr(terms_q, mode), limit)).fetchall()
        except sqlite3.OperationalError:
            return out
        for r in rows:
            if r["rowid"] not in seen:
                seen.add(r["rowid"])
                out.append(r)
    return out[:limit]


ACP_DIR = os.path.join(ROOT, "sessions")
_acp_cache = {}


def _acp_event(e: dict):
    """-> (text, epoch|None)"""
    ts = e.get("ts") or ""
    epoch = None
    try:
        epoch = datetime.fromisoformat(ts).timestamp()
    except ValueError:
        try:
            epoch = datetime.fromisoformat(ts[:26]).timestamp()
        except ValueError:
            pass
    return e.get("text", ""), epoch


def message_content(con, sid: str, nid: int) -> str:
    if nid < 0:
        # acp agent_thought event: node_id = -(position)-1
        if sid not in _acp_cache:
            path = os.path.join(ACP_DIR, f"{sid}.acp.jsonl")
            rows = {}
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        e = json.loads(line)
                        text, epoch = _acp_event(e)
                        rows[-int(e["position"]) - 1] = (text, epoch)
            except OSError:
                pass
            _acp_cache[sid] = rows
        return _acp_cache[sid].get(nid, ("", None))[0]
    r = con.execute(
        "select content from messages where session_id=? and node_id=?",
        (sid, nid)).fetchone()
    return r[0] if r else ""


def message_ts(con, sid: str, nid: int):
    """epoch|None for a message hit (real node or acp thought)."""
    if nid < 0:
        if sid not in _acp_cache:
            message_content(con, sid, nid)  # fills cache
        return _acp_cache.get(sid, {}).get(nid, ("", None))[1]
    r = con.execute(
        "select node_created_at from messages "
        "where session_id=? and node_id=?", (sid, nid)).fetchone()
    return r[0] if r else None


def _label(sid: str, nid: int) -> str:
    return f"{sid}#acp{-nid - 1}" if nid < 0 else f"{sid}#{nid}"


_TOPIC = None


def topic_index() -> dict:
    """(sid, nid) -> 'rank:label' из V1_topic_map.json.
    Лениво, молча пусто если карты нет."""
    global _TOPIC
    if _TOPIC is None:
        _TOPIC = {}
        try:
            data = json.load(open(TOPIC_MAP, encoding="utf-8"))
            for e in data.get("entries", []):
                tag = f"{e['rank']}:{e['label']}"
                for m in e.get("members", []):
                    _TOPIC[(m["sid"], m["nid"])] = tag
        except (OSError, json.JSONDecodeError):
            pass
    return _TOPIC


def topic_tag(sid: str, nid: int) -> str:
    tag = topic_index().get((sid, nid))
    return f" #{tag}" if tag else ""


def show_topics(deep: bool = False) -> int:
    """V1 «карта тем»: кластеры памяти с метками и медоидами.
    Источник — aspects/memory_graph/experiments/V1_*.json
    (оффлайн-артефакт стенда; пересборка — V1_topic_map.py /
    V1_hierarchy.py)."""
    path = HIER_MAP if deep else TOPIC_MAP
    if not os.path.exists(path):
        print(f"topic map not built: {path}")
        return 1
    data = json.load(open(path, encoding="utf-8"))
    if deep:
        hier = data["hierarchy"]
        print(f"topic map (hierarchy, tau={data['tau']}, "
              f"tau_sub={data['tau_sub']}): {len(hier)} clusters")
        for rank, e in enumerate(hier, 1):
            print(f"{rank:2d}. [{e['label']}] size={e['size']} "
                  f"sess={e['sessions']} medoid={e['medoid']}")
            for s in e.get("subtopics", []):
                print(f"      - ({s['size']}, sess={s['sessions']}) "
                      f"[{s['label']}] {s['medoid']}")
        return 0
    entries = data["entries"]
    print(f"topic map (tau={data['tau']}): {len(entries)} clusters, "
          f"{data['nodes']} nodes, {len(data['sessions'])} sessions")
    for e in entries:
        m = e["medoid"]
        print(f"{e['rank']:2d}. [{e['label']}] size={e['size']} "
              f"sess={e['sessions']} "
              f"{m['sid'][:16]}::{m['nid']}({m['role']}) — "
              f"{m['text'][:80].replace(chr(10), ' ')}")
    return 0


# --- B2: metadata filters (--session/--since/--until/--topic) -------------

_MONTHS = {}
for _i, (_n, _p, _g) in enumerate(zip(
        ("январь", "февраль", "март", "апрель", "май", "июнь",
         "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"),
        ("январе", "феврале", "марте", "апреле", "мае", "июне",
         "июле", "августе", "сентябре", "октябре", "ноябре", "декабре"),
        ("января", "февраля", "марта", "апреля", "мая", "июня",
         "июля", "августа", "сентября", "октября", "ноября", "декабря"))):
    for _f in (_n, _p, _g):
        _MONTHS[_f] = _i + 1
_MONTHS.update({"january": 1, "february": 2, "march": 3, "april": 4,
                "may": 5, "june": 6, "july": 7, "august": 8,
                "september": 9, "october": 10, "november": 11,
                "december": 12})


def parse_bound(text: str, end: bool = False):
    """'2026-11-29' | '29.11.2026' | '2026-11' | 'ноябрь 2026' |
    'ноября' (текущий год) -> epoch границы периода."""
    import calendar
    s = text.strip().lower().replace("г.", "").replace(",", " ")
    now = datetime.now()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", s)
    if m:
        y, mo = int(m[1]), int(m[2])
        if m[3]:
            dt = datetime(y, mo, int(m[3]))
            if end:
                dt = dt.replace(hour=23, minute=59, second=59)
        elif end:
            dt = datetime(y, mo, calendar.monthrange(y, mo)[1],
                          23, 59, 59)
        else:
            dt = datetime(y, mo, 1)
        return dt.timestamp()
    m = re.fullmatch(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})", s)
    if m:
        dt = datetime(int(m[3]), int(m[2]), int(m[1]))
        return (dt.replace(hour=23, minute=59, second=59).timestamp()
                if end else dt.timestamp())
    parts = s.split()
    if parts and parts[0] in _MONTHS:
        mo = _MONTHS[parts[0]]
        y = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() \
            else now.year
        last = calendar.monthrange(y, mo)[1]
        dt = datetime(y, mo, last if end else 1,
                      23 if end else 0, 59 if end else 0,
                      59 if end else 0)
        return dt.timestamp()
    return None


def session_ids(con, text: str):
    """--session: substring match over slug and title."""
    t = text.strip().lower()
    ids = set()
    for r in con.execute("select slug, title from sessions"):
        if t in r["slug"].lower() or t in (r["title"] or "").lower():
            ids.add(r["slug"])
    return ids


# --- B1: semantic layer (BGE via local bge_server, read-only) -------------

EMB_DB = os.path.join(ROOT, "memory", "emb.db")
BGE_HOST = os.environ.get("BGE_HOST", "127.0.0.1")
BGE_PORT = int(os.environ.get("BGE_PORT", "9252"))
_SEM = None  # (keys, matrix) | None | False


def sem_index():
    """Lazy load emb.db -> (keys[(sid,nid)], np.float32 matrix L2-norm)."""
    global _SEM
    if _SEM is not None:
        return _SEM or None
    _SEM = False
    try:
        import numpy as np
        con = sqlite3.connect("file:%s?mode=ro" % EMB_DB.replace(
            "\\", "/"), uri=True)
        rows = con.execute(
            "SELECT session_id, node_id, role, vec FROM vec").fetchall()
        if not rows:
            return None
        keys = [(s, n) for s, n, _r, _v in rows]
        roles = [r for _s, _n, r, _v in rows]
        mat = np.stack([np.frombuffer(v, dtype=np.float32)
                        for _s, _n, _r, v in rows])
        nrm = np.linalg.norm(mat, axis=1, keepdims=True)
        nrm[nrm == 0] = 1.0
        _SEM = (keys, roles, mat / nrm)
    except (OSError, sqlite3.Error, ValueError):
        pass
    return _SEM or None


def sem_encode(text: str):
    """One query -> L2-normalized float32 vector via bge_server."""
    import numpy as np
    s = socket.create_connection((BGE_HOST, BGE_PORT), 10)
    s.settimeout(60)
    f = s.makefile("rw", encoding="utf-8", newline="\n")
    f.write(json.dumps({"texts": [text[:8000]]},
                       ensure_ascii=False) + "\n")
    f.flush()
    resp = json.loads(f.readline())
    s.close()
    if "error" in resp:
        raise RuntimeError(resp["error"])
    v = np.asarray(resp["dense"][0], dtype=np.float32)
    n = float(np.linalg.norm(v)) or 1.0
    return v / n


_SEM_FILE = None  # (paths, texts, mtimes, matrix) | None | False


def sem_file_index():
    """Lazy load emb.db file_vec -> (paths, chunk_texts, mtimes, mat).
    File-layer embeddings from pipeline\\emb_files_sync.py."""
    global _SEM_FILE
    if _SEM_FILE is not None:
        return _SEM_FILE or None
    _SEM_FILE = False
    try:
        import numpy as np
        con = sqlite3.connect("file:%s?mode=ro" % EMB_DB.replace(
            "\\", "/"), uri=True)
        rows = con.execute(
            "SELECT path, text, mtime, vec FROM file_vec").fetchall()
        if not rows:
            return None
        paths = [r[0] for r in rows]
        texts = [r[1] or "" for r in rows]
        mtimes = [r[2] or 0 for r in rows]
        mat = np.stack([np.frombuffer(r[3], dtype=np.float32)
                        for r in rows])
        nrm = np.linalg.norm(mat, axis=1, keepdims=True)
        nrm[nrm == 0] = 1.0
        _SEM_FILE = (paths, texts, mtimes, mat / nrm)
    except (OSError, sqlite3.Error, ValueError):
        pass
    return _SEM_FILE or None


def topic_members(pattern: str):
    """--topic: 'rank' or label substring -> set[(sid,nid)]."""
    pat = pattern.strip().lower()
    out = set()
    for (sid, nid), tag in topic_index().items():
        rank, label = tag.split(":", 1)
        if pat == rank or pat in label.lower():
            out.add((sid, nid))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?")
    ap.add_argument("--topics", action="store_true",
                    help="show topic map of memory (V1 clusters)")
    ap.add_argument("--topics-deep", action="store_true",
                    help="topic map with subtopics (V1 hierarchy)")
    ap.add_argument("-n", "--limit", type=int, default=10)
    ap.add_argument("--files", action="store_true", help="only files")
    ap.add_argument("--sessions", action="store_true",
                    help="only messages (session transcripts)")
    ap.add_argument("--no-expand", action="store_true",
                    help="disable aliases/stem layer (v0 behaviour)")
    ap.add_argument("--session", metavar="TEXT",
                    help="filter messages to session(s) matching "
                         "slug/title substring")
    ap.add_argument("--since", metavar="DATE",
                    help="messages/files not older than DATE "
                         "(2026-11-29 | 29.11.2026 | 2026-11 | ноябрь 2026)")
    ap.add_argument("--until", metavar="DATE",
                    help="messages/files not newer than DATE (same formats)")
    ap.add_argument("--topic", metavar="PATTERN",
                    help="filter message hits to V1 topic cluster "
                         "(rank number or label substring)")
    ap.add_argument("--sem", action="store_true",
                    help="add semantic layer: BGE query embedding vs "
                         "memory/emb.db corpus (bge_server)")
    ap.add_argument("--sem-merge", action="store_true",
                    help="RRF-fuse FTS orig/stem + semantic hits into "
                         "one ranking (implies semantic corpus)")
    ap.add_argument("--rrf-k", type=int, default=60,
                    help="RRF rank constant (default 60)")
    ap.add_argument("--clean", action="store_true",
                    help="B4: message FTS/stem over clean corpus "
                         "(main-chain user/assistant len>20, "
                         "normalized; no tool/system/thoughts)")
    ap.add_argument("--topic-boost", action="store_true",
                    help="B5 v0: amplify hits in the dominant V1 topic "
                         "cluster of the top hits")
    ap.add_argument("--boost-factor", type=float, default=1.25,
                    help="B5: rrf multiplier for dominant-topic hits")
    args = ap.parse_args()

    if args.topics or args.topics_deep:
        return show_topics(deep=args.topics_deep)

    ts = terms(args.query or "")
    if not ts:
        print("query too short")
        return 1
    if not os.path.exists(DB):
        print(f"{DB} not built -- run pipeline\\build_memory_db.py",
              file=sys.stderr)
        return 1

    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"),
                          uri=True)
    con.row_factory = sqlite3.Row

    # --- B2 filters -----------------------------------------------------
    f_sess = session_ids(con, args.session) if args.session else None
    if args.session and not f_sess:
        print(f"no session matching '{args.session}'. sessions:")
        for r in con.execute("select slug, title from sessions "
                             "order by created_at"):
            print(f"  {r['slug']}  {(r['title'] or '')[:60]}")
        return 1
    try:
        since_ts = parse_bound(args.since) if args.since else None
        until_ts = (parse_bound(args.until, end=True)
                    if args.until else None)
    except (ValueError, OverflowError):
        since_ts = until_ts = None
        args.since = args.until = "INVALID"
    if ((args.since and since_ts is None) or
            (args.until and until_ts is None)):
        print("unparseable date; use 2026-11-29 | 29.11.2026 | 2026-11 | "
              "ноябрь 2026", file=sys.stderr)
        return 1
    f_topic = topic_members(args.topic) if args.topic else None
    if args.topic and not f_topic:
        print(f"topic '{args.topic}' not found in V1 map "
              f"(--topics to list)", file=sys.stderr)
    has_filters = bool(f_sess or since_ts or until_ts or f_topic)
    fetch_n = args.limit * 8 if has_filters else args.limit

    def keep_file(path: str, mtime) -> bool:
        if f_sess is not None:
            base = os.path.basename(path).lower()
            if not any(base.startswith(s.lower() + ".")
                       for s in f_sess):
                return False
        if since_ts is not None and (mtime or 0) < since_ts:
            return False
        if until_ts is not None and (mtime or 0) > until_ts:
            return False
        return True

    def keep_msg(sid: str, nid: int) -> bool:
        if f_sess is not None and sid not in f_sess:
            return False
        if f_topic is not None and (sid, nid) not in f_topic:
            return False
        if since_ts is not None or until_ts is not None:
            mts = message_ts(con, sid, nid)
            if mts is None:
                return False
            if since_ts is not None and mts < since_ts:
                return False
            if until_ts is not None and mts > until_ts:
                return False
        return True

    msg_fts = ("messages_clean_fts" if args.clean
               else "messages_fts")
    msg_x = ("messages_clean_x" if args.clean else "messages_x")

    # --- B1-RRF: fused ranking (FTS orig/stem + semantic) ----------------
    def run_rrf() -> int:
        pool = max(fetch_n, 100)
        k = max(1, args.rrf_k)
        cands = {}

        def add_file(path, mtime, snip, source, rank, sem=None):
            if not keep_file(path, mtime):
                return
            c = cands.setdefault(
                ("f", path),
                {"ident": f"[FILE {path}]", "kind": "FILE",
                 "topic": "", "snip": "", "sem": None, "src": {}})
            c["src"].setdefault(source, rank)
            if sem is not None and (c["sem"] is None or sem > c["sem"]):
                c["sem"] = sem
            if snip and not c["snip"]:
                c["snip"] = snip

        def add_msg(sid, nid, role, snip, source, rank, sem=None):
            if not keep_msg(sid, nid):
                return
            tt = topic_tag(sid, nid)
            c = cands.setdefault(
                ("m", sid, nid),
                {"ident": f"[MSG {_label(sid, nid)} {role}{tt}]",
                 "kind": "MSG", "topic": tt, "snip": "",
                 "sem": None, "src": {}})
            c["src"].setdefault(source, rank)
            if sem is not None and (c["sem"] is None or sem > c["sem"]):
                c["sem"] = sem
            if snip and not c["snip"]:
                c["snip"] = snip

        if has_filters:
            fl = ", ".join(f"{kk}={v}" for kk, v in (
                ("session", args.session), ("since", args.since),
                ("until", args.until), ("topic", args.topic)) if v)
            print(f"# filters: {fl}")

        if not args.sessions:
            for rank, r in enumerate(
                    fts_rows(con, "files_fts", ts, expanded, pool), 1):
                add_file(r["path"], r["mtime"], r["snip"], "fts", rank)
            if not args.no_expand:
                for rank, r in enumerate(
                        xfts_rows(con, "files_x", stems_ts, stems_ex,
                                  pool), 1):
                    add_file(r["path"], r["mtime"],
                             window_snippet(r["orig"] or "", ts),
                             "stem", rank)
        if not args.files:
            for rank, r in enumerate(
                    fts_rows(con, msg_fts, ts, expanded, pool), 1):
                add_msg(r["session_id"], r["node_id"], r["role"],
                        r["snip"], "fts", rank)
            if not args.no_expand:
                for rank, r in enumerate(
                        xfts_rows(con, msg_x, stems_ts, stems_ex,
                                  pool), 1):
                    content = message_content(
                        con, r["session_id"], r["node_id"])
                    add_msg(r["session_id"], r["node_id"], r["role"],
                            window_snippet(content, ts), "stem", rank)

        # semantic channel: ONE ranking over the shared BGE space
        # (messages vec + file_vec chunks compete by cosine)
        sem_note = fsem_note = None
        idx = sem_index() if not args.files else None
        fidx = sem_file_index() if not args.sessions else None
        if idx is None and not args.files:
            sem_note = "emb.db missing -- run pipeline\\emb_sync.py"
        if fidx is None and not args.sessions:
            fsem_note = ("file_vec missing -- run "
                         "pipeline\\emb_files_sync.py")
        sem_items = []  # (cos, kind, payload...) -- filtered, unranked
        if idx is not None or fidx is not None:
            try:
                qv = sem_encode(args.query or " ".join(ts))
            except (OSError, RuntimeError, ValueError) as e:
                sem_note = fsem_note = f"bge_server error: {e}"
            else:
                if idx is not None:
                    keys, roles, mat = idx
                    scores = mat @ qv
                    for i in scores.argsort()[::-1]:
                        sid, nid = keys[int(i)]
                        if not keep_msg(sid, nid):
                            continue
                        content = message_content(con, sid, nid)
                        sem_items.append(
                            (float(scores[int(i)]), "msg",
                             sid, nid, roles[int(i)], content))
                if fidx is not None:
                    fpaths, ftexts, fmtimes, fmat = fidx
                    fscores = fmat @ qv
                    best = {}
                    for i, s in enumerate(fscores):
                        p = fpaths[i]
                        if p not in best or s > best[p][0]:
                            best[p] = (float(s), ftexts[i],
                                       fmtimes[i])
                    for path, (sc, txt, mt) in best.items():
                        if keep_file(path, mt):
                            sem_items.append(
                                (sc, "file", path, mt, txt))
        # semantic channel: rank messages and files SEPARATELY, then let
        # both contribute an RRF term. Single shared ranking diluted files
        # tune the msg/file weight ratio on your own corpus
        # at combined-sem rank >100 while they were top-20 within files.
        sem_msgs = sorted((it for it in sem_items if it[1] == "msg"),
                          key=lambda x: -x[0])
        sem_files = sorted((it for it in sem_items if it[1] == "file"),
                           key=lambda x: -x[0])
        for rank, it in enumerate(sem_msgs[:pool], 1):
            _c, _k, sid, nid, role, content = it
            add_msg(sid, nid, role, window_snippet(content, ts),
                    "sem", rank, sem=it[0])
        for rank, it in enumerate(sem_files[:pool], 1):
            _c, _k, path, mt, txt = it
            add_file(path, mt, window_snippet(txt, ts),
                     "sem", rank, sem=it[0])

        # stage 1: fuse correlated lexical retrievers (orig FTS + stem)
        lex_w = {"fts": 1.0, "stem": 0.5}
        for c in cands.values():
            c["lex"] = sum(w / (k + rk) for s, rk in c["src"].items()
                           if (w := lex_w.get(s)))
            c["lex_rank"] = 0
        for i, c in enumerate(sorted(
                (c for c in cands.values() if c["lex"]),
                key=lambda c: -c["lex"]), 1):
            c["lex_rank"] = i
        # stage 2: RRF between lexical-hybrid and semantic retrievers
        for c in cands.values():
            c["rrf"] = (1.0 / (k + c["lex_rank"])
                        if c["lex_rank"] else 0.0)
            if "sem" in c["src"]:
                c["rrf"] += 1.0 / (k + c["src"]["sem"])
        ranked = sorted(cands.values(),
                        key=lambda c: (-c["rrf"], -(c["sem"] or -1.0),
                                       c["ident"]))

        # B5 v0: topic-scope boost -- the dominant V1 cluster among the
        # top hits amplifies its members (self-reinforcing by design;
        # measured against golden set, opt-in flag for A/B)
        if args.topic_boost and not args.topic:
            cnt = Counter(c["topic"].strip() for c in ranked[:15]
                          if c["topic"])
            if cnt:
                dom = cnt.most_common(1)[0][0]
                for c in ranked:
                    if c["topic"].strip() == dom:
                        c["rrf"] *= args.boost_factor
                ranked.sort(key=lambda c: (-c["rrf"],
                                           -(c["sem"] or -1.0),
                                           c["ident"]))

        print(f"== RRF MERGE (k={k}; stage1 lex=fts1.0+stem0.5, "
              f"stage2 lex-vs-sem) ==")
        for note in (sem_note, fsem_note):
            if note:
                print(f"  semantic unavailable: {note}")
        topic_hits = Counter()
        counts = {"files": 0, "messages": 0, "candidates": len(ranked)}
        shown = 0
        for rank, c in enumerate(ranked[: args.limit], 1):
            shown += 1
            if c["kind"] == "FILE":
                counts["files"] += 1
            else:
                counts["messages"] += 1
                if c["topic"]:
                    topic_hits[c["topic"].strip()] += 1
            srcs = "+".join(f"{s}#{rk}" for s, rk in
                            sorted(c["src"].items()))
            semtxt = (f" sem={c['sem']:.3f}"
                      if c["sem"] is not None else "")
            print(f"[{rank}] {c['ident']} rrf={c['rrf']:.4f}"
                  f"{semtxt} src={srcs}\n  {c['snip']}\n")
        if topic_hits:
            print("== TOPICS (V1 map) ==")
            for tag, n in topic_hits.most_common(5):
                print(f"  {tag} x{n}")
            print()

        elapsed_ms = int((time.time() - started) * 1000)
        source = ("files" if args.files else
                  "sessions" if args.sessions else "auto")
        filt = {kk: v for kk, v in (
            ("session", args.session), ("since", args.since),
            ("until", args.until), ("topic", args.topic)) if v}
        extra = {"mode": "rrf"}
        if args.clean:
            extra["clean"] = True
        if filt:
            extra["filters"] = filt
        log_query("devin_search", args.query, source, elapsed_ms,
                  counts, extra=extra)

        if not shown:
            print("nothing in own layer.")
            print("cascade: grep memory\\ reports\\ holds\\ -> "
                  "optionally query read-only inheritance "
                  "(DEVIN_INHERITANCE) -> declared 'not found' "
                  "only after home layer.")
        return 0

    expanded = ts if args.no_expand else expand_terms(ts)
    stems_ts = stem_terms(ts)
    stems_ex = stem_terms(expanded)

    started = time.time()
    if args.sem_merge:
        return run_rrf()
    shown = False
    seen = set()
    counts = {"files": 0, "messages": 0, "stem": 0}
    topic_hits = Counter()

    def emit_files():
        nonlocal shown
        n = 0
        for r in fts_rows(con, "files_fts", ts, expanded, fetch_n):
            if not keep_file(r["path"], r["mtime"]):
                continue
            if n >= args.limit:
                break
            n += 1
            shown = True
            counts["files"] += 1
            seen.add(("f", r["path"]))
            print(f"[FILE {r['path']}]\n  {r['snip']}\n")

    def emit_sessions():
        nonlocal shown
        n = 0
        for r in fts_rows(con, msg_fts, ts, expanded, fetch_n):
            if not keep_msg(r["session_id"], r["node_id"]):
                continue
            if n >= args.limit:
                break
            n += 1
            shown = True
            counts["messages"] += 1
            seen.add(("m", r["session_id"], r["node_id"]))
            tt = topic_tag(r["session_id"], r["node_id"])
            if tt:
                topic_hits[tt.strip()] += 1
            print(f"[{_label(r['session_id'], r['node_id'])} "
                  f"{r['role']}{tt}]\n  {r['snip']}\n")

    if has_filters:
        fl = ", ".join(f"{k}={v}" for k, v in (
            ("session", args.session), ("since", args.since),
            ("until", args.until), ("topic", args.topic)) if v)
        print(f"# filters: {fl}")

    if not args.sessions:
        emit_files()
    if not args.files:
        emit_sessions()

    # stem layer: recall for inflections/aliases the orig tables missed
    if not args.no_expand:
        stem_hits = []
        if not args.sessions:
            for r in xfts_rows(con, "files_x", stems_ts, stems_ex,
                               fetch_n):
                key = ("f", r["path"])
                if key in seen or not keep_file(r["path"], r["mtime"]):
                    continue
                seen.add(key)
                stem_hits.append(
                    ("FILE", r["path"],
                     window_snippet(r["orig"] or "", ts)))
        if not args.files:
            for r in xfts_rows(con, msg_x, stems_ts, stems_ex,
                               fetch_n):
                key = ("m", r["session_id"], r["node_id"])
                if (key in seen or
                        not keep_msg(r["session_id"], r["node_id"])):
                    continue
                seen.add(key)
                content = message_content(con, r["session_id"], r["node_id"])
                tt = topic_tag(r["session_id"], r["node_id"])
                if tt:
                    topic_hits[tt.strip()] += 1
                stem_hits.append(
                    (_label(r["session_id"], r["node_id"]) + tt,
                     r["role"], window_snippet(content, ts)))
        if stem_hits:
            shown = True
            counts["stem"] = len(stem_hits)
            print("== STEM LAYER (recall via morphology/aliases) ==")
            for tag, ident, snip in stem_hits[:args.limit]:
                print(f"[{tag} {ident}]\n  {snip}\n")

    # B1: semantic section (after FTS/stem, before TOPICS summary)
    if args.sem:
        idx = sem_index()
        if idx is None:
            print("== SEMANTIC ==\n  no emb.db -- run "
                  "pipeline\\emb_sync.py first\n")
        else:
            try:
                keys, roles, mat = idx
                qv = sem_encode(args.query or " ".join(ts))
                scores = mat @ qv
                top = scores.argsort()[::-1][: args.limit * 4]
                shown_sem = 0
                print("== SEMANTIC (BGE dense cosine) ==")
                for i in top:
                    sid, nid = keys[int(i)]
                    if shown_sem >= args.limit:
                        break
                    if not keep_msg(sid, nid):
                        continue
                    shown_sem += 1
                    shown = True
                    counts["sem"] = counts.get("sem", 0) + 1
                    content = message_content(con, sid, nid)
                    tt = topic_tag(sid, nid)
                    if tt:
                        topic_hits[tt.strip()] += 1
                    print(f"[{_label(sid, nid)} {roles[int(i)]}"
                          f"{tt} sem={scores[int(i)]:.3f}]\n"
                          f"  {window_snippet(content, ts)}\n")
                if not shown_sem:
                    print("  (no semantic hits after filters)\n")
            except (OSError, RuntimeError, ValueError) as e:
                print(f"== SEMANTIC ==\n  bge_server error: {e}\n")

    if topic_hits:
        print("== TOPICS (V1 map) ==")
        for tag, n in topic_hits.most_common(5):
            print(f"  {tag} x{n}")
        print()

    elapsed_ms = int((time.time() - started) * 1000)
    source = ("files" if args.files else
              "sessions" if args.sessions else "auto")
    filt = {k: v for k, v in (
        ("session", args.session), ("since", args.since),
        ("until", args.until), ("topic", args.topic)) if v}
    extra = {}
    if args.clean:
        extra["clean"] = True
    if filt:
        extra["filters"] = filt
    log_query("devin_search", args.query, source, elapsed_ms, counts,
              extra=extra or None)

    if not shown:
        print("nothing in own layer.")
        print("cascade: grep memory\\ reports\\ holds\\ -> "
              "optionally query read-only inheritance "
              "(DEVIN_INHERITANCE) -> declared 'not found' only after home layer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
