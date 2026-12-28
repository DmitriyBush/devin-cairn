# docs/secrets.md -- the vault

## What ships

- `pipeline/vault.py` -- pykeepass-based access (`get|list|add|update`)
- `secrets/` -- EMPTY by design. Create your own `devin.kdbx`:

```bash
# Option A: KeePassXC GUI -- new database -> save as secrets/devin.kdbx
# Option B: keepassxc-cli
keepassxc-cli db-create secrets/devin.kdbx   # prompts for master password
```

Then add entries (`vault.py add <title> <username>`, password via
stdin) or fill them in the GUI. Suggested groups: `api-keys`,
`oauth`, `infra`, `personal` -- your choice.

## Access rules (law 5)

- Secret VALUES never enter chat, transcripts, memory files,
  reports, or holds. `guard.py` blocks common leak patterns
  (bare `vault.py get` without capture, `.env`/`kdbx` reads).
- Legal use: capture into a variable
  `TOKEN=$(python pipeline/vault.py get <title>)` or redirect to a
  file the consumer reads.
- Every vault access is audit-logged to `secrets/audit.log`
  (action/target/result -- never the value).

## Env

- `DEVIN_KEYFILE` -- path to a keyfile if your kdbx uses one.
- `DEVIN_VAULT_PASSWORD` -- master password fallback; prefer
  keyfile or GUI-managed DB.
