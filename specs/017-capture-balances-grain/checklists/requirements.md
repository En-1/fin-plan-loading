# Specification Quality Checklist: Приём зерна balances

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-11-13
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs) — упоминание alembic/CSV вынесено в проверяемые артефакты мандата, требования сформулированы в предметных терминах (единственное техническое исключение — имя конфига лимита, требуемое мандатом)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain — три предмета разрешены мандатом с рекомендацией, кодируются `/speckit-clarify`
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (кроме SC-003, где диалектная проверка — само требование брифа: SQLite не воспроизводит целевую СУБД)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified — поимённо: сентинелы, NULL wh_type_rest, нулевая масса, НЕ-пустая mass_fine_g, посторонние ключи checksums, регресс существующих зерн, откат с данными, объём
- [x] Scope is clearly bounded — «вне объёма» в Assumptions
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria (трассировка REQ→FR→SC по мандату)
- [x] User scenarios cover primary flows (приём/чтение/ретенция)
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification (FR описывают контракт поведения, не код)

## Notes

- Расхождение REQ-4 мандата («дефолт 3») с согласованным лимитом 6 зафиксировано в Assumptions и
  закрыто правкой строки роадмапа первым коммитом окна — правило «расхождение записывается и
  сообщается», не молчаливая переделка.
- Спека готова к `/speckit-clarify`: три предмета с рекомендациями мандата кодируются сессией.
