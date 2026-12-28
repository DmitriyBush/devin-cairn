#!/usr/bin/env python3
"""B1 (scale-design v1): incremental BGE embeddings for devin.db corpus.

Corpus rule = same as V1 topic map: main-chain user/assistant
messages with len(content) > 20. Vectors go to
<kit>/memory/emb.db (DERIVED layer, separate from devin.db --
devin.db is rebuilt from scratch; emb.db is append-only by
(session_id, node_id) and survives rebuilds).

Encoder: local BGE server (BGE_HOST:BGE_PORT env).
(newline-JSON {texts} -> {dense}), same protocol as E_L2.
Idempotent: existing (sid,nid) skipped; safe to re-run after
pipeline sync. Double-writer guard (incident 28.11).
"""
import json
import os
import socket
import sqlite3
import sys
import time

import numpy as np

from _kit import ROOT  # noqa: E402
DB = os.path.join(ROOT, "memory", "devin.db")
EMB_DB = os.path.join(ROOT, "memory", "emb.db")
BGE_HOST = os.environ.get("BGE_HOST", "127.0.0.1")
BGE_PORT = int(os.environ.get("BGE_PORT", "9252"))
BATCH = 8
MIN_LEN = 20
DIM = 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS vec(
  session_id TEXT NOT NULL, node_id INTEGER NOT NULL,
  role TEXT, text_hash TEXT, vec BLOB,
  PRIMARY KEY(session_id, node_id));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


def guard_single_writer():
    try:
        import psutil
        me = os.getpid()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cl = [str(c) for c in (p.info.get("cmdline") or [])]
                name = (p.info.get("name") or "").lower()
                if (p.info["pid"] != me and "python" in name
                        and any(c.endswith("emb_sync.py") for c in cl)):
                    print(f"ABORT: другой emb_sync жив "
                          f"(pid={p.info['pid']})", flush=True)
                    sys.exit(2)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except ImportError:
        pass


def corpus(con):
    return con.execute(
        "SELECT session_id, node_id, role, content FROM messages "
        "WHERE in_main_chain=1 AND role IN ('user','assistant') "
        "AND length(COALESCE(content,'')) > ? "
        "ORDER BY session_id, node_id", (MIN_LEN,)).fetchall()


def main():
    guard_single_writer()
    if not os.path.exists(DB):
        print(f"{DB} missing -- run build_memory_db.py first",
              file=sys.stderr)
        return 1
    src = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"),
                          uri=True)
    rows = corpus(src)
    print(f"corpus: {len(rows)} nodes", flush=True)

    os.makedirs(os.path.dirname(EMB_DB), exist_ok=True)
    emb = sqlite3.connect(EMB_DB)
    emb.executescript(SCHEMA)
    have = {(s, n) for s, n in emb.execute(
        "SELECT session_id, node_id FROM vec")}
    todo = [r for r in rows if (r[0], r[1]) not in have]
    stale = have - {(r[0], r[1]) for r in rows}
    print(f"emb.db: {len(have)} vectors, todo={len(todo)}, "
          f"stale={len(stale)}", flush=True)

    if not todo:
        print("nothing to encode", flush=True)
        return 0

    sock = socket.create_connection((BGE_HOST, BGE_PORT), 300)
    sock.settimeout(300)
    f = sock.makefile("rw", encoding="utf-8", newline="\n")

    def encode(texts):
        f.write(json.dumps({"texts": texts}, ensure_ascii=False)
                + "\n")
        f.flush()
        resp = json.loads(f.readline())
        if "error" in resp:
            raise RuntimeError(resp["error"])
        return resp["dense"]

    t0 = time.time()
    done = 0
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        texts = [r[3][:8000] if r[3] else "" for r in chunk]
        vecs = encode(texts)
        for r, v in zip(chunk, vecs):
            h = str(abs(hash((r[3] or "")[:200])))
            emb.execute(
                "INSERT OR REPLACE INTO vec VALUES(?,?,?,?,?)",
                (r[0], r[1], r[2], h,
                 np.asarray(v, dtype=np.float32).tobytes()))
        emb.commit()
        done += len(chunk)
        el = time.time() - t0
        rate = done / el if el else 0
        eta = (len(todo) - done) / rate if rate else 0
        print(f"  {done}/{len(todo)} "
              f"({el:.0f}s, ~{eta/60:.0f}min left)", flush=True)
    sock.close()
    emb.execute("INSERT OR REPLACE INTO meta VALUES('built_at',?)",
                (str(int(time.time())),))
    emb.commit()
    print(f"done: encoded {done} vectors in {time.time()-t0:.0f}s "
          f"-> {EMB_DB}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
