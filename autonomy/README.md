# autonomy\ — режим автономных смен Devin

Это операционная папка автономии. Канон-политика и восстановление — в `memory\`:

- `memory\autonomy_policy.md` — устав, территории, ярусы, charter, checkpoint.
- `memory\autonomy_recovery.md` — runbook после краха/питания.
- `memory\autonomy_needs.md` — бэклог развития/безопасного расширения.

## Жизненный цикл charter

1. `charter_template.md` → копия в `active_charter.md`.
2. Заполнить objective/scope/allowed/forbidden/checkpoint/stop_when/budget.
3. owner ставит `status: approved`, `approved_by: owner`, дату.
4. Агент работает только внутри charter; на границе — `CHECKPOINT.md` + стоп.
5. В конце — `status: closed`, итог в hold/carryover, обновить `autonomy_needs.md`.

Если `active_charter.md` отсутствует или не `approved` — автономии нет:
`harness-ops`/Devin только советуют и готовят draft.

## Файлы

- `README.md` — этот файл.
- `charter_template.md` — шаблон смены.
- `active_charter.md` — создаётся только утверждённой сменой; не коммитить
  секреты и не хранить здесь токены.
- `last_checkpoint.md` — опционально: последний глобальный checkpoint, если у
  hold нет своего.
