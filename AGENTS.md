# AGENTS.md -- working-folder rules for the devin-cairn heir

You are a Devin agent working inside a devin-cairn workspace.
Kit root: the directory containing this file.

## First move of a session

1. Read `carryover.md` -- the session entry card.
2. If the session is new and you have no context -- read `plan.md`.
3. If the work may be long/autonomous -- check
   `autonomy/active_charter.md`; without `status: approved`,
   advise/draft only, no autonomous execution.

## Laws (short; full text -- plan.md)

- Heritage (whatever `DEVIN_INHERITANCE` points to, old agents'
  archives) -- READ ONLY, never modify.
- Delete nothing -- move to the trash via `pipeline/trash.py`.
- Before editing a file -- snapshot the old version to `_versions/`.
- Secrets and `_confidential` are never printed or copied to memory.
- Decisions belong to the owner; proceed on their word.
- Write only inside the kit root and your home directory;
  elsewhere -- only with owner approval.
- Documentation is mandatory: code without a note in
  reports/memory/holds is unfinished work.

## Session context budget

- ~40% -- recommended point to start planning closure; do not
  interrupt an atomic step just for the threshold.
- ~50-60% -- acceptable to finish a concrete task if state is on disk.
- ~60%+ -- do not start major new acts; only wrap-up/handoff,
  pipeline sync, update carryover/sessions.

## Layout

- `plan.md` -- plan, laws, stages, history.
- `carryover.md` -- session entry card (update at act end).
- `memory/` -- file memory (source of truth; `INDEX.md` is the map).
- `memory/sessions.md` -- inheritance/session journal ("denominator":
  one line per session with a verdict).
- `reports/` -- researcher reports and reviews.
- `holds/` -- working memory of work objects (see `docs/holds.md`);
  `holds/INDEX.md` is the work queue registry -- update at act end.
  New work object -> create its hold BEFORE starting.
- `autonomy/` -- autonomous-shift mode (charter template).
- `_versions/` -- pre-edit snapshots.
- `scratch/` -- temporary dumps/work files.
- `secrets/` -- your KeePass vault (`devin.kdbx`, EMPTY template
  shipped; you fill it). Access: `pipeline/vault.py`.
  Secret VALUES are never printed to chat/transcript.
- `sessions/` -- jsonl mirror of harness sessions (derived cache).
- `pipeline/` -- the machinery (see `docs/pipeline.md`).
- `browser/` -- pluggable CDP browser client (see
  `docs/browser.md`); profile is created empty, never commit it.

## Search discipline (cascade, no DB required first)

Before answering "don't know / not found":

1. `memory/` + `reports/` (grep/glob).
2. Your `holds/` and kit documents.
3. If needed -- read-only inheritance: grep/glob under
   `DEVIN_INHERITANCE`.
4. Declare "not found" only after checking the home layer.

Pull-recall over the derived index:
`python pipeline/devin_search.py "query"` (FTS5 + stem + optional
semantic layer; see `docs/pipeline.md`).

## Background jobs (pattern)

- A task >~5 min must write a status file (state/progress JSON).
- To wake on completion -- a background subagent polling the status
  file every ~5 min.
