# Вердикт гейта — фича `019` «Регистр объявленных входов — спецификация и ядро (Ш6.1)»

> Канон — `standarts/templates/gate-verdict-template.md`. Круги дописываются сверху, прошлые
> сохраняются дословно. Незакоммиченный вердикт не существует.

## Круг 1 — АКТУАЛЬНЫЙ ВЕРДИКТ

verdict: **PASS**
commit: `ac0d176feddf584a3d0eb1c897ec51667551a495`
base: `a0b4c6379f5f6824e087542be44c1fb6b1da655b`
предыдущий круг: нет (первый прогон)
gate: `/speckit-verify` → субагент `verifier` (GLM-5.3 · medium; роль verifier исполнена
гейтом напрямую — субагент не спавнит субагентов), **один** прогон, без перезапусков
run: 2026-11-17, область — инкремент `a0b4c63..ac0d176` (коммиты `9994612`, `169243f` —
доки после кода, вне диапазона)
вне предмета: нет
suite: `828 passed / 0 failed / 0 errors / 0 skipped`, `11 deselected` — команда
`.venv\Scripts\python.exe -m pytest -q`; линт `ruff check src tests migrations` — чисто.
Состав: 788 базы + 40 новых (write 24 + migration 7 + read 7 + golden 2) — совпадает с
заморозкой `docs/handoff/019-freeze.md` дословно.

### Ограничения утверждения

- **MS SQL не прогонялся живьём** (докера нет — заявленное ограничение среды): обратимость
  и диалект закрыты up-down-up на SQLite + компиляцией DDL/CHECK под `mssql.dialect()`;
  первое применение миграции 0013 на MS SQL — на человеке при деплое.
- **deselected = slow** (не skip): `test_capture_load_volume` ×7, `test_capture_purge_volume`
  ×4 — объёмные прогоны, условие неизменно с базы; скипов в наборе нет.
- **Идемпотентность сличает строки+external_ref, но не `reverts_batch_id`** (`writer.py`
  `_resolve_existing`): повтор `client_ref` того же тела с иным `reverts_batch_id` даёт
  идемпотентный ответ, не конфликт. Безопасно (повтор отката — тот же откат), но при
  эволюции контракта помнить.
- **«Действующая = max(batch_id)»** (`queries.current_value`/`fetch_current`), а не
  `max(loaded_at)` из аналогии плана: для append-only с identity-PK порядок эквивалентен
  (докстринг обосновывает); это чтение FR-030, не его буква — человек подтверждает.

## must_fix

пусто

## deferred

пусто — находок, требующих переноса в бэклог, гейт не выдал.

## Правки после `PASS`

пусто

## Критерии приёмки из спеки

| Критерий | Итог | Чем подтверждён |
|---|---|---|
| SC-001: спека закрывает Р-1…Р-8 и три открытых вопроса; analyze чист | PASS | трасса REQ→FR→код ниже; `/speckit-analyze` 17.11 — 0 критических (заморозка) |
| SC-002: миграция обратима up-down-up; DDL/CHECK под mssql.dialect(); литералы совпадают | PASS | `test_migration_0013_declared_inputs.py` ×7: cycle, guard-отказ до DDL, компиляция, суждение литералов |
| SC-003: write-API транзакционен/идемпотентен/аудируем/409/422 по golden | PASS | `test_declared_inputs_write.py` ×24 (все негативы с «в регистре ноль записей») + golden ×2 + мутационное зондирование: old←new, stale без зерна, min↔max — каждая мутация ловится (заморозка, ГРАБЛИ/СДЕЛАНО п.5) |
| SC-004: read-API отдаёт версии/строки/current/аудит без второй переделки | PASS | `test_declared_inputs_read.py` ×7: формы, пагинация, NULL-семантика аудита, 404, 401 |
| SC-005: pytest зелёный с записанным числом; ruff чист | PASS | 828 passed / 11 deselected = заморозка дословно; ruff — All checks passed |

## Трасса REQ (сводка; полная таблица — в отчёте гейта, чат не хранит)

- **REQ-1** (схема) → `db/models.py` DeclaredInputBatch/Row/Audit + `migrations/versions/0013_declared_inputs.py`:
  Р-1 origin CHECK, Р-4 одна мера (итог не хранится), Р-5 абсолют NUMERIC(18,3) CHECK≥0,
  Р-8 request_period в UNIQUE, Р-3 обе ссылки только в строках → 7 миграционных тестов. **PASS**
- **REQ-2** (write-контракт) → `declared_inputs/writer.py` publish_declared: транзакция,
  идемпотентность client_ref (UNIQUE + гонка), 409 stale_basis (зерно/ось, succeeded),
  422-детерминизм → 24 write-теста + golden ×2. **PASS**
- **REQ-3** (аудит Р-7) → DeclaredInputAudit: кто/когда/old (сервер, NULL=первая)/external_ref/reverts
  → read-тесты аудита. **PASS**
- **REQ-4** (три вопроса ADR) → FR-030 без статуса, FR-031 откат новой правкой, FR-032 границы
  (диф аддитивен, main.py — только монтаж роутера) → тесты current/revert/analyze. **PASS**

## Что перепроверить человеку

1. Подтвердить чтение FR-030 «действующая = max(batch_id)» (см. Ограничения).
2. Поведение идемпотентности при отличном `reverts_batch_id` (см. Ограничения).
3. Первый прогон миграции 0013 на живом MS SQL — при деплое (докера нет).
4. Приёмка на бою — планирующий чат, не окно 019 (заморозка, ДАЛЬШЕ).

## Архив

нет — первый круг.
