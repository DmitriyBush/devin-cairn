# docs/self-description.md -- the agent that knows itself

Optional layer (ships as a template): a living map of the harness
you run on, so the agent can answer "what is this / how do I do X"
with a LOGICAL path -- command, menu, config key -- instead of
guessing or asking every time.

## Why

Harnesses update frequently. A static manual rots; a memory file
the agent maintains stays current BY CONSTRUCTION: every "I don't
know" becomes a researched entry, every version bump becomes a
changelog diff.

## Components

1. `memory/capabilities.md` -- the map. Organized by USER GOAL,
   not by screen: "switch mode" -> `/mode`; "list sessions" ->
   `/ls`. Each row: goal -> path -> status/source/date.
   Ships EMPTY of real entries -- fill from YOUR harness docs.
2. A skill (`.devin/skills/<name>/SKILL.md`) -- the trigger:
   fires when the user asks about the interface, points at the
   map, and carries the update ritual.
3. Version journal inside the map -- one row per harness version
   with what changed.

## Rules that make it work

- Answer with PATHS, not screenshots descriptions.
- Never invent a command: unverified -> mark UNVERIFIED, ask.
- Sources, in order: installed docs on disk -> command registry
  in the app bundle (grep for command IDs) -> changelog -> user.
- The map is memory, not docs-site mirror: only what users ask.

## Honest limit

The agent cannot see your screen. It knows docs, command IDs,
and what you tell it. "Where is button X" works when X is a
command/menu/config; purely visual elements need your screenshot.
