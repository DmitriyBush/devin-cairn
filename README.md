# devin-cairn

**Memory between sessions for Devin** -- a file-based overlay that
gives a Devin agent persistent memory, working-memory objects
("holds"), enforceable laws, and a secrets vault, all as plain
files your agent maintains itself.

A *cairn* is the pile of stones travelers leave for those who come
after -- this repo is that, for agents.

> **Provenance:** a simplified extraction of a production
> agent-memory overlay (reference lineage: a Wind-style harness
> companion system). Multi-agent messaging, browser, mail and
> cloud integrations were removed on purpose -- see
> `docs/extensions.md` for how to wire your own.

## What it is NOT

- Not a memory *service* -- no server, no vector DB requirement,
  no accounts. Everything is files + SQLite derived indexes.
- Not a prompt pack -- the hooks do the work (`guard.py` enforces
  laws as code, `inject.py` recalls memory into context).
- Not your data -- the repo ships **zero** real memory. You get
  the skeleton and synthetic seeds; your agent fills them.

## Quickstart

You don't install anything -- you hand this repo to your Devin
agent and it builds the system for you. See **`BOOTSTRAP.md`** --
it is the instruction sheet written *for the agent*, not for you.

TL;DR for the human:

1. `git clone` this repo into a folder (e.g. `~/devin-cairn`).
2. Open Devin in that folder, paste the bootstrap prompt.
3. The agent creates `secrets/devin.kdbx` instructions, adjusts
   `.devin/config.json` paths, runs `pipeline/sync_once.py`,
   self-tests, and reports.

## Layers

| Layer | What | Where |
|---|---|---|
| Entry | rules + session card + constitution | `AGENTS.md`, `carryover.md`, `plan.md` |
| Memory | sessions mirror -> FTS5 db -> optional embeddings -> recall | `pipeline/`, `sessions/`, `memory/` |
| Gates | laws as hooks: guard / inject / actclose / postcompact | `.devin/hooks.v1.json`, `pipeline/` |
| Working memory | holds -- per-object state that survives sessions | `holds/`, `docs/holds.md` |
| Secrets | empty KeePass template + audited access | `secrets/`, `pipeline/vault.py` |
| Docs | pipeline reference, extensions, holds format | `docs/` |

## Requirements

- Devin CLI / Devin Desktop (hooks API)
- Python 3.10+ (`pykeepass` optional, only for vault use;
  `sqlite3` stdlib for the memory db)
- Optional: an embedding endpoint for the semantic layer
  (`emb_sync.py`) -- off by default

## Honesty box (v0.1.0)

- Extracted from a real production setup, then sanitized: paths
  genericized (`DEVIN_HOME`), integrations removed, all memory
  data stripped.
- Self-tested (`guard.py selftest` = 63 cases) but NOT yet
  battle-tested on a second machine -- expect rough edges.
  Issues and PRs welcome; docs first, code second.

## License

Apache-2.0 -- see `LICENSE`.
