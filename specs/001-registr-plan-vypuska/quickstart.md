# Quickstart — контракт регистра «План выпуска» (F1)

**Feature**: 001-registr-plan-vypuska | **Date**: 2026-07-29

Навигатор по проектному документу F1 и что из него берёт каждая последующая фича. **F1 — дизайн-only:
кода и DDL нет.**

## Артефакты

| Файл | Что внутри |
|---|---|
| [spec.md](spec.md) | Требования (FR-001…FR-016), сценарии, критерии приёмки, Clarifications |
| [plan.md](plan.md) | Технический контекст, Constitution Check, структура, целевые пути F2+ |
| [research.md](research.md) | Трасса измерение→источник, решения reuse-first (Decision 1–9) |
| [data-model.md](data-model.md) | Схема регистра + справочники + `load_batch` (проект, не DDL) |
| [contracts/register-contract.md](contracts/register-contract.md) | Контракт v1: измерения, ресурс, гарантии, версионирование |
| [contracts/parsing-rules.md](contracts/parsing-rules.md) | Правила парсинга Excel (вход для F3) |
| [contracts/load-endpoint.md](contracts/load-endpoint.md) | Точка входа `POST /plan-output/load` (граница F3/F4) |

## Ключевые решения (одним взглядом)

- **Натуральный ключ строки** = 5 измерений `(period, indicator, plan_kind, direction, analytic_group)`
  в рамках версии загрузки. Ресурс v1 — `mass_g` (граммы, 2 знака). Схема расширяема под доп. ресурсы (MINOR).
- **Справочники:** `analytic_group` — локальное зеркало источника `bigsoft5_bi_storage` (по `Код`,
  exact-match); `direction`/`plan_kind`/`indicator` — локальные.
- **Версии:** журнал `load_batch` append-only; текущая версия = `max(loaded_at)`; откат = корректирующая
  версия; без status-флага и тихой перезаписи (принцип III).
- **Парсинг:** агрегаты (ИТОГ/подытоги/«Год») не грузим; год — параметр; масса 2 знака; оперативный →
  `direction=«Итого»`; «По заявкам» не сохраняем.
- **Точка входа:** `POST /plan-output/load` под `current_user`.

## Что берёт каждая фича дальше

| Фича | Вход из F1 |
|---|---|
| **F2** (миграции) | data-model.md → DDL таблиц регистра/справочников/`load_batch` + `downgrade`; целевые пути `plan.md` |
| **F3** (парсинг) | contracts/parsing-rules.md (PR-*), contracts/load-endpoint.md (параметры) |
| **F4** (запись) | data-model.md §3 (транзакция, идемпотентность), register-contract.md (INV-1…4); golden-master на write-payload |
| **F5** (сверка) | parsing-rules.md §2 (агрегаты как контрольные суммы) |

## Как проверять этот документ (гейты)

- **/speckit-verify:** трасса REQ→артефакт (таблица в конце data-model.md), покрытие принципа III
  (таблица в data-model.md §3), отсутствие правок `src/`/`migrations/`.
- **/speckit-review:** соответствие конституции v1.1.0 (I/II/III/V), reuse-first обоснован, правила
  версионирования непротиворечивы.
- **Definition of Done** — чек-лист task-spec F1 (`docs/task-specs/f1-data-model-contract.md` → «Как
  понять, что задача готова») и [checklists/requirements.md](checklists/requirements.md).
