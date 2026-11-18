# Вердикт гейта — фича `021` «пиннинг-доп ретенции от declared_input + `balances_limit`»

> Канон — `templates/gate-verdict-template.md`. Круги дописываются сверху, прошлые сохраняются
> дословно. Незакоммиченный вердикт не существует.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `c7eba63` (код; вердикт привязан к своему коммиту ниже, в «Правки после PASS» — пусто)
base: `a0aceaf`
предыдущий круг: нет — круг 1
gate: `/speckit-verify` → субагент verifier (`glm-5.3`), **один** прогон, без перезапусков
run: 2026-11-18, область — инкремент `a0aceaf..c7eba63` (HEAD на момент прогона `754459e` —
заморозка, в диф не входит)
вне предмета: `5c68d71` `docs(task-spec): бриф 021 Ш6.2 …` — бриф-коммит в диапазоне; попадание
брифа в инкремент предписано самим брифом («В инкремент попадёт сам бриф — это нормально»)
suite: **871 passed / 0 failed / 0 errors / 0 skipped**, 11 deselected — команда
`.venv\Scripts\python.exe -m pytest -q -m "not slow"`;
линт: `.venv\Scripts\python.exe -m ruff check src tests migrations` → All checks passed (`ruff 0.7.1`,
пин CI)

Число совпало с заморозкой 021 (871/0/11) и составом: 860 базы (заморозка 020, поле ТЕСТЫ) + 11
новых = 871. Состав новых поимённо сверен и прогнан точечно (14/14, см. трассу): 2 retention + 2
delete + 7 миграция 0014. Deselect — маркер slow, состав неизменен с 019/020
(test_capture_load_volume ×7, test_capture_purge_volume ×4). Skip: нет.

### Ограничения утверждения

- **SQLite ≠ MS SQL** (бриф, «Ограничения»): миграция 0014 и тип колонки проверены на SQLite;
  MS SQL-тип — компиляцией `sa.Integer` под `mssql.dialect()` (тест). Боевое поведение 0014 —
  деплой + приёмка (в брифе), не этот гейт.
- **Живых строк declared_input на контуре нет до Э2** (бриф, «Приёмка на бою»): пиннинг от регистра
  подтверждён тестами на тестовой схеме, контурная проверка придёт с Э2.
- Точечно, не полным прогоном: 14 поимённых тестов (7 миграции + 2 retention + 2 delete + 2 audit +
  1 migration_0005) и 2 мутационные пробы (ниже); полный прогон один.
- Мутационные пробы проводились правкой с немедленным откатом `git checkout --` — после каждой
  пробы дерево чисто, файлы тождественны `c7eba63` (проверено `git status`); инкремент не изменён.

## must_fix

пусто.

## deferred

1. **Пути доступа к `capture_id` у источников пиннинга** (should_fix): запрос
   `retention.pinned_references` фильтрует `declared_input_row.capture_id IN (…)`
   (`src/app/capture/retention.py:235`) и `load_batch.capture_id IN (…)` (`:227`), но индекса на
   `declared_input_row.capture_id` нет (индексы модели — `src/db/models.py:1013-1022`, оба по
   полному ключу/`batch_id`), как и на `load_batch.capture_id` (симметричный долг F8.1). Сегодня не
   блокирует: регистр до Э2 пуст, запросов на прогон константное число (3 гранулярности ретенции +
   delete), объём человеческий. По мере роста append-only регистра — скан за прогон. Перенос:
   `docs/backlog.md` (запись делает планирующий чат; индекс = миграция = отдельное окно).
2. **Смешанный кортеж `pinned_refs` может нести одно число дважды** (nit): id загрузки плана и id
   версии правки — независимые identity-счётчики разных таблиц, числовое совпадение дало бы дубль
   в кортеже (`len()` в отчёте/журнале +1, 409 напечатал бы id дважды). Следствие принятого
   решения ОВ1 «без различения источников»; косметика, вероятностно ничтожна. Действие — в точке
   появления поля «источник» (там же, где ОВ1 его предусмотрел); сейчас не чинится.

## Правки после `PASS`

пусто.

