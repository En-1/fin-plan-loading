"""Правило чтения «текущий план» — исполняемая форма контракта регистра.

Контракт (register-contract.md §4, data-model.md 001 §4): текущая строка для кортежа 5 измерений —
из версии с наибольшим `loaded_at`. Правило публичное: на него полагаются потребители, поэтому оно
живёт в коде и проверяется тестом, а не только описано словами.

Эндпоинта чтения сервис не предоставляет (потребители читают регистр через MCP read-only) — этот
запрос используется тестами F4 и станет опорой сверки F5.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.planning import measures
from db.models import (
    AnalyticGroup,
    Base,
    CaptureBatch,
    LoadBatch,
    PlanContractType,
    PlanDirection,
    PlanIndicator,
    PlanIndicatorMeasure,
    PlanKind,
    PlanMeasure,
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


#: Плановые справочники для списков формы загрузки (F7; `contract_type` — F9.3) — ключ ответа →
#: модель. Все четыре имеют одну форму (`code`/`name`/`is_active`) — `measure`/`indicator_measure`
#: (F9.3) другой формы, поэтому собираются отдельно ниже, не через эту таблицу.
_PLAN_DICTIONARY_MODELS: dict[str, type[Base]] = {
    "plan_kind": PlanKind,
    "direction": PlanDirection,
    "indicator": PlanIndicator,
    "analytic_group": AnalyticGroup,
    "contract_type": PlanContractType,
}

#: Порядок мер в ответе `/dictionaries` — как в шапке выгрузки (`export.py`) и в объявлении
#: `measures.MEASURE_CODES`, НЕ по алфавиту `code` (research.md R2, specs/012-.../). Общий для
#: ключей `measure` и `measure_codes` внутри `indicator_measure`, чтобы экран и файл не расходились
#: в порядке колонок без единой на то причины.
_MEASURE_ORDER = {code: index for index, code in enumerate(measures.MEASURE_CODES)}


async def plan_output_dictionaries(session: AsyncSession) -> dict[str, list[dict[str, Any]]]:
    """Прочитать плановые справочники для формы загрузки и таблицы просмотра (F7/F9.3).

    Только чтение — справочники правит миграция или зеркало-синхронизация, не эта функция и не UI
    (решение F7, `docs/roadmap.md`). Порядок внутри списка `code`/`name`/`is_active`-справочников —
    по `code`, как в `dictionaries_meta.py`; `measure`/`indicator_measure` — по `_MEASURE_ORDER`
    (см. её докстринг), не по `code`.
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

    measure_rows = (
        await session.execute(
            select(
                PlanMeasure.code,
                PlanMeasure.name,
                PlanMeasure.unit,
                PlanMeasure.is_additive,
                PlanMeasure.is_active,
            )
            # Тай-брейк для кодов ВНЕ `_MEASURE_ORDER` (найдено `/speckit-review`, S6): без него
            # `sorted()` ниже — стабильная сортировка поверх порядка строк из СУБД, который для
            # запроса без ORDER BY ничем не гарантирован на MS SQL. Для четырёх текущих мер
            # результат не меняется (все они в `_MEASURE_ORDER`), но контракт AR-2 («отсортировано
            # по `MEASURE_CODES`») для будущей пятой меры иначе воспроизводился бы не всегда.
            .order_by(PlanMeasure.code)
        )
    ).all()
    result["measure"] = [
        {
            "code": r.code,
            "name": r.name,
            "unit": r.unit,
            "is_additive": r.is_additive,
            "is_active": r.is_active,
        }
        for r in sorted(measure_rows, key=lambda r: _MEASURE_ORDER.get(r.code, len(_MEASURE_ORDER)))
    ]

    declared = (
        await session.execute(
            select(PlanIndicatorMeasure.indicator_code, PlanIndicatorMeasure.measure_code).order_by(
                PlanIndicatorMeasure.indicator_code, PlanIndicatorMeasure.measure_code
            )
        )
    ).all()
    codes_by_indicator: dict[str, list[str]] = {}
    for indicator_code, measure_code in declared:
        codes_by_indicator.setdefault(indicator_code, []).append(measure_code)
    result["indicator_measure"] = [
        {
            "indicator_code": indicator_code,
            "measure_codes": sorted(
                codes, key=lambda c: _MEASURE_ORDER.get(c, len(_MEASURE_ORDER))
            ),
        }
        for indicator_code, codes in sorted(codes_by_indicator.items())
    ]
    return result


