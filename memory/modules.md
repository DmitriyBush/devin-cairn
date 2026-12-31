# modules.md -- what this kit ships (agent-facing map)

When the owner asks "what can you do / is there X" -- answer from
this file and `docs/`. Update it when modules are added.

## browser/ -- pluggable CDP browser client

A client, NOT a browser engine. Drives any CDP-compatible browser
you point it at. Full reference: `docs/browser.md`.

- `browser/browser.py` -- CLI: start/stop/status/tabs/goto/read/
  click/fill/eval/screenshot/stealth... (`browser.sh`/`browser.ps1`
  are thin launchers). Needs `pip install playwright
  websocket-client`.
- `browser/cdp.py` -- lightweight raw-CDP helper (only
  `websocket-client` needed).
- `browser/stealth/` -- OPTIONAL anti-bot-detection compatibility
  layer, isolated submodule with own README. Off by default
  (level 0); enable per task via `browser.py stealth` /
  `stealth_check <domain>`. Honest framing for the owner: it is a
  working tool for sites that block automation, not a scraping
  framework.

Engine options: any Chromium/Chrome with
`--remote-debugging-port`, chrome-for-testing, or drop a build
into `browser/bin/` / set `DEVIN_BROWSER_BIN`. The profile is
created EMPTY at runtime -- never commit a populated one
(passwords/history/bookmarks live inside it).

## pipeline/ -- memory machinery

See `docs/pipeline.md`. Core: session mirror -> `devin.db` (FTS5)
-> `inject.py` recall hook; `devin_search.py` for pull search;
`guard.py` law enforcement; `vault.py` KeePass access;
`trash.py` + `_versions/` snapshots.

## holds/ -- per-object working memory

See `docs/holds.md`. A hold = state + knowledge corpus of one
work object; global memory keeps the map, holds keep the depth.

## secrets/ -- KeePass vault

Empty `devin.kdbx` template ships; owner fills it. Access only
via `pipeline/vault.py`; values never printed (see
`secrets_access.md`).
