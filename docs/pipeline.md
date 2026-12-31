# docs/pipeline.md -- the machinery

All commands run from the kit root. Paths resolve via
`pipeline/_kit.py`: `DEVIN_HOME` env overrides, otherwise the kit
root is the parent of `pipeline/`.

## Memory chain

```
sessions.db (harness store, read-only)
  -> export_sessions.py      jsonl mirror -> sessions/*.jsonl
  -> export_acp.py           ACP protocol layer -> *.acp.jsonl
  -> build_memory_db.py      derived index -> memory/devin.db (FTS5+stem)
  -> emb_sync.py             optional BGE vectors -> memory/emb.db
  -> inject.py               UserPromptSubmit recall hook
```

- `python pipeline/sync_once.py` -- run the whole chain once.
- `python pipeline/sync_status.py` -- lag report (derived vs source).
- `python pipeline/checkpoint.py "note"` -- durable state snapshot
  for crash recovery + audit line.

## Recall

- `python pipeline/devin_search.py "query" [-n 10] [--sem] [--sem-merge]`
  -- pull-search over devin.db; `--sem` adds the embedding layer.
- Filters: `--session`, `--since/--until`, `--topic`.
- `python pipeline/search_eval.py` -- measure changes against
  `reports/search_golden.json`. Format:
  `{"items": [{"id": "...", "q": "query", "k": 5, "expect": "..."}]}`
  -- fill it with queries whose right answer you know, then use it
  to A/B any search change.

## Gates (hooks)

`.devin/hooks.v1.json` wires:

| Event | Script | Job |
|---|---|---|
| UserPromptSubmit | inject.py | recall relevant memory into context |
| PreToolUse | guard.py | laws as code: territory, secrets, git-write, snapshots |
| SessionStart | guard.py --session-start | "dark cockpit": report broken parts |
| Stop | actclose.py | one-shot "document the act" gate |
| PostCompaction | postcompact.py | flag for re-injection after compaction |

`python pipeline/guard.py selftest` -- 63-case self-check.
`python pipeline/guard.py status` -- territories and health.

### Git-write sanctions

`guard.py` blocks every git/gh network write. The single legal
path through is an owner sanction: a JSON file in
`secrets/_sanctions/<op>_*.json` (see its README). Ops:
`git_push`, `gh_write`, `git_network`. Fresh 7 days, consumed on
first use, logged as `sanction_used`. The agent creates one only
after an explicit owner instruction and quotes the owner's words
in `quote` -- the file IS the materialized permission.

## Housekeeping

- `python pipeline/trash.py <path>` -- legal deletion (nothing is
  deleted; files move to TRASH_ROOT, restorable).
- `python pipeline/pdf2md.py <src> <out>` -- PDF -> markdown drafts.
- `python pipeline/topic_map_sync.py` -- optional: sync a topic map
  if you build one (`DEVIN_ASPECT`).

## Env overrides

| Var | Meaning |
|---|---|
| `DEVIN_HOME` | kit root (default: parent of pipeline/) |
| `DEVIN_TRASH_ROOT` | trash destination (default: `<root>/_trash`) |
| `DEVIN_INHERITANCE` | read-only heritage dir for guard/search |
| `DEVIN_SHARED` | extra shared write territory (optional) |
| `DEVIN_TOPIC_MAP` / `DEVIN_HIER_MAP` / `DEVIN_ASPECT` | topic-map paths |
| `DEVIN_KEYFILE`, `DEVIN_VAULT_PASSWORD` | vault access |