## Трассировка REQ → код → проверка

| Требование | Код (путь:строка) | Проверка (имя, файл) | Подтверждение |
|---|---|---|---|
| REQ-1: `pinned_references` учитывает `capture_id` строк `declared_input_row`, DISTINCT, без фильтра статусов | `src/app/capture/retention.py:186-242` (запрос declared `:234-239`: `capture_id, batch_id`, `.distinct()`, `IN`, без фильтров); закрепитель = `declared_input_batch.id` | `test_declared_input_pins_version_beyond_limit` (`tests/test_capture_retention.py:181`): переживает ретенцию за лимитом 60, skip_reason=pinned, pinned_refs=1, ссылка в отчёте; `test_declared_input_pinned_version_cannot_be_deleted` (`tests/test_capture_purge_delete.py:140`): 409, `detail.load_batch_ids == batch_ids`, прогонов 0, реестр нетронут | **Мутант**: источник declared отключён (тела обоих запросов убраны) → все 3 теста (retention ×2 + delete) FAILED; откат, дерево чисто. Статус-фильтра в коде нет (`:234-239`), фильтра `current` нет — договорённости 1/2 соблюдены |
| REQ-2: историческая (superseded) строка тоже закрепляет свой слепок | тот же код — фильтра «действующая» нет (`retention.py:234-239`); хелпер `pin_by_declared_input` (`tests/fixtures_capture.py:401`) строит независимые партии правок | `test_superseded_declared_input_still_pins_its_snapshot` (`tests/test_capture_retention.py:209`): две правки одного ключа от разных слепков — закреплены ОБА, versions_skipped=2 | убит тем же мутантом (FAILED); регресс на договорённость 2 есть |
| REQ-3: `capture_purge_run.balances_limit` nullable, `_open_run` пишет из `plan.balances_limit`; `delete_version` — NULL; старые прогоны не тронуты | модель `src/db/models.py:811` (`Integer, nullable=True`); запись `src/app/capture/purge.py:131`; `PurgePlan.balances_limit` default `None` (`src/app/capture/models.py:353`) + `plan_version_deletion` без лимитов (`retention.py:365-407`) → NULL; роутер/PurgeOutcome не тронуты (в дифе отсутствуют) | `test_run_records_applied_rule_by_value` (`tests/test_capture_purge_audit.py:96`, +balances_limit=4); `test_run_with_nothing_to_delete_is_still_recorded` (`:67`, дефолт 6 из настроек); `test_delete_version_run_carries_null_limits` (`tests/test_capture_purge_delete.py:168`, все три лимита NULL) | **Мутант**: `balances_limit=None` в `_open_run` → оба audit-теста FAILED; откат, дерево чисто. Бэкфилла нет — миграция/NULL покрыты REQ-4 |
| REQ-4: миграция 0014 ADD COLUMN nullable, обратимая, guard, литералы↔модель | `migrations/versions/0014_capture_purge_run_balances_limit.py`: upgrade `:72-73`, downgrade `:76-78` (guard `:51-68` ДО DDL), литералы `TABLE_NAME`/`COLUMN_NAME` `:46-47` | `tests/test_migration_0014_purge_run_balances_limit.py` — 7: follows_0013; upgrade_adds_nullable_int_column; upgrade_keeps_existing_runs_filling_null (NULL ≠ 0, бэкфилла нет); upgrade_downgrade_upgrade_cycle; downgrade_refuses_before_ddl_when_rule_was_applied (RuntimeError, колонка+значение живы); downgrade_drops_column_when_no_rule_recorded; column_literals_match_the_models (nullable/тип + компиляция INTEGER под `mssql.dialect()`) | реальный alembic-прогон на временной БД в каждом тесте (замер, не чтение); 7/7 зелёные в полном прогоне и точечном (14/14). Сверка журнала с моделями (test_migration_0005) расширена исключением `balances_limit` по канону `added_after_0004` — дисциплина исключений, не выключение |

