# Specification Quality Checklist: Регистр объявленных входов (Ш6.1)

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-11-17
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs) — контракт описан предметно;
      СУБД/типы упомянуты только там, где они сами контракт (мера NUMERIC(18,3), mssql.dialect)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain (три открытых вопроса ADR закрыты разделами
      FR-030/031/032 по рекомендациям брифа — решения владельца, право отступить не
      использовано)
- [x] Requirements are testable and unambiguous (каждый FR имеет проверку в SC/сценариях)
- [x] Success criteria are measurable (числа миграционных тестов, golden, pytest-счёт)
- [x] Success criteria are technology-agnostic (SC-005 называет инструмент проверки —
      принято проектным каноном «одна команда — одно число»)
- [x] All acceptance scenarios are defined (P1×2, P2×3)
- [x] Edge cases are identified — 11 штук: пустая пачка, неизвестные коды, знак меры,
      точность, дубли кортежа, мёртвые ссылки, ось NULL, конфликт ключа, таймаут-повтор,
      массовая пачка, разные кортежи
- [x] Scope is clearly bounded (Context & Scope: в границах / вне границ)
- [x] Dependencies and assumptions identified (Assumptions — 7 позиций)

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows (корректировка, перенос, stale, откат, чтение)
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- Трассировка REQ-1..4 брифа → FR: REQ-1 → FR-001..003, REQ-2 → FR-010..014,
  REQ-3 → FR-013/FR-022, REQ-4 → FR-030..032. Полная, без пропусков.
- Проверка «различает ли вторая ось строки в рамках кортежа» зафиксирована явно
  (US-1 сц. 3, US-2 сц. 2): уникальность строки в версии включает вторую ось —
  единственное прочтение, при котором перенос не коллидирует с корректировкой.
- Готово к `/speckit-clarify`.
