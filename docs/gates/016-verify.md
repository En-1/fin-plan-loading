# Вердикт гейта — фича `016` «Мера «масса в чистоте» в регистре захвата (F8.4)»

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `a97a2c9`
base: `b137966`
предыдущий круг: нет — первый прогон
gate: `/speckit-verify` → субагент `verifier` (Opus), один прогон, без перезапусков
run: 2026-09-23, область — инкремент `b137966..a97a2c9`
вне предмета: нет
suite: `708 passed / 0 failed / 0 errors / 0 skipped` (11 deselected — маркер `slow`, не гейтит MR) —
команда `./.venv-ci/Scripts/python.exe -m pytest -q`; линт — `ruff check src tests migrations` →
`All checks passed!`; отдельно прогнан `pytest -q -k mass_fine` → `30 passed`.

### Ограничения утверждения

- Все проверки — на встраиваемой БД (SQLite): контейнеров/MS SQL в этой сессии нет. Не проверено
  машинно поведение `ADD COLUMN NULL` на MS SQL Enterprise (метаданная операция без блокировки и
  без перестроения уже сжатых F8.3 индексов), фактические типы `NUMERIC(18,3)`/`NUMERIC(28,3)` на
  целевой СУБД (проверена только компиляция DDL под `mssql.dialect()`) и поведение `downgrade`.
  Подтверждение — read-only приёмка после деплоя (`quickstart.md` → «Приёмка на бою»).
- Readiness-критерий мандата «существующие 185 091 строка и обе версии (`capture_id` 35/36) не
  тронуты, число строк до/после совпало» не закрыт в этой сессии — нет доступа к боевой БД.
  Эквивалент на фикстурных данных закрыт тестом (`test_upgrade_adds_three_nullable_columns_without_backfill`),
  боевое число — предмет приёмки после деплоя, а не этого гейта.
- `skip` — ноль; `deselected` (11) — тесты с маркером `slow`, то же условие, что действовало до этой
  фичи (`pyproject.toml`, `addopts = "-m 'not slow'"`), отдельная команда `pytest -m slow` не
  запускалась в рамках этого гейта.
- Согласование расширенного заголовка CSV с реальной выгрузкой ФинПлана — вне зоны видимости
  сервиса и вне того, что может подтвердить автоматическая проверка.

## must_fix

Пусто.

## deferred

- Прямой read-тест `GET /capture/batches/rows` с частично заполненной мерой на гранулярности
  `detail` (сегодня явный тест — только на `summary`; покрытие `detail` — структурное через
  `row_to_jsonable`/`COLUMNS_SUMMARY_EXTENDED` независимо от гранулярности, плюс golden-запись).
  Риск низкий (общий код для обеих гранулярностей), в `docs/backlog.md` как `should_fix`.
- Стилистическая заметка: `migrations/versions/0010_capture_mass_fine.py` строит SQL-текст
  f-строкой из имён таблиц/колонок модульной константы `_NEW_COLUMNS` (не из внешнего ввода —
  инъекции нет), но сам приём отличается от остальных мест кода, использующих `sa.text()` с
  параметрами. Косметика, не блокирует.

## Правки после `PASS`

- `src/app/routers/capture.py` (удалён приватный дубликат `_optional_decimal_str`) +
  `src/app/capture/queries.py:237` (`_decimal` → `decimal_to_str`, снят ведущий `_`, вызовы
  переименованы) — should-fix из `/speckit-review`, круг 1: две копии одной и той же строки
  сериализации `Decimal | None → str | None` сведены к одной. Доказуемо не меняет поведения (чистое
  переименование/удаление дублирующей функции, тело идентично) — самотест не изменён: `pytest -q` →
  **708 passed** (то же число, что и до правки), команда `./.venv-ci/Scripts/python.exe -m pytest -q`.

## Критерии приёмки из спеки

| Критерий (spec.md → Success Criteria) | Итог | Чем подтверждён |
|---|---|---|
| SC-001: приём с заполненной мерой, чексумма = сумма построчных значений | PASS | `test_capture_with_mass_fine_is_published_and_checksum_matches`; ручной пересчёт 2.001+3.002+4.003+6.005=15.011 сошёлся с golden |
| SC-002: payload без меры — регрессия, тот же сценарий, что до фичи | PASS | `test_legacy_payload_without_mass_fine_is_accepted_unchanged` + 3 golden легаси-пути не сузили состав |
| SC-003: сравнение чексумм при идемпотентном повторе учитывает новую меру симметрично | PASS | `test_idempotent_repeat_with_mismatched_mass_fine_is_a_conflict` (409), `test_idempotent_repeat_with_matching_absent_mass_fine_is_not_a_conflict` (200) |
| SC-004: удаление переносит чексумму в аудит (заполненная версия) | PASS | `test_deleted_version_with_mass_fine_transfers_its_checksum_to_the_audit` (5.000 = 4×1.250), `test_item_preserves_a_filled_mass_fine_checksum` (ретенция, 3.000 = 4×0.750) |
| SC-005: чтение отличает значение от `NULL` по каждой строке | PASS | `test_partially_filled_mass_fine_distinguishes_value_from_null` (zip строгий по всем 8 строкам, не только проверка наличия ключа) |
| SC-006: 185 091 строка и версии 35/36 не тронуты (боевой масштаб) | **не проверено этим гейтом** | эквивалент на фикстуре — `test_upgrade_adds_three_nullable_columns_without_backfill`; боевое число — приёмка после деплоя (см. «Ограничения утверждения») |
| SC-007: `upgrade → downgrade → upgrade` без ошибок и без потери строк | PASS | `test_capture_mass_fine_is_reversible`; downgrade-guard — `test_downgrade_refuses_to_silently_drop_filled_values` (3 параметра) + `test_downgrade_succeeds_when_all_three_columns_are_empty` |
| SC-008: число тестов одним числом, состав объяснён, skip назван | PASS | `docs/handoff/016-freeze.md`, `tasks.md` T044 — 708 = 681 + 27, везде одинаково |

Подтверждение чтением кода не считается подтверждением: каждая строка выше подкреплена
реально прогнанным тестом или ручным пересчётом, а не только прочтением реализации.

## Архив

*(пусто — первый круг)*
