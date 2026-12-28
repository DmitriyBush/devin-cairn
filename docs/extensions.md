# docs/extensions.md -- extension points (not included in v0.1.0)

The kit ships the memory/gates core only. These integrations are
left as documented extension points -- wire them to YOUR
environment. Our production versions of several of these are
intentionally excluded (they were built for a specific multi-agent
setup).

## Browser

Our build used a CDP-driven browser fork for scraping/extraction.
Alternatives: Playwright, your own CDP endpoint, or nothing.
Pattern that worked: scripts take a `Browser` client object and
emit markdown dumps; keep them OUT of the core repo if they carry
environment-specific auth.

## Mail / notifications

We used Resend Inboxes + Cloudflare Email Routing + webhook
listeners for agent mail. Any equivalent works; keep credentials
in the vault, listeners as optional scripts.

## LLM access for bulk jobs

We routed bulk LLM calls through an OpenAI-compatible endpoint
with keys in the vault. `llm_river.py`-style wrapper is trivial
to re-create; do not ship keys.

## Multi-agent communication

Our production system had a relay protocol between named agents
(state files + watchers + a message bus). Deliberately NOT in
v0.1.0: it was coupled to our agent roster. The transferable
PATTERN: agents hand work via holds + carryover + status files on
disk rather than APIs. If you need real multi-agent messaging,
design it for your roster -- consider it a future `multi-agent/`
module.

## Inheritance search

If you have a read-only archive of a predecessor agent, set
`DEVIN_INHERITANCE` and guard/search will respect it. A
`wind_search.py`-style FTS bridge over the archive is a
straightforward add.
