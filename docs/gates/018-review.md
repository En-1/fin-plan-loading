# Вердикт гейта — ревью `018` <пустой `wh_type` у balances>

## Блок 1 - идентификация прогона

verdict: **PASS** (готово к MR)
commit: `552bb6d` — код/тесты/контракт/спека; docs-коммиты `93ef4d4` (заморозка), `c7d6d17` (verify PASS)
base: `a8f9e44f85d8d998d4b69e3ede5ba56b84f77728`
предыдущий гейт: verify — PASS (`docs/gates/018-verify.md`, c7d6d17)
gate: `/speckit-review` — свежий взгляд, без участия в разработке; глубокая сверка
расчётов НЕ дублируется (сделана verify на этом же коде 552bb6d)
run: 2026-11-14, диапазон — `a8f9e44..HEAD`
правки после предыдущего гейта: нет (дерево чистое, HEAD = c7d6d17)
suite: самотест после ревью — **788 passed / 0 failed / 0 errors / 11 deselected** — команда
`& .venv\Scripts\python.exe -m pytest -q`; линтер: `ruff check src tests` — All checks passed.
SKIP: 11 deselect — марки slow (test_capture_load_volume ×7, test_capture_purge_volume ×4),
исключены по умолчанию (`pyproject: addopts -m 'not slow'`); число совпало с заморозкой и verify.

### Ограничения подтверждения

- Ревью — свежий взгляд по diff; трасса REQ→код→проверка — на гейте verify
  (`docs/gates/018-verify.md`, PASS, тот же SHA кода), здесь не дублируется.
- SQLite не воспроизводит MS SQL: диалект-специфика (WITH CHECK, batch, N-префиксы)
  проверялась компиляцией DDL под `mssql.dialect()` и консистентностью с каноном 0009/0011;
  фактический прогон 0012 на `app_fin_plan_db` (MS SQL) — см. «что перепроверить человек».
- Один прогон, правок после PASS не производилось (число зелёных неизменно — 788/11).

## must_fix

Нет.

## deferred

Нет новых. Учтён существующий пункт бэклога (строка добавлена этим же инкрементом):
- **N1 (уже в `docs/backlog.md`)** — стагнация артефактов 017 (`data-model.md`, `quickstart.md`
  §4, `tasks.md`) против новой семантики `wh_type` после F17.1: описывают обязательность,
  снятую поправкой. Честно оформлено строкой в бэклог с планом синхронизации при следующем
  описании фичи — гейт принимает такое оформление, в инкремент не входит.

## Находки (группы)

### must-fix — пусто

### should-fix — пусто

### nit

- `migrations/versions/0012_capture_balances_wh_type.py:52-76` —
  `CHECK_CONDITION_PREVIOUS` воспроизводит текст 0011 с другой разбивкой строк исходника
  (0011: `... analytic_group_name IS NULL` / ` AND mass_fine_g ...`; 0012: `... analytic_group_code IS NULL` /
  ` AND analytic_group_name IS NULL AND mass_fine_g ...`). При конкатенации строки
  посимвольно идентичны — подтверждено тестом `test_downgrade_literal_is_verbatim_0011`
  (строгое равенство с `MIGRATION_0011.CHECK_CONDITION`) и независимой сверкой ревью.
  Действий не требует; при следующем копировании литерала удобнее брать блок целиком.
- `tests/unit/test_capture_payload.py:197` — перед `def test_balances_write_payload_matches_golden`
  отсутствует пустая строка-разделитель (E302-класс, но ruff конфигурацией не ловится —
 lint зелёный). Косметика на будущее.

## Таблица критериев (что проверено и как)

