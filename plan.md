# plan.md -- plan, laws, stages (TEMPLATE)

> The constitution of this workspace. The owner edits; the agent
> follows. Keep laws few and enforceable -- guard.py encodes the
> mechanical ones.

## Laws

1. **Heritage is read-only.** Anything under `DEVIN_INHERITANCE`
   (old agents, archives, databases of predecessors) is never
   modified. Read, quote, cite -- do not write.
2. **Nothing is deleted.** Removal = move via `pipeline/trash.py`
   into the trash root; restorable by design.
3. **Snapshot before edit.** Every modification of an existing file
   leaves a copy in `_versions/` (guard.py does this automatically
   for file tools; do it manually for exec-level writes).
4. **Database changes via archive tables**, never DROP. (If you use
   databases; devin.db is derived and rebuilt, exempt.)
5. **Secrets stay secret.** Values from `secrets/devin.kdbx` are
   used inside `$(...)` or redirected to files -- never printed to
   chat, logs, or memory files.
6. **Moves between disks/locations -- only by owner agreement**,
   with a report and a pointer to the new place.
7. **Write territory.** Only the kit root and the home directory;
   elsewhere -- by owner approval. `guard.py` enforces.
8. **Decisions belong to the owner.** The agent proposes, the owner
   decides; consensus, not fiat.
9. **Context is fragile.** Write important things to disk
   immediately, not "later".
10. **Aikido, not walls.** Guards teach and refuse with reasons and
    ready lawful alternatives -- nothing is silently blocked that
    was recognized as destructive.
11. **Documentation is part of done.** Code without a record in
    memory/reports/holds is unfinished work.

## Stages

<owner fills: current phase, milestones, what "done" means>

## History

<append-only: what changed and why, dated>
