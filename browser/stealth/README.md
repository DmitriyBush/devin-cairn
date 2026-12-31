# browser/stealth -- optional detection-compatibility layer

This is a **separate, optional module**. It is not part of the
core browser client and nothing in the kit requires it.

## What it is

A compatibility layer for sites that aggressively filter
automated browsers. It wraps standard techniques already public
in the ecosystem (`playwright-stealth`, human-like delays,
timing randomization) behind a simple level switch:

- level 0 -- off (default; trusted/normal sites)
- level 1 -- basic evasions
- level 2 -- medium (+ fingerprint tweaks)
- level 3 -- high (+ proxy rotation hooks, full emulation)

## Why it exists here

Our production agent browses the web on its owner's behalf.
Many legitimate sites reject plain automation, which blocks real
work (reading docs, checking statuses, filling forms the owner
asked for). This module exists so the agent can still do its job
on those sites -- it is a working tool we built for ourselves,
not a scraping framework and not a botnet.

## Honest limits

- It reduces *detection probability*, it does not grant access.
  Sites that require login still require login; CAPTCHAs and
  hard blocks remain the site's decision.
- Using it to violate a site's Terms of Service is the user's
  responsibility, same as with any dual-use tool.
- Prefer level 0/1. Higher levels are for sites that demonstrably
  need them (`stealth_check <domain>` suggests a level).

## Usage

```
python browser.py stealth          # auto-detect/apply
python browser.py stealth_check example.com
python browser.py stealth_test     # run detection self-test
```

Per-site defaults can live in `browser/sites/<domain>/map.json`
(git-ignored; create your own).

Deps: `playwright-stealth` (level >= 2 paths); core client works
without it.
