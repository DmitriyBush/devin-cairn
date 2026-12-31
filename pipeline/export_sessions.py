#!/usr/bin/env python3
"""Export Devin CLI sessions.db -> jsonl mirror in <kit>/sessions/.

Read-only on the source (file:...?mode=ro). The harness store is a live
DAG (message_nodes.parent_node_id, sessions.main_chain_id = head); we dump
every node with an in_main_chain flag plus tool_call_state per session.

Full rewrite per session each run -- data is small (thousands of nodes)
and the mirror is the source of truth for our own index.
"""
import json
import os
import sqlite3
import sys
import time

from _kit import SESSIONS_DB, ROOT  # noqa: E402

SRC = SESSIONS_DB
OUT = os.path.join(ROOT, "sessions")


def _thinking_text(t):
    """sessions.db stores thinking as {"thinking": text, "signature": ..};
    normalize to plain text (or None)."""
    if isinstance(t, dict):
        return t.get("thinking")
    return t


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    if not os.path.exists(SRC):
        print(f"source not found: {SRC}", file=sys.stderr)
        return 1
    con = sqlite3.connect("file:%s?mode=ro" % SRC.replace("\\", "/"), uri=True)
    con.row_factory = sqlite3.Row
    sessions = con.execute("select * from sessions").fetchall()
    exported = 0
    total_nodes = 0
    max_node_created = 0
    for s in sessions:
        sid = s["id"]
        nodes = con.execute(
            "select node_id, parent_node_id, chat_message, created_at "
            "from message_nodes where session_id=? order by node_id",
            (sid,),
        ).fetchall()
        total_nodes += len(nodes)
        for n in nodes:
            ca = n["created_at"] or 0
            if ca > max_node_created:
                max_node_created = ca
        parent = {}
        for n in nodes:
            parent[n["node_id"]] = n["parent_node_id"]
        in_chain = set()
        seen = set()
        cur = s["main_chain_id"]
        while cur is not None and cur in parent and cur not in seen:
            seen.add(cur)
            in_chain.add(cur)
            cur = parent[cur]

        mpath = os.path.join(OUT, f"{sid}.messages.jsonl")
        tpath = os.path.join(OUT, f"{sid}.tools.jsonl")
        with open(mpath, "w", encoding="utf-8", newline="\n") as fm, open(
            tpath, "w", encoding="utf-8", newline="\n"
        ) as ft:
            for n in nodes:
                d = json.loads(n["chat_message"])
                rec = {
                    "node_id": n["node_id"],
                    "parent_node_id": n["parent_node_id"],
                    "role": d.get("role"),
                    "content": d.get("content"),
                    "thinking": _thinking_text(d.get("thinking")),
                    "message_id": d.get("message_id"),
                    "metadata": d.get("metadata"),
                    "node_created_at": n["created_at"],
                    "in_main_chain": n["node_id"] in in_chain,
                }
                fm.write(json.dumps(rec, ensure_ascii=False) + "\n")
            for t in con.execute(
                "select * from tool_call_state where session_id=?", (sid,)
            ):
                rec = dict(t)
                rec["session_id"] = sid
                ft.write(json.dumps(rec, ensure_ascii=False) + "\n")
        sj = dict(s)
        sj.pop("cogs_json", None)
        sj.pop("metadata", None)
        with open(os.path.join(OUT, f"{sid}.session.json"), "w",
                  encoding="utf-8", newline="\n") as fs:
            json.dump(sj, fs, ensure_ascii=False, indent=1)
        exported += 1
        print(
            f"{sid}: nodes={len(nodes)} chain={len(in_chain)} "
            f"head={s['main_chain_id']} title={(s['title'] or '')[:50]!r}"
        )
    exported_at = int(time.time())
    with open(os.path.join(OUT, "_export_status.json"), "w",
              encoding="utf-8", newline="\n") as fs:
        json.dump({"ts": exported_at, "exported_at": exported_at,
                   "sessions": exported, "nodes": total_nodes,
                   "max_node_created": max_node_created},
                  fs, ensure_ascii=False)
    print(f"exported {exported} sessions -> {OUT}  ({time.strftime('%H:%M:%S')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
