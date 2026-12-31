# memory/INDEX.md -- map of the file memory

`memory/` is the source of truth for what the agent knows between
sessions. Files are plain markdown; this index is the pointer.

## Convention

- One topic per file, kebab-case name.
- Every fact that must survive a session goes HERE, on disk --
  not in chat.
- Derived caches (`devin.db`, `emb.db`) are rebuilt from sources;
  never edit them by hand.

## Files

| File | Content |
|---|---|
| `system.md` | **what this workspace is** -- read first; makes recall answer "what is this system" |
| `modules.md` | what the kit ships (browser client, pipeline, holds, vault) -- answer "what can you do" |
| `sessions.md` | session/inheritance journal -- one line per session with a verdict |
| `services.md` | registry: which services/accounts/access we have (create when needed) |
| `secrets_access.md` | how vault.py is used; rules for secret handling (NO values) |
| `background_jobs.md` | pattern for long tasks: status files + watcher subagent |
| `aliases.json` | curated query aliases for search expansion |

## Derived layer (rebuilt by pipeline)

- `devin.db` -- FTS5 + stem index over sessions mirror + memory files
- `emb.db` -- optional BGE embeddings (semantic search layer)
- `query_log.jsonl`, `guard_log.jsonl`, `inject_log.jsonl` --
  append-only audit trails
