# Вердикт гейта — фича `015` «Гигиена схемы регистра захвата (F8.3)»

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `3e3a2bd`
base: `16c2902`
предыдущий круг: нет (первый прогон)
gate: `/speckit-verify` → субагент `verifier` (Sonnet 5, Medium), **один** прогон, без перезапусков
run: 2026-09-18, область — инкремент `16c2902..3e3a2bd`
вне предмета: строки нет — все коммиты диапазона (`8e31b2c` SDD-артефакты, `3e3a2bd` реализация)
по предмету фичи
suite: `677 passed / 0 failed / 0 errors / 11 deselected` — команда `pytest -q`; линт —
`ruff check src tests migrations`, 0 замечаний

### Ограничения утверждения

- **Фактическое `data_compression = PAGE` на боевой БД не проверено** — SQLite (тестовый контур)
  не воспроизводит сжатие индексов вовсе. Проверка компиляцией DDL под `mssql.dialect()` подтверждает
  ТЕКСТ команды, не её исполнение. Живая проверка — read-only каналом `mssql` планирующим контуром
  после деплоя (`specs/015-gigiena-shemy-zahvata/quickstart.md`, п. 1).
- **`CHECK WITH CHECK`-валидация на существующих данных MS SQL не проверена исполнением** — на SQLite
  эквивалент даёт пересборка таблицы в `batch_alter_table`, что не то же самое, что `ALTER TABLE …
  WITH CHECK ADD CONSTRAINT` на непустой MS SQL таблице. Ветка `if _is_mssql(bind):` в
  `migrations/versions/0009_capture_hygiene.py` не исполнена НИ ОДНИМ автотестом — проверена только
  ручной компиляцией DDL субагентом-верификатором (текст корректен), не прогоном.
- **`skip`**: 11 тестов маркера `slow` (`tests/test_capture_purge_volume.py`,
  `tests/test_capture_load_volume.py`) — не гейтят обычный прогон (`addopts = -m 'not slow'`),
  отдельная команда `pytest -m slow`. То же условие, что действовало до этой фичи, фича его не меняла.
- Что проверялось точечно: транзакционные границы бэкфилла на боевом MS SQL (порционные `UPDATE`
  внутри одной alembic-транзакции — см. `deferred`, находка №4) — оценка верификатора аналитическая
  (чтение `migrations/env.py`), не измерение на реальной СУБД.

## must_fix

Пусто.

## deferred

Все — `should_fix`, перенесены в [docs/backlog.md](../backlog.md) («F8.3 — доводка после PASS»),
чинить в этом окне запрещено (обнулило бы `PASS`):

1. MS SQL-ветка миграции (`op.alter_column`/`drop_constraint`/`create_foreign_key`/raw `WITH CHECK`
   в `migrations/versions/0009_capture_hygiene.py:186-198`) не исполняется ни одним автотестом —
   проверена только компиляцией DDL, не прогоном. Согласуется с Assumptions спеки («проверка на
   целевой СУБД — после развёртывания»), но первое реальное исполнение этой ветки — деплой.
2. Совпадение текста `CHECK`-условия между `migrations/versions/0009_capture_hygiene.py:65-70` и
   `src/db/models.py:728-734` не закреплено автотестом — два независимых литерала могут разойтись
   молча при следующей правке одного из них.
3. `tests/test_migration_0009_capture_hygiene.py::test_backfill_does_not_touch_other_columns`
   сверяет 6 колонок из ~19, тогда как FR-012/SC-003 требуют «все колонки, кроме нового признака».
4. Порционный `UPDATE` бэкфилла (`migrations/versions/0009_capture_hygiene.py::_backfill_grain`)
   разбивает операторы, но не транзакцию — `migrations/env.py` оборачивает весь `upgrade()` в одну
   транзакцию alembic, поэтому на боевых 185 091+ строках накопленные блокировки не коммитятся до
   конца миграции. Требованию FR-013 (локальный ключ порции) это не противоречит и spec.md этого не
   требовала явно, но риск для окна деплоя реальный — решение (принять как окно обслуживания или
   перейти на подтверждённые коммиты) остаётся за владельцем.

## Правки после `PASS`

Пусто.

## Критерии приёмки из спеки

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| SC-001 `data_compression = PAGE` у 100% индексов | PASS (конструкция) | `tests/test_migration_0009_capture_hygiene.py::test_compression_step_compiles_to_page_with_online_for_both_tables` — компиляция DDL. Живое состояние — post-deploy, вне периметра (см. ограничения) |
| SC-002 обе неверные комбинации гранулярности отклоняются | PASS | `tests/test_capture_schema.py::test_summary_row_with_filled_reference_is_rejected` / `test_detail_row_with_empty_reference_is_rejected` — верификатор воспроизвёл вручную, подтвердил, что падает именно `ck_capture_row_grain_matches_references`, а не побочный констрейнт |
| SC-003 штатный приём не сужен | PASS | `test_well_formed_rows_of_both_grains_are_accepted`; интеграционно — `tests/test_capture_load.py` и golden-master (`tests/unit/test_capture_payload.py`) остаются зелёными только благодаря тому, что `writer.py` теперь пишет `grain` |
| SC-004 бэкфилл: число строк совпало, признак заполнен у всех | PASS | `test_backfill_fills_grain_for_every_existing_row` + ручной пересчёт верификатора (6503 ожидалось/получено на каждом шаге порционирования) |
| SC-005 `upgrade → downgrade → upgrade` обратим, без потери строк | PASS | `test_capture_hygiene_is_reversible` — 6503 строки на входе и после каждого из трёх переходов |
| SC-006 число тестов — одно число, состав объяснён | PASS | 677 = 661 база + 16 новых (4 в `test_capture_schema.py` + 12 в `test_migration_0009_capture_hygiene.py`), совпадает в `tasks.md`, `docs/handoff/015-freeze.md` и независимом прогоне верификатора |

Подтверждение чтением кода не считается подтверждением: каждый критерий выше закрыт прогоном теста
или ручным пересчётом верификатора, а не только чтением исходников.

## Архив

Первый прогон — архивировать нечего.
