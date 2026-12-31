#!/usr/bin/env python3
"""DEPRECATED (2026-12-31): Devin Desktop removed acp-messages/ --
agent thoughts now live in sessions.db message_nodes.thinking and
are indexed by build_memory_db.load_mirror directly. This exporter
remains ONLY to refresh legacy *.acp.jsonl mirrors on old installs;
it exits cleanly when the source dir is absent.

Legacy note: unique value vs sessions.db mirror was agent_thought
(reasoning), subagent events, full tool_call protocol.

Output: sessions\\<slug>.acp.jsonl  {position, kind, text, ts}
        sessions\\acp_map.json      acp-file -> session slug mapping
Unmatched ACP files -> pseudo-slug acp-<hash8> (save-all principle).

Mapping acp->session: overlap of user_message texts against
sessions\\*.messages.jsonl user-role contents (titles collide on
"Продолжим." -- content disambiguates).
"""
import json
import os
import sqlite3
import sys
import time

from _kit import ACP_DIR, ROOT  # noqa: E402

MIRROR = os.path.join(ROOT, "sessions")

INDEXED_KINDS = {"agent_thought"}  # v0: thoughts are the unique layer


def _ro(db_path: str) -> sqlite3.Connection:
    return sqlite3.connect(
        "file:%s?mode=ro" % db_path.replace("\\", "/"), uri=True)


def _text_of(payload: str) -> tuple[str, str]:
    """Return (text, iso_ts) extracted from an ACP message payload."""
    try:
        d = json.loads(payload)
    except Exception:
        return "", ""
    texts, ts = [], ""
    content = d.get("content")
    if isinstance(content, dict):
        content = [content]
    for chunk in content or []:
        if not isinstance(chunk, dict):
            continue
        c = chunk.get("content")
        if isinstance(c, dict) and c.get("type") == "text" and c.get("text"):
            texts.append(c["text"])
        elif isinstance(c, str) and c:
            texts.append(c)
        meta = chunk.get("_meta") or {}
        if not ts and isinstance(meta, dict) \
                and meta.get("cognition.ai/timestamp"):
            ts = meta["cognition.ai/timestamp"]
    if not texts:
        # tool_call etc: fall back to title/kind
        cont = d.get("content")
        if isinstance(cont, dict):
            t = cont.get("title")
            if t:
                texts.append(str(t))
    return " ".join(texts).strip(), ts


def load_acp(db_path: str) -> dict:
    con = _ro(db_path)
    try:
        meta = dict(con.execute("select key, value from meta"))
        rows = con.execute(
            "select position, kind, payload from messages "
            "order by position").fetchall()
    finally:
        con.close()
    events, user_texts = [], []
    for pos, kind, payload in rows:
        text, ts = _text_of(payload)
        events.append({"position": pos, "kind": kind,
                       "text": text, "ts": ts})
        if kind == "user_message" and text:
            user_texts.append(" ".join(text.split()))
    try:
        info = json.loads(meta.get("info") or "{}")
        title = info.get("title") or ""
    except Exception:
        title = ""
    return {"events": events, "user_texts": user_texts,
            "title": title,
            "message_count": int(meta.get("message_count") or 0)}


def session_user_texts(mirror: str) -> dict[str, set[str]]:
    out = {}
    for fn in os.listdir(mirror):
        if not fn.endswith(".messages.jsonl"):
            continue
        slug = fn[: -len(".messages.jsonl")]
        texts = set()
        with open(os.path.join(mirror, fn), encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("role") == "user" and r.get("content"):
                    texts.add(" ".join(str(r["content"]).split()))
        out[slug] = texts
    return out


def match_session(user_texts: list[str], sess_texts: dict[str, set[str]]
                  ) -> tuple[str | None, float]:
    if not user_texts:
        return None, 0.0
    uniq = set(user_texts)
    best, best_score = None, 0.0
    for slug, texts in sess_texts.items():
        hit = len(uniq & texts)
        score = hit / max(1, len(uniq))
        if score > best_score:
            best, best_score = slug, score
    return (best, best_score) if best_score >= 0.5 else (None, best_score)


def main() -> int:
    if not os.path.isdir(ACP_DIR):
        print(f"acp dir not found (source retired by Desktop): "
              f"{ACP_DIR}", file=sys.stderr)
        return 0
    os.makedirs(MIRROR, exist_ok=True)
    sess_texts = session_user_texts(MIRROR)
    mapping, unmatched = {}, []
    stats = {"files": 0, "events": 0, "thoughts": 0}

    for fn in sorted(os.listdir(ACP_DIR)):
        if not fn.endswith(".db"):
            continue
        path = os.path.join(ACP_DIR, fn)
        try:
            acp = load_acp(path)
        except Exception as e:
            print(f"skip {fn}: {e}", file=sys.stderr)
            continue
        if not acp["events"]:
            continue
        stats["files"] += 1
        stats["events"] += len(acp["events"])
        stats["thoughts"] += sum(
            1 for e in acp["events"] if e["kind"] in INDEXED_KINDS)

        slug, score = match_session(acp["user_texts"], sess_texts)
        h = fn[:-3]
        if slug is None:
            slug = f"acp-{h[:8]}"
            unmatched.append({"file": fn, "slug": slug,
                              "score": round(score, 2),
                              "title": acp["title"],
                              "events": len(acp["events"])})
        mapping[fn] = {"slug": slug, "score": round(score, 2),
                       "title": acp["title"],
                       "events": len(acp["events"])}

        out = os.path.join(MIRROR, f"{slug}.acp.jsonl")
        with open(out, "w", encoding="utf-8") as f:
            for e in acp["events"]:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        print(f"{fn[:12]}… -> {slug} (score={score:.2f}, "
              f"events={len(acp['events'])})")

    with open(os.path.join(MIRROR, "acp_map.json"), "w",
              encoding="utf-8") as f:
        json.dump({"generated_at": int(time.time()),
                   "mapping": mapping, "unmatched": unmatched},
                  f, ensure_ascii=False, indent=2)
    with open(os.path.join(MIRROR, "_acp_status.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump({"ts": int(time.time()), "files": stats["files"],
                   "events": stats["events"], "thoughts": stats["thoughts"],
                   "unmatched": len(unmatched)}, f, ensure_ascii=False)
    print(f"\nacp export: files={stats['files']} events={stats['events']} "
          f"thoughts={stats['thoughts']} unmatched={len(unmatched)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
