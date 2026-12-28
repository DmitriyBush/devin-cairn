#!/usr/bin/env python3
"""B1-file (scale-design v1): BGE embeddings for the FILE layer.

Corpus = same .md set as build_memory_db.index_files (SCAN_EXT,
SKIP_DIRS, ROOT) -- memory/, reports/, holds/, plan/carryover/etc.
Files are chunked (~2400 chars, paragraph-packed) because BGE
embeds passages, not whole documents.

Vectors -> <kit>/memory/emb.db table `file_vec`
(path, chunk, mtime, text_hash, text, vec) -- DERIVED layer,
append/incremental by (path, chunk, text_hash). Stale rows are
archived to `file_vec_stale` before removal (no silent DROP).

Encoder: local BGE server (BGE_HOST:BGE_PORT env, default 127.0.0.1:9252).
same newline-JSON protocol as emb_sync.py / E_L2.

Status file for the background_jobs pattern:
memory\\emb_files_status.json (+ .jsonl history).
"""
import hashlib
import json
import os
import socket
import sqlite3
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_memory_db import ROOT, SCAN_EXT, SKIP_DIRS  # noqa: E402

EMB_DB = os.path.join(ROOT, "memory", "emb.db")
STATUS = os.path.join(ROOT, "memory", "emb_files_status.json")
STATUS_HIST = os.path.join(ROOT, "memory", "emb_files_status.jsonl")
BGE_HOST = os.environ.get("BGE_HOST", "127.0.0.1")
BGE_PORT = int(os.environ.get("BGE_PORT", "9252"))
BATCH = 8
CHUNK_SIZE = 2400
# .jsonl логи индексируются в FTS (build_memory_db), но НЕ в семантику:
# сырой JSONL шумен для BGE, а ~150 чанков = ~25 мин кодирования.
EMB_SKIP_EXT = {".jsonl"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS file_vec(
  path TEXT NOT NULL, chunk INTEGER NOT NULL, mtime REAL,
  text_hash TEXT, text TEXT, vec BLOB,
  PRIMARY KEY(path, chunk));
CREATE TABLE IF NOT EXISTS file_vec_stale(
  path TEXT, chunk INTEGER, mtime REAL,
  text_hash TEXT, text TEXT, vec BLOB, archived_at INTEGER);
"""


def status(state: str, progress: str = ""):
    row = {"ts": int(time.time()), "state": state,
           "progress": progress}
    try:
        with open(STATUS, "w", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
        with open(STATUS_HIST, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def guard_single_writer():
    try:
        import psutil
        me = os.getpid()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cl = [str(c) for c in (p.info.get("cmdline") or [])]
                name = (p.info.get("name") or "").lower()
                if (p.info["pid"] != me and "python" in name
                        and any(c.endswith("emb_files_sync.py")
                                for c in cl)):
                    print(f"ABORT: другой emb_files_sync жив "
                          f"(pid={p.info['pid']})", flush=True)
                    sys.exit(2)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except ImportError:
        pass


def chunk_text(text: str, size: int = CHUNK_SIZE) -> list[str]:
    """Paragraph-packed chunks; oversized blocks hard-split."""
    text = text.replace("\r\n", "\n")
    blocks = [b.strip() for b in text.split("\n\n") if b.strip()]
    out, cur = [], ""
    for b in blocks:
        if len(b) > size:
            if cur:
                out.append(cur)
                cur = ""
            for i in range(0, len(b), size):
                out.append(b[i:i + size])
            continue
        if cur and len(cur) + 2 + len(b) > size:
            out.append(cur)
            cur = b
        else:
            cur = b if not cur else cur + "\n\n" + b
    if cur:
        out.append(cur)
    return out


def scan_corpus():
    """-> {(rel_path, chunk_idx): (mtime, text)} desired state."""
    want = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if (not fn.lower().endswith(tuple(SCAN_EXT))
                    or fn.lower().endswith(tuple(EMB_SKIP_EXT))):
                continue
            path = os.path.join(dirpath, fn)
            try:
                st = os.stat(path)
                with open(path, encoding="utf-8",
                          errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            rel = os.path.relpath(path, ROOT)
            for i, ch in enumerate(chunk_text(text)):
                want[(rel, i)] = (st.st_mtime, ch)
    return want


def main():
    guard_single_writer()
    status("running", "scan")
    want = scan_corpus()
    n_chunks = len(want)
    print(f"corpus: {len({p for p, _ in want})} files, "
          f"{n_chunks} chunks", flush=True)

    emb = sqlite3.connect(EMB_DB)
    emb.executescript(SCHEMA)
    have = {(p, c): h for p, c, h in emb.execute(
        "SELECT path, chunk, text_hash FROM file_vec")}
    want_keys = set(want)
    stale = [k for k in have if k not in want_keys]
    if stale:
        now = int(time.time())
        emb.executemany(
            "INSERT INTO file_vec_stale SELECT path, chunk, mtime,"
            " text_hash, text, vec, ? FROM file_vec"
            " WHERE path=? AND chunk=?", [(now, p, c) for p, c in stale])
        emb.executemany("DELETE FROM file_vec WHERE path=? AND chunk=?",
                        [(p, c) for p, c in stale])
        emb.commit()
        print(f"stale: {len(stale)} rows archived", flush=True)

    todo = []
    for key, (mtime, text) in want.items():
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
        if have.get(key) != h:
            todo.append((key[0], key[1], mtime, h, text))
    print(f"file_vec: {len(have)} rows, todo={len(todo)}", flush=True)
    if not todo:
        status("done", "nothing to encode")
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
    try:
        for i in range(0, len(todo), BATCH):
            chunk = todo[i:i + BATCH]
            texts = [r[4][:8000] for r in chunk]
            vecs = encode(texts)
            for r, v in zip(chunk, vecs):
                emb.execute(
                    "INSERT OR REPLACE INTO file_vec"
                    " VALUES(?,?,?,?,?,?)",
                    (r[0], r[1], r[2], r[3], r[4],
                     np.asarray(v, dtype=np.float32).tobytes()))
            emb.commit()
            done += len(chunk)
            el = time.time() - t0
            rate = done / el if el else 0
            eta = (len(todo) - done) / rate if rate else 0
            prog = (f"{done}/{len(todo)} "
                    f"({el:.0f}s, ~{eta/60:.0f}min left)")
            print(f"  {prog}", flush=True)
            status("running", prog)
    except Exception as e:
        sock.close()
        status("error", str(e)[:200])
        raise
    sock.close()
    emb.execute("INSERT OR REPLACE INTO meta VALUES('file_vec_built_at',?)",
                (str(int(time.time())),))
    emb.commit()
    status("done", f"{done} chunks in {time.time()-t0:.0f}s")
    print(f"done: encoded {done} chunks in {time.time()-t0:.0f}s "
          f"-> {EMB_DB} file_vec", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
