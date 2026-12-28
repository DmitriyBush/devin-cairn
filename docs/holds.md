# docs/holds.md -- working memory of objects ("holds")

A **hold** is the unit of working memory for a non-trivial work
object: a project, a recurring task class, an investigation. It
keeps state on disk so any session (or heir) can resume cold.

## When to create one

- The work will span sessions, or
- it has its own decisions/questions/history worth preserving, or
- the owner says "this is a project".

Trivial single-session tasks do NOT need a hold.

## Structure

```
holds/<name>/
  PROJECT.md        -- the hold itself (required)
  ...               -- notes, drafts, data specific to the object
```

`holds/INDEX.md` -- one row per hold: name, status
(active/paused/done), next phase. Update at act end.

## PROJECT.md template

```markdown
# Hold: <name> -- <one-line goal>

Status: ACTIVE|PAUSED|DONE   Created: <date>

## Goal
<what this object is and why it exists>

## State
<where things stand; files that matter>

## Decisions
<owner decisions, dated -- consensus record>

## Open steps
<numbered, concrete>

## Links
<related holds, memory files, external refs>
```

## Rules

- A hold is WORKING memory, not archive: when done, mark DONE and
  leave it -- history is valuable, deletion is not (law 2 anyway).
- Secrets never go into holds (law 5).
- The hold survives the agent: write it for a stranger.