def select_measure_columns(
    measure_rows: list[dict[str, Any]],
    indicator_measure_rows: list[dict[str, Any]],
    indicator_codes: Iterable[str],
) -> list[dict[str, Any]]:
    """Правило Р2/Р4 (`contracts/measure-column-selection-rule.md`, specs/012-.../): какие меры
    показывать для набора показателей, фактически присутствующих в выборке (F9.3).

    Чистая функция без БД — оба списка уже прочитаны вызывающим через `plan_output_dictionaries()`
    (тот же снимок, что видит и `/dictionaries`, и это правило — не второй источник истины про то,
    какие меры объявлены показателю, только про то, В КАКОМ ПОРЯДКЕ и КАКИЕ ИЗ НИХ показывать).

    - Ровно один показатель в `indicator_codes` → только меры, объявленные ИМЕННО ему
      (пересечение с `indicator_measure_rows`), в порядке `measure_rows`.
    - Ноль или больше одного показателя → ВСЕ меры из `measure_rows`, в их порядке.

    Правило НЕ проверяет ИМЯ показателя ни в одной ветке (INV-1 контракта) — тест обязан подменять
    `indicator_measure_rows`, а не варьировать `indicator_codes`, чтобы доказать это.
    """
    distinct_indicators = set(indicator_codes)
    if len(distinct_indicators) != 1:
        return list(measure_rows)

    only_indicator = next(iter(distinct_indicators))
    declared: frozenset[str] = frozenset()
    for entry in indicator_measure_rows:
        if entry["indicator_code"] == only_indicator:
            declared = frozenset(entry["measure_codes"])
            break
    return [row for row in measure_rows if row["code"] in declared]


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


async def batch_indicators(
    session: AsyncSession, batch_ids: list[int]
) -> dict[int, list[tuple[str, str]]]:
    """Показатель(и) версии — из уже загруженных строк, для СВОДКИ версии (F9.3, REQ-7).

    Один запрос на весь список `batch_ids` (не N+1), тем же приёмом, что `count_batch_rows`/
    `fetch_batch_rows`. В отличие от `reconciliation._batch_indicator` (F9.2), которая кидает
    исключение при неоднозначности (сверка не может продолжаться без единственного показателя),
    здесь неоднозначность — не отказ: представление обязано её ПОКАЗАТЬ (список из более чем
    одного элемента), а не выбрать первое попавшееся значение (research.md R3).

    Версия без единой строки (не встречается при штатной записи, но не должно ронять чтение) —
    просто отсутствует как ключ результата; вызывающий код обязан подставить пустой список сам.
    """
    if not batch_ids:
        # Пустой `IN (...)` — не ошибка ни для одной СУБД, но и не повод делать запрос вовсе
        # (найдено `/speckit-review`, N6): `/batches` без подходящих версий — штатный случай.
        return {}
    rows = (
        await session.execute(
            select(
                PlanOutputFact.load_batch_id,
                PlanOutputFact.indicator_code,
                PlanIndicator.name,
            )
            .join(PlanIndicator, PlanIndicator.code == PlanOutputFact.indicator_code)
            .where(PlanOutputFact.load_batch_id.in_(batch_ids))
            .distinct()
        )
    ).all()
    result: dict[int, list[tuple[str, str]]] = {}
    for load_batch_id, indicator_code, indicator_name in rows:
        result.setdefault(load_batch_id, []).append((indicator_code, indicator_name))
    for values in result.values():
        values.sort()
    return result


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


async def capture_exists(session: AsyncSession, capture_id: int) -> bool:
    """Существует ли слепок `capture_batch.capture_id` — валидация метки батча-основы (F18).

    Единственная точка проверки ДО записи версии плана: парсер метку только читает (чистая
    функция), FK `fk_load_batch_capture` — страховка на случай гонки между этой проверкой и
    INSERT, а не механизм понятного отказа. Читает capture-таблицу через ту же сессию — код
    `src/app/capture/` этим окном не трогается (read-only).
    """
    found = (
        await session.execute(
            select(CaptureBatch.capture_id).where(CaptureBatch.capture_id == capture_id)
        )
    ).scalar_one_or_none()
    return found is not None


