# secrets_access.md -- how the vault is used (NO VALUES)

## Tool

`python pipeline/vault.py get <entry_title>` -- prints the password
of a KeePass entry. `list` shows titles only. `add`/`update` take
the secret via stdin (never argv).

## Rules

1. Values NEVER go to chat, transcripts, memory, holds, reports.
2. Legal capture forms:
   - `TOKEN=$(python pipeline/vault.py get <title>)` -- variable
   - `python pipeline/vault.py get <title> > /path/to/file` -- file
3. For `.env` files: read masked -- names only
   (`grep -o "^[A-Z_]*=" .env`), never `cat .env`.
4. `guard.py` blocks the obvious leak shapes; this file is the
   policy behind it.
5. Audit: every access appends to `secrets/audit.log`
   (action/target/result/pid -- never the value).

## Setup

See `docs/secrets.md`. DB: `secrets/devin.kdbx` (you create it;
empty by design in this repo).
