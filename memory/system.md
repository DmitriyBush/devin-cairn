# system.md -- what this workspace IS (read this first)

This folder is a **devin-cairn** workspace: a file-based memory
overlay for a Devin agent. It exists because Devin has no native
memory between sessions -- this system builds one out of plain
files the agent maintains itself.

## The one-paragraph answer

Sessions are mirrored to `sessions/*.jsonl`, indexed into
`memory/devin.db` (SQLite FTS5 + stem layer, optionally augmented
by embeddings in `memory/emb.db`), and `pipeline/inject.py` pulls
relevant memories into every new prompt via a UserPromptSubmit
hook. `pipeline/guard.py` enforces the laws of `plan.md` as code
(territory, secrets, snapshots, git-write sanction). Work objects
live in `holds/`; session state in `carryover.md`; secrets in an
owner-filled KeePass DB accessed via `pipeline/vault.py`.

## Layers at a glance

| Need | Mechanism |
|---|---|
| Remember across sessions | sessions mirror -> devin.db -> inject recall |
| Find anything fast | `pipeline/devin_search.py "query"` |
| Don't lose work to crashes | `carryover.md` + `checkpoint.py` + holds |
| Don't break the rules | `guard.py` PreToolUse/SessionStart hooks |
| Don't leak secrets | `vault.py` + guard secret patterns + audit.log |
| Don't lose files | `trash.py` (law 2) + `_versions/` snapshots (law 3) |
| Long jobs | status file + watcher subagent (`background_jobs.md`) |

## What is derived vs source

- SOURCE (never edit by hand): `memory/*.md`, `holds/`, `plan.md`,
  `carryover.md`, `sessions/*.jsonl` is a cache of the harness DB.
- DERIVED (rebuilt anytime): `memory/devin.db`, `memory/emb.db`,
  `sessions/*.jsonl` mirror.

Rebuild everything: `python pipeline/sync_once.py`.
Health: `python pipeline/sync_status.py`.

## Self-description layer (optional, template ships)

`memory/capabilities.md` + a skill pointing at it -- a living map
of YOUR harness so the agent answers "how do I do X" with logical
paths. See `docs/self-description.md`. Empty template by design.

## Bootstrap state

If `memory/devin.db` does not exist yet, the system was cloned but
not bootstrapped -- see `BOOTSTRAP.md`.
