# Specification Quality Checklist: F9.1 — «Вид договора» как измерение и меры по показателю

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-08-19
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain — сняты сессией clarify 2026-08-19
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- Имена колонок/таблиц в spec намеренно не фиксируются — это предмет `/speckit-plan` и data-model.
  Термины («вид договора», «мера», «показатель») даны как контрактные понятия, а не как DDL.
- Решения сессии clarify (2026-08-19) — см. §Clarifications в spec:
  1. **FR-010** — `mass_g` становится nullable, версия контракта остаётся MINOR с явной оговоркой
     «мера может отсутствовать; отсутствие ≠ ноль». Вопрос обнаружен при разборе действующей схемы,
     в task-spec не разобран.
  2. **FR-011** — справочник мер (`dict_plan_measure`) + связка «показатель ↔ мера».
  3. **FR-006** — `DEFAULT` в схеме; подстановка на записи логируется, константа кода сверяется
     со `DEFAULT` автотестом (иначе значение живёт в двух местах и однажды разъедется).
  4. Объявление «показатель → допустимые направления» — **нужно**, реализация в F9.3.
