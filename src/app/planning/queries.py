"""Правило чтения «текущий план» — исполняемая форма контракта регистра.

Контракт (register-contract.md §4, data-model.md 001 §4): текущая строка для кортежа 5 измерений —
из версии с наибольшим `loaded_at`. Правило публичное: на него полагаются потребители, поэтому оно
живёт в коде и проверяется тестом, а не только описано словами.

Эндпоинта чтения сервис не предоставляет (потребители читают регистр через MCP read-only) — этот
запрос используется тестами F4 и станет опорой сверки F5.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    AnalyticGroup,
    Base,
    LoadBatch,
    PlanDirection,
    PlanIndicator,
    PlanKind,
    PlanOutputFact,
)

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


#: Плановые справочники для списков формы загрузки (F7) — ключ ответа → модель.
_PLAN_DICTIONARY_MODELS: dict[str, type[Base]] = {
    "plan_kind": PlanKind,
    "direction": PlanDirection,
    "indicator": PlanIndicator,
    "analytic_group": AnalyticGroup,
}


async def plan_output_dictionaries(session: AsyncSession) -> dict[str, list[dict[str, Any]]]:
    """Прочитать `code`/`name`/`is_active` плановых справочников для формы загрузки.

    Только чтение — справочники правит миграция или зеркало-синхронизация, не эта функция и не UI
    (решение F7, `docs/roadmap.md`). Порядок внутри списка — по `code`, как в `dictionaries_meta.py`.
    """
    result: dict[str, list[dict[str, Any]]] = {}
    for key, model in _PLAN_DICTIONARY_MODELS.items():
        rows = (
            await session.execute(
                select(model.code, model.name, model.is_active).order_by(model.code)
            )
        ).all()
        result[key] = [
            {"code": code, "name": name, "is_active": is_active}
            for code, name, is_active in rows
        ]
    return result
