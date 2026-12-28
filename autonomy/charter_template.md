# active_charter.md — шаблон автономной смены Devin

Скопировать в `active_charter.md` и заполнить. Пока `status` не `approved`
и `approved_by` не `owner` — это draft, автономия не разрешена.

```yaml
status: draft            # draft | approved | active | closed | expired
approved_by:            # owner + date, например: owner 2026-12-03
approved_at:
objective:              # одна проверяемая цель смены
duration_hint:          # например: до 4h или до checkpoint N
scope:
  paths:                # точные пути/маски, например: <kit>\holds\benchmarks
  disks:                # T0/T1/T2/T3 по autonomy_policy
allowed:
  - read
  - write <kit>\...
  - exec python <kit>\pipeline\...
forbidden:
  - secrets output
  - heritage writes
  - publish/payment/git push
  - outside-territory writes
  - system disk writes
checkpoint:
  cadence:              # before/after phase, every N tool calls, >5min jobs
  location:             # holds\<object>\CHECKPOINT.md или autonomy\last_checkpoint.md
stop_when:
  - charter exhausted
  - yellow/red action needed
  - context ~60%
  - external side effect not pre-authorized
budget:
  max_minutes:
  max_external_calls:
notes:                  # ссылки на holds/plan/carryover, особые условия
```

## Минимальный draft для benchmarks Фаза 0 (пример, не active)

```yaml
status: draft
approved_by:
approved_at:
objective: Подготовить черновик протокола «задача→датасет→метрики→бейзлайны→критерий успеха» для holds\benchmarks по PROJECT.md
scope:
  paths: [<kit>\holds\benchmarks, <kit>\memory, <kit>\reports]
  disks: [T0]
allowed: [read, write <kit>, exec python <kit>\pipeline]
forbidden: [publish, payment, git push, secrets output, heritage writes, outside-territory writes]
checkpoint: {cadence: after each section, location: holds\benchmarks\CHECKPOINT.md}
stop_when: [needs owner decision, external download not listed, context ~60%]
budget: {max_minutes: 120, max_external_calls: 0}
notes: Только черновик протокола; ALMRRC/TSPLIB/VRP — следующие charters после ревью.
```