| Критерий | Итог | Основание |
|---|---|---|
| Баги/логика: валидатор (`csv_reader`) | PASS | `wh_type` перенесён из `REQUIRED_TEXT` в `NULLABLE_TEXT` (`src/app/capture/csv_reader.py:153,163`); `_parse_text:508-525` — порядок проверок корректен: пустая ячейка `NULLABLE` → NULL ДО проверки лимита, непустое значение → лимит ≤30 (`TEXT_LIMITS:145`), иначе прежний reject. Лимитный негатив СОХРАНЁН и усилен: `test_balances_wh_type_over_limit_is_rejected` параметризован на оба поля (раньше — только `wh_type_rest`) |
| Баги/логика: миграция 0012 — порядок шагов | PASS | `upgrade()` — только замена CHECK (расслабление: каждая строка, удовлетворявшая старому инварианту, удовлетворяет новому — WITH CHECK не может отказать на живых данных, guard в upgrade не нужен); `downgrade()` — `_assert_no_null_wh_type` ДО любых DDL (`0012:108-119`): отказ оставляет схему накатанной, точка решения — не полуоткат (принцип III, канон `_assert_no_balances_data` 0011) |
| Баги/логика: guard | PASS | Счётчик `grain='balances' AND wh_type IS NULL` → `RuntimeError`; тест `test_downgrade_refuses_when_null_wh_type_rows_exist` проверяет и отказ, и работоспособность схемы после отказа (вставка NULL-строки проходит — значит downgrade не начал DDL) |
| Баги/логика: WITH CHECK | PASS | MS SQL: `ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT` — валидирует и уже лежащие строки; тест `test_replacement_ddl_compiles_under_mssql_dialect` компилирует DDL для ОБЕИХ констант под `mssql.dialect()`. Замечание заморозки про граблю 10635 (ONLINE=ON после UPDATE с LOB) корректно снято: миграция без UPDATE и без перестройки индексов |
| Баги/логика: ветвление диалектов | PASS | Единственная точка решения `_is_mssql` (канон 0011); SQLite — batch-пересборка `drop_constraint`+`create_check_constraint` как в 0009/0011; условие через `sa.text()` — безопасное квотирование. Оба направления (up/down) идут через один `_replace_check` — механизмы не расходятся |
| Баги/логика: литералы CHECK | PASS | Тройная синхронизация подтверждена тестами и сверкой ревью: `models.CheckConstraint == 0012.CHECK_CONDITION` (посимвольно), `0012.CHECK_CONDITION_PREVIOUS == 0011.CHECK_CONDITION` (посимвольно), `0011.CHECK` минус `wh_type IS NOT NULL` == `0012.CHECK_CONDITION` (`test_check_literal_matches_models`, `test_downgrade_literal_is_verbatim_0011`); компиляция моделей под mssql-диалект (`test_models_check_compiles_under_mssql_dialect`); цепочка `down_revision == 0011.revision` (`test_0012_follows_0011`) |
| Баги/логика: прочие правила зерна | PASS | Негатив по ветке balances без `wh_type` — 6 параметризованных отказов (channel, group_code, mass_fine_g, series_ref, nomenclature_ref, detail-ref-filled); summary/detail — прежние условия инварианта не тронуты (`test_check_keeps_previous_rules_for_summary_and_detail`); up-down-up не теряет таблицы и строки (`test_migration_is_reversible`) |
| Безопасность/секреты | PASS | Секретов в diff нет; f-string в DDL — только модульные константы (имя constraint и литерал CHECK), данных пользователя нет; новых эндпоинтов и изменений auth нет; П5 не затрагивается |
| Принцип I (схема = контракт) | PASS | Контракт `capture-csv-format.md` поднят до **1.2.1** MINOR с строкой журнала: пустой `wh_type` → NULL по построению источника, непустое ≤30, прочее — 422; SemVer-классификация соответствует конституции (новый необязательный класс значений, потребители уведомляются) |
| Принцип III (write-safety) | PASS | Отказоустойчивость: отказ downgrade до DDL; идемпотентность/повторы не затронуты; `[Δ]` write-пейлоад прикрыт golden (`test_balances_write_payload_matches_golden`) — золотой файл дополнен 4-й строкой пустого `wh_type`, контрольные суммы внутренне согласованы (qty 4.000+5.000=9.000; mass 7.710+0.780=8.490) |
| Принцип V (схема только миграцией) | PASS | Изменение схемы — только `0012_capture_balances_wh_type.py`; приложение миграции не накатывает; `models.py` синхронен миграции |
| Канон AGENTS.md | PASS | Комментарии/докстринги ссылаются на ТЗ §12/§13, принцип III, граблю 10635 и F8.3 по месту; договорённость с владельцем (вариант А §13, симметрия `wh_type_rest`) отражена и в спеке (FR-002/FR-006/SC-002), и в контракте 1.2.1; остаток (стагнация артефактов 017) вынесен в бэклог, а не молча |
| Тесты не ослаблены | PASS | Две переквалификации негатива → позитива — контрактная правка §13, оформлены в спеке (SC-002) и в докстрингах тестов с причиной; лимитный негатив `wh_type` сохранён (параметризация расширила покрытие на оба поля); schema-негатив `wh_type=None` закономерно ушёл в позитив CHECK-инварианта (миграционный тест сохранил негатив «до 0012 отклонял, после — принимает»); золотой файл — контрактно-мотивированное дополнение, ожидания тестов (`_build_balances == golden`) не редактировались; суммарно 788 = 771 + 17 новых (16 миграционных + 1 publish), состав объяснён в заморозке и воспроизведён |

## Правки после PASS

Не производились. Самотест гейта дал то же число зелёных (788/11), что заморозка и verify;
lint чист. PASS действителен на SHA `c7d6d17`.

## Что перепроверить человек

1. Фактический прогон 0012 на `app_fin_plan_db` (MS SQL): `WITH CHECK ADD CONSTRAINT`
   на регистре ~511 тыс. строк — блокирующая операция по оценке заморозки; выполнять в
   техническое окно, следить за журналом транзакций.
2. Открытие MR оператором: инкремент `a8f9e44..HEAD` (на форке), сквош в upstream.
3. По бэклогу N1: при следующей фиче — синхронизация артефактов 017
   (`data-model.md`, `quickstart.md` §4, `tasks.md`) с семантикой F17.1.
