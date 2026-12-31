# docs/secrets.md -- the vault

## What ships

- `pipeline/vault.py` -- pykeepass-based access (`get|list|add|update`)
- `secrets/` -- EMPTY by design. **Neither the database nor any
  key ships.** The installing agent creates `devin.kdbx` with YOU
  and offers the protection choice:

| Option | How |
|---|---|
| Master password only | `keepassxc-cli db-create secrets/devin.kdbx` (prompts) or KeePassXC GUI |
| Password + keyfile | create DB, then `keepassxc-cli db-create` won't add a keyfile -- use GUI: Database -> Security -> add key file, or generate one and store it OUTSIDE the repo (e.g. password manager / USB) |
| Keyfile only | same GUI path; set `DEVIN_KEYFILE=/path/to/keyfile` |

> **Do not reuse a shared key.** If everyone installs the same
> keyfile/password, one leak compromises every install. The whole
> point of shipping an empty vault is that each deployment gets
> its own credentials.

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
