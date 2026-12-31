# secrets/_sanctions/ -- owner word, materialized

`guard.py` blocks ALL git/gh network writes (push, repo/pr/release
create+mutate, gh auth, PAT-in-argv) -- heritage of a real token
leak. The ONLY way through is a sanction file dropped here:

```
secrets/_sanctions/<op>_<label>.json
{"op": "git_push", "quote": "<owner's exact words>", "by": "<name>"}
```

Ops: `git_push` (push/send-pack), `gh_write` (gh mutations),
`git_network` (any git/gh write -- broad, use rarely).

Rules:

- Freshness: 7 days from file mtime, then ignored.
- Single-use: first matching write consumes it (renamed
  `.used.json`) and logs `sanction_used` to `guard_log.jsonl`.
- The `quote` field is the audit trail -- it must contain the
  owner's actual words authorizing THIS write. An agent creates
  the file only after an explicit owner instruction in the
  session; the file is the materialization of that word.
- Sanction JSON files are git-ignored -- they are runtime
  artifacts, never part of the repo.

If `guard.py` blocks a push and no sanction exists: STOP, tell
the owner what is needed, wait for their word. Do not work
around the gate.
