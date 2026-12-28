# background_jobs.md -- long tasks without losing the thread

Devin has no timer hook; wake-ups are done with a watcher pattern.

## Rule

Any task expected to run >~5 minutes MUST write a status file:

```json
// scratch/<job>/status.json
{"state": "running|done|failed", "progress": "...", "ts": ...}
```

## Wake-up pattern

Launch a background subagent whose only job is to poll the status
file every ~5 minutes and finish when `state` is `done|failed`.
Its completion notification wakes the main session. Template prompt:

> Poll <status-file> every ~5 min. When state is done/failed,
> report the contents and stop. Do not do anything else.

## Why

A crashed/killed session loses in-context timers but NOT disk
state -- the status file + checkpoint (`pipeline/checkpoint.py`)
are the recovery path (see plan.md law 9).
