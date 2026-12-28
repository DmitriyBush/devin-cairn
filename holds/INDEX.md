# holds/INDEX.md -- work queue registry

Each row = one work object ("hold"). Update at the end of every act.
A new object of work gets a hold BEFORE work starts (AGENTS.md).

| Hold | Status | Next phase |
|---|---|---|
| <name> | active / paused / done | <one line> |

## Hold format

`holds/<name>/PROJECT.md` -- see `docs/holds.md` for the template.
