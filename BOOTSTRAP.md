# BOOTSTRAP.md -- instruction sheet for the agent

> Human: clone this repo, open it as your Devin workspace, and
> paste the prompt below to your agent. The agent does the rest.

## Prompt to paste

```
You are bootstrapping "devin-cairn" -- a file-based memory overlay
for yourself. Read BOOTSTRAP.md in this repo and execute it fully.

Summary of what you will do:
1. Verify environment (python3, Devin hooks will fire from
   .devin/hooks.v1.json with cwd = this folder).
2. Fix .devin/config.json: replace <KIT_ROOT> with the absolute
   path of this folder.
3. Create memory/devin.db by running:
     python pipeline/sync_once.py
   (it mirrors sessions and builds the FTS index; missing sources
   are tolerated -- the db will just be small).
4. Create the secrets vault per docs/secrets.md -- produce an
   EMPTY devin.kdbx. Ask me which protection I want: master
   password only, password + keyfile, or keyfile only (options
   table in docs/secrets.md). I create the DB myself in
   KeePassXC, or you may create it with keepassxc-cli if
   available. Do NOT invent or store any real secret values,
   and NEVER ship or reuse a shared key -- each install gets its
   own credentials.
5. Create _versions/, _trash/ (TRASH_ROOT) if missing.
6. Run `python pipeline/guard.py selftest` and
   `python pipeline/guard.py status`; report results.
7. Append a line to memory/sessions.md and update carryover.md
   with the bootstrap verdict.
8. Report back: what works, what needs my input, what you
   recommend changing in plan.md.

Rules while bootstrapping: follow AGENTS.md laws -- no deletions,
snapshots before edits, no secrets in chat, write territory =
this folder + home dir.
```

## What the agent will NOT do without you

- Fill memory with real content (it seeds structure only).
- Choose your master password or create accounts.
- Enable the semantic embedding layer (needs your endpoint+key).
- Decide your laws beyond the template in `plan.md`.
