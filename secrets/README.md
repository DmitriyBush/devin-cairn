# secrets/ -- YOUR vault lives here

This directory is intentionally EMPTY in the repository.

- `devin.kdbx` -- create your own KeePass database (see
  `docs/secrets.md`). Never commit a populated one: `.gitignore`
  excludes `*.kdbx`, `*.keyfile`, `audit.log`.
- `audit.log` -- append-only access log written by `vault.py`.

Rules: values never enter chat/memory/reports (law 5,
`memory/secrets_access.md`).
