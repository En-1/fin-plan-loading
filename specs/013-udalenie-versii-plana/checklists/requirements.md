# Specification Quality Checklist: Удаление версии планового регистра (F10)

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-08-24
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
      — требования говорят «точка входа», «отметка», «журнал удалений», а не о FastAPI, SQLAlchemy и
      именах таблиц. Имя таблицы `plan_batch_purge` и `0007` упомянуты только в цитате постановки и в
      разделе Clarifications как закрытый вопрос — в FR их нет.
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
      — с оговоркой: раздел Clarifications и FR-012 неизбежно ссылаются на предел параметров и
      порционность, потому что это требование заказчика (Р4), а не деталь реализации.
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain — все четыре вопроса постановки закрыты рекомендованным
      вариантом (постановка это разрешала), плюс два вопроса, которые постановка не поднимала.
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable — включая контрольную цифру приёмки SC-004.
- [x] Success criteria are technology-agnostic — SC-008 говорит о прогоне проверок проекта; это
      требование постановки к сдаче, оставлено осознанно.
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified — повтор, прерванный прогон, 404, единственная версия, нулевое число
      строк, параллельная загрузка, порция больше версии.
- [x] Scope is clearly bounded — вне объёма: ретенция по правилу, удаление отдельных строк, удаление
      метаданных, регистр захвата, действие удаления в интерфейсе.
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows — сухой прогон, удаление, чтение очищенной версии.
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- **Исправление арифметики постановки** зафиксировано в spec.md → Clarifications: критерий приёмки
  п. 2 называл 10 перекрытых строк «вернутся к предыдущей версии», хотя они перекрыты БОЛЕЕ НОВОЙ
  версией и их удаление потребителем не наблюдаемо. Контрольная цифра из той же постановки (24 строки
  вместо 29, то есть −5, а не −15) подтверждает правильную разбивку. Отсюда FR-005 с четырьмя
  числами и явным `rows_shadowed`, а не тремя.
- Два решения приняты сверх списка постановки, оба зафиксированы в Clarifications: момент
  выставления отметки очистки (до первой порции) и наблюдаемость промежуточного состояния
  потребителем, читающим прямым SQL (скрыть невозможно; смягчение — форма состояния плюс абзац в
  инструкции потребителя, FR-020).