async def purged_batches(session: AsyncSession, batch_ids: list[int]) -> list[dict[str, Any]]:
    """Какие из запрошенных версий очищены — ЯВНО, а не молчанием (F10, FR-016/FR-018).

    Один запрос на весь список, не N+1 — тем же приёмом, что `batch_indicators`/`count_batch_rows`.
    Одна функция на оба пути чтения: `/batches/rows` берёт из результата только идентификаторы,
    `/batches/export` — ещё файл, объявленное число строк и момент очистки для листа-приложения.
    Два запроса за теми же данными разошлись бы при первой правке одного из них.

    Ответ, в котором очищенной версии просто нет среди строк, неотличим от «версия была пустой».
    Отсюда явное перечисление: потребитель обязан узнать, что данные не отдали, а не решить, что
    их не было. Отказом это не оформляется — эндпоинт принимает СПИСОК версий, и отказ ударил бы
    по версиям, к удалению не относящимся.
    """
    if not batch_ids:
        return []
    rows = (
        await session.execute(
            select(
                LoadBatch.id,
                LoadBatch.source_file,
                LoadBatch.row_count,
                LoadBatch.rows_purged_at,
            )
            .where(LoadBatch.id.in_(batch_ids), LoadBatch.rows_purged_at.is_not(None))
            .order_by(LoadBatch.id)
        )
    ).all()
    return [
        {
            "id": r.id,
            "source_file": r.source_file,
            "row_count": r.row_count,
            "rows_purged_at": r.rows_purged_at,
        }
        for r in rows
    ]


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
            # F18: метка батча-основы — свойство ВЕРСИИ (load_batch), не строки; берётся из
            # join'а, уже существующего ради rows_purged_at (REQ-2).
            LoadBatch.capture_id,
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
            # F9.3: три меры рядом с массой — те же поля, что уже пишет запись (F9.1), просто до
            # сих пор не читало представление. `None` остаётся `None` (Р6) — сериализация ниже
            # (`batch_row_to_jsonable`) уже обобщена по `Decimal`/`None` и не требует правки.
            PlanOutputFact.revenue,
            PlanOutputFact.margin,
            PlanOutputFact.turnover_months,
            # F11.1: пятая мера — тот же приём, что три меры F9.3 выше: поле уже пишет запись,
            # представлению осталось начать его читать (найдено /speckit-verify, Н1: без этой
            # строки колонка «Масса в чистоте, г» в выгрузке появлялась пустой, хотя мера у
            # показателя объявлена и заполнена в регистре — хуже отсутствия колонки).
            PlanOutputFact.mass_fine_g,
        )
        .join(LoadBatch, LoadBatch.id == PlanOutputFact.load_batch_id)
        .join(AnalyticGroup, AnalyticGroup.code == PlanOutputFact.analytic_group_code)
        .join(PlanIndicator, PlanIndicator.code == PlanOutputFact.indicator_code)
        .where(PlanOutputFact.load_batch_id.in_(batch_ids))
        # F10: строки очищенной версии не отдаются НИКОГДА, включая версию, которая сейчас
        # очищается. Условие по признаку, а не «строк и так нет»: отметка ставится ДО первой
        # порции, и между порциями строки физически есть — отдать их значило бы показать
        # неполное как полное (урок F8.2). Ошибаемся в сторону «недоступно».
        .where(LoadBatch.rows_purged_at.is_(None))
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
    """Суммарное число строк закреплённых версий, подходящих под фильтр (не только страницы).

    `JOIN` к `load_batch` нужен здесь ровно для одного — исключить очищенные версии ТЕМ ЖЕ
    условием, что `_batch_rows_statement` (F10). Считать их по-разному нельзя: «всего 15 строк,
    показано 0» — форма лжи, которую FR-016 запрещает прямо.
    """
    stmt = (
        select(func.count())
        .select_from(PlanOutputFact)
        .join(LoadBatch, LoadBatch.id == PlanOutputFact.load_batch_id)
        .where(PlanOutputFact.load_batch_id.in_(batch_ids))
        .where(LoadBatch.rows_purged_at.is_(None))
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
            "capture_id": r.capture_id,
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
            "revenue": r.revenue,
            "margin": r.margin,
            "turnover_months": r.turnover_months,
            "mass_fine_g": r.mass_fine_g,
        }
        for r in rows
    ]


def batch_summary_to_jsonable(
    batch: LoadBatch, indicators: list[tuple[str, str]]
) -> dict[str, Any]:
    """Сериализовать сводку версии для JSON-ответа `/batches` — даты ISO, как в остальных ответах.

    `indicators` — результат `batch_indicators()` для ЭТОЙ версии (уже посчитан вызывающим одним
    запросом на все запрошенные версии, не здесь — F9.3, REQ-7). Параллельные массивы
    `indicator_codes`/`indicator_names`, а не `indicator_code: str | null`: штатный случай (ровно
    один показатель) даёт массив из одного элемента без специальной ветки у потребителя ответа;
    пустой список — версия без строк (не встречается при штатной записи, представление не падает).
    """
    return {
        "id": batch.id,
        "loaded_at": batch.loaded_at.isoformat(),
        "loaded_by": batch.loaded_by,
        "source_file": batch.source_file,
        "param_year": batch.param_year,
        "param_plan_kind": batch.param_plan_kind,
        "as_of": batch.as_of.isoformat() if batch.as_of else None,
        "row_count": batch.row_count,
        # F10: `null` = строки на месте; заполнено = строки удалены ИЛИ удаляются. Очищенные
        # версии из сводки НЕ скрываются — иначе версия исчезала бы из журнала загрузок, что
        # прямо противоречит требованию «метаданные сохраняются».
        "rows_purged_at": batch.rows_purged_at.isoformat() if batch.rows_purged_at else None,
        "indicator_codes": [code for code, _name in indicators],
        "indicator_names": [name for _code, name in indicators],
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