**Критерии готовности брифа** («Как понять, что задача готова»):

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| Самотест зелёный, число = 860 + новые поимённо, skip назван, deselect slow неизменен | PASS | прогон 871/0/0/0, 11 deselected (состав 019/020); новые 11 поимённо в заморозке и в трассе выше |
| `ruff check src tests` чист | PASS | All checks passed (0.7.1, пин CI); проверен и `migrations` |
| (А) интеграционный: пиннинг за лимитом + 409 по существующей цепочке | PASS | два теста выше; мутант убит; 409 — единая цепочка `execute_plan` (`purge.py:292-302`), второй реализации нет |
| (А) регресс: пиннится НЕ-действующая строка | PASS | `test_superseded_declared_input_still_pins_its_snapshot`; мутант убит |
| (Б) миграция 0014 + расширение audit-теста | PASS | 7 миграционных тестов; `test_run_records_applied_rule_by_value` (+balances_limit=4) мутантом убит; `delete_version` NULL — отдельный тест |
| Golden честно не тронут | PASS | `tests/golden/capture_purge_plan.json` вне дифа; `pinned_refs` в эталоне со времён F8.2 (проверено); `plan_for_grain` не менялся; golden-тест зелёный в полном прогоне |
| Заморозка финализирована | PASS | `docs/handoff/021-freeze.md`: БАЗА a0aceaf, SHA c7eba63, ТЕСТЫ, СОСТАВ ЧИСЛА, решения ОВ1/ОВ2 |

**Роутер/конфиг/golden не тронуты** — подтверждено дифом: в `a0aceaf..c7eba63` из кода только
`src/app/capture/{retention,models,purge}.py`, `src/db/models.py`, миграция 0014 и тесты;
`src/app/routers/capture.py`, `src/app/config.py`, `tests/golden/*`, `web/` отсутствуют.

## Отступление (текст 409) — проверка гейтом

Заморозка декларирует: сообщение 409 уточнено («…загрузки плана и/или версии регистра входов №…»
вместо «…загрузки плана №…»), при этом структура ответа и код не изменены. Проверено:

- `CapturePinnedError.as_detail` (`src/app/capture/models.py:274-280`) — тот же набор полей
  `error/message/capture_id/load_batch_ids`; менялось только содержимое `message`
  (`purge.py:296-302`). HTTP-код 409 тот же; роутер не тронут (в дифе отсутствует).
- Обе ветки источников покрыты: `test_pinned_version_cannot_be_deleted`
  (`tests/test_capture_purge_delete.py:115`, источник `load_batch`) и
  `test_declared_input_pinned_version_cannot_be_deleted` (`:140`, источник declared).
- Оценка против договорённости 3 («конвейер переиспользуется без изменений»): текст сообщения —
  часть 409-цепочки, т.е. формально элемент «без изменений» задет. Отступление осознанное,
  записано в заморозке с мотивом (буквальный старый текст для нового источника был бы фактически
  ЛОЖНЫМ: id партий правки не найти в `load_batch`), ОВ1 брифа прямо допускает формулировку про
  версии регистра входов. **Гейт считает отступление корректным**: правка предотвращает ложный
  текст, машинный контракт не изменился, покрыта тестами обеих веток. Не must_fix, не should_fix.

## Замечания гейта по REQ-1 как SQL (запрошено брифом задачи)

- **N+1 нет**: `pinned_references` делает ровно 2 запроса на вызов (load_batch + declared) при
  любом числе версий; вызывается один раз на `_with_pinning` (`retention.py:245`), т.е. 3 раза за
  прогон ретенции (по гранулярности) + 1 на явное удаление — константа, не зависит от объёма.
- **DISTINCT корректен**: уникальность пар `(capture_id, batch_id)` даёт «закрепитель = версия
  правки» без повторов; колонки входят в PK-путь (`batch_id` — PK-часть), сортировка
  детерминирована.
- **Семантика «любая строка, без фильтра current»** — в коде именно так: единственные условия —
  `capture_id IN (…)`; фильтров статуса/действующей версии нет (`retention.py:234-239`).
- **Деградация на больших объёмах**: единственное слабое место — отсутствие индекса на
  `capture_id` обеих таблиц-источников (см. deferred 1); до Э2 регистр пуст, риска нет.

## Архив

нет — круг 1.
