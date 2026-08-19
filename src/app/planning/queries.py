"""Правило чтения «текущий план» — исполняемая форма контракта регистра.

Контракт (register-contract.md §4, data-model.md 001 §4): текущая строка для кортежа 5 измерений —
из версии с наибольшим `loaded_at`. Правило публичное: на него полагаются потребители, поэтому оно
живёт в коде и проверяется тестом, а не только описано словами.

Эндпоинта чтения сервис не предоставляет (потребители читают регистр через MCP read-only) — этот
запрос используется тестами F4 и станет опорой сверки F5.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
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


class BatchNotFoundError(Exception):
    """Один из запрошенных `batch_ids` не найден в журнале загрузок."""


#: Кортеж измерений — натуральный ключ строки регистра (без версии).
#: F9.1: шестое измерение `contract_type_code` ОБЯЗАНО быть здесь. Без него две строки,
#: различающиеся только видом договора, конкурируют за звание «текущей», и одна из них молча
#: исчезает из ответа потребителю — дефект, который не падает.
DIMENSION_COLUMNS = (
    PlanOutputFact.period,
    PlanOutputFact.indicator_code,
    PlanOutputFact.plan_kind_code,
    PlanOutputFact.direction_code,
    PlanOutputFact.analytic_group_code,
    PlanOutputFact.contract_type_code,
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


# ---------------------------------------------------------------------------
# Просмотр и выгрузка загруженных версий (F7.1) — только чтение.
# ---------------------------------------------------------------------------


async def latest_load_batches(
    session: AsyncSession,
    limit: int,
    *,
    plan_kind: str | None = None,
    indicator_code: str | None = None,
) -> list[LoadBatch]:
    """N последних версий по `loaded_at DESC` (тай-брейк `id DESC`, как в `current_plan_statement`).

    Возвращает МЕНЬШЕ, чем `limit`, если подходящих версий меньше — это штатный случай, не отказ.

    `plan_kind`/`indicator_code` (F7.2) — опциональные фильтры, применяются ДО `LIMIT`: версия
    проходит, если сама относится к указанному виду плана (прямое условие на `load_batch`) И
    (когда фильтр задан) среди её строк есть указанный показатель — `EXISTS`, не `JOIN`, чтобы не
    размножать строку версии по числу совпавших фактов (`research.md` R6).
    """
    stmt = select(LoadBatch)
    if plan_kind is not None:
        stmt = stmt.where(LoadBatch.param_plan_kind == plan_kind)
    if indicator_code is not None:
        has_indicator = (
            select(PlanOutputFact.id)
            .where(
                PlanOutputFact.load_batch_id == LoadBatch.id,
                PlanOutputFact.indicator_code == indicator_code,
            )
            .exists()
        )
        stmt = stmt.where(has_indicator)
    stmt = stmt.order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def validate_batch_ids(session: AsyncSession, batch_ids: list[int]) -> None:
    """Проверить, что все `batch_ids` существуют в журнале — иначе `BatchNotFoundError`.

    Отдельно от чтения строк: и `/batches/rows`, и `/batches/export` должны отказывать одинаково
    ДО того, как начнут читать (и тем более отдавать файлом) частичный результат.
    """
    found = set(
        (
            await session.execute(select(LoadBatch.id).where(LoadBatch.id.in_(batch_ids)))
        )
        .scalars()
        .all()
    )
    missing = sorted(set(batch_ids) - found)
    if missing:
        raise BatchNotFoundError(f"Версия загрузки с id={missing[0]} не найдена")


def _batch_rows_statement(
    batch_ids: list[int],
    *,
    plan_kind: str | None = None,
    indicator_code: str | None = None,
) -> Select:
    """Плоские строки закреплённых версий — join к `LoadBatch`/`AnalyticGroup`/`PlanIndicator`.

    `plan_kind`/`indicator_code` (F7.2) — те же опциональные фильтры, что на `/batches`
    (`latest_load_batches`), применённые здесь к самим строкам, а не к версии целиком:
    `plan_kind` избыточен относительно `batch_ids` (строка версии не может иметь другой вид
    плана, чем сама версия), но проверяется явно как защита от рассинхрона (`research.md` R7).
    """
    stmt = (
        select(
            PlanOutputFact.load_batch_id,
            LoadBatch.loaded_at,
            PlanOutputFact.period,
            PlanOutputFact.indicator_code,
            PlanIndicator.name.label("indicator_name"),
            PlanOutputFact.plan_kind_code,
            PlanOutputFact.direction_code,
            PlanOutputFact.analytic_group_code,
            AnalyticGroup.name.label("analytic_group_name"),
            # Шестое измерение отдаём с F9.1: без него два разных факта выглядят в таблице
            # как дубль, и оператор «исправляет» несуществующую ошибку. В ВЫГРУЗКЕ (`export.py`,
            # явный список колонок) вида договора пока нет — колонка появится в F9.3, и до тех
            # пор две строки с разными видами договора в `.xlsx` неотличимы. Новые МЕРЫ — тоже
            # F9.3: это презентация, и её ошибка видна глазами.
            PlanOutputFact.contract_type_code,
            PlanOutputFact.mass_g,
        )
        .join(LoadBatch, LoadBatch.id == PlanOutputFact.load_batch_id)
        .join(AnalyticGroup, AnalyticGroup.code == PlanOutputFact.analytic_group_code)
        .join(PlanIndicator, PlanIndicator.code == PlanOutputFact.indicator_code)
        .where(PlanOutputFact.load_batch_id.in_(batch_ids))
    )
    if plan_kind is not None:
        stmt = stmt.where(PlanOutputFact.plan_kind_code == plan_kind)
    if indicator_code is not None:
        stmt = stmt.where(PlanOutputFact.indicator_code == indicator_code)
    return stmt.order_by(
        PlanOutputFact.load_batch_id.desc(),
        PlanOutputFact.period.asc(),
        PlanOutputFact.direction_code.asc(),
        PlanOutputFact.analytic_group_code.asc(),
    )


async def count_batch_rows(
    session: AsyncSession,
    batch_ids: list[int],
    *,
    plan_kind: str | None = None,
    indicator_code: str | None = None,
) -> int:
    """Суммарное число строк закреплённых версий, подходящих под фильтр (не только страницы)."""
    stmt = (
        select(func.count())
        .select_from(PlanOutputFact)
        .where(PlanOutputFact.load_batch_id.in_(batch_ids))
    )
    if plan_kind is not None:
        stmt = stmt.where(PlanOutputFact.plan_kind_code == plan_kind)
    if indicator_code is not None:
        stmt = stmt.where(PlanOutputFact.indicator_code == indicator_code)
    return (await session.execute(stmt)).scalar_one()


async def fetch_batch_rows(
    session: AsyncSession,
    batch_ids: list[int],
    *,
    limit: int | None = None,
    offset: int = 0,
    plan_kind: str | None = None,
    indicator_code: str | None = None,
) -> list[dict[str, Any]]:
    """Строки закреплённых версий; без `limit` — ВСЕ строки (для выгрузки файлом)."""
    stmt = _batch_rows_statement(
        batch_ids, plan_kind=plan_kind, indicator_code=indicator_code
    ).offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).all()
    return [
        {
            "load_batch_id": r.load_batch_id,
            "loaded_at": r.loaded_at,
            "period": r.period,
            "indicator_code": r.indicator_code,
            "indicator_name": r.indicator_name,
            "plan_kind_code": r.plan_kind_code,
            "direction_code": r.direction_code,
            "analytic_group_code": r.analytic_group_code,
            "analytic_group_name": r.analytic_group_name,
            "contract_type_code": r.contract_type_code,
            "mass_g": r.mass_g,
        }
        for r in rows
    ]


def batch_summary_to_jsonable(batch: LoadBatch) -> dict[str, Any]:
    """Сериализовать сводку версии для JSON-ответа `/batches` — даты ISO, как в остальных ответах."""
    return {
        "id": batch.id,
        "loaded_at": batch.loaded_at.isoformat(),
        "loaded_by": batch.loaded_by,
        "source_file": batch.source_file,
        "param_year": batch.param_year,
        "param_plan_kind": batch.param_plan_kind,
        "as_of": batch.as_of.isoformat() if batch.as_of else None,
        "row_count": batch.row_count,
    }


def batch_row_to_jsonable(row: dict[str, Any]) -> dict[str, Any]:
    """Сериализовать строку `fetch_batch_rows` для JSON-ответа: `Decimal`/даты — как везде."""

    def _value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, date):  # datetime — подкласс date, отдельная проверка не нужна
            return value.isoformat()
        return value

    return {key: _value(value) for key, value in row.items()}
