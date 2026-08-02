"""Правило чтения «текущий план» — исполняемая форма контракта регистра.

Контракт (register-contract.md §4, data-model.md 001 §4): текущая строка для кортежа 5 измерений —
из версии с наибольшим `loaded_at`. Правило публичное: на него полагаются потребители, поэтому оно
живёт в коде и проверяется тестом, а не только описано словами.

Эндпоинта чтения сервис не предоставляет (потребители читают регистр через MCP read-only) — этот
запрос используется тестами F4 и станет опорой сверки F5.
"""
from __future__ import annotations

from sqlalchemy import Select, func, select

from db.models import LoadBatch, PlanOutputFact

#: Кортеж измерений — натуральный ключ строки регистра (без версии).
DIMENSION_COLUMNS = (
    PlanOutputFact.period,
    PlanOutputFact.indicator_code,
    PlanOutputFact.plan_kind_code,
    PlanOutputFact.direction_code,
    PlanOutputFact.analytic_group_code,
)


def current_plan_statement() -> Select:
    """SELECT строк регистра, актуальных на сейчас: по одной на кортеж измерений.

    Реализация — `ROW_NUMBER()` по окну кортежа: работает одинаково на MS SQL 2012+ и SQLite
    3.25+ и не требует коррелированного подзапроса. Тай-брейк по `load_batch.id` (монотонен,
    журнал append-only) делает правило однозначным даже при совпавшем `loaded_at` — как
    предусмотрено комментарием модели `LoadBatch`.
    """
    ranked = (
        select(
            PlanOutputFact,
            func.row_number()
            .over(
                partition_by=DIMENSION_COLUMNS,
                order_by=(LoadBatch.loaded_at.desc(), LoadBatch.id.desc()),
            )
            .label("rn"),
        )
        .join(LoadBatch, LoadBatch.id == PlanOutputFact.load_batch_id)
        .subquery()
    )
    return select(ranked).where(ranked.c.rn == 1)
