"""Запись версии плана выпуска в регистр (F4).

Единственный путь записи в `plan_output_fact`/`load_batch` (принцип II). Модуль знает про
SQLAlchemy, но НЕ про FastAPI/HTTP: веб-адаптер — `app/routers/plan_output.py`. Такое деление
позволяет проверять запись и отказы без HTTP-слоя и переиспользовать логику в F6 (автозагрузка).

Гарантии принципа III (NON-NEGOTIABLE):
  - транзакционность: строки регистра и запись журнала пишутся одной транзакцией «всё или ничего»;
  - append-only: прежние версии не изменяются, каждая загрузка добавляет новую;
  - идемпотентность версии: UNIQUE(load_batch_id + 5 измерений) не даёт дублей внутри версии;
  - без тихой перезаписи и без тихого маппинга: несопоставленная метка = отказ всей загрузки.

Формирование нагрузки на запись вынесено в ЧИСТУЮ `build_write_payload` (без БД и без времени) —
именно она закрыта golden-master-тестом (specs/003-zapis-plana-v-registr/data-model.md §3).
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.planning.layouts import MASS_MAX, MASS_MIN
from app.planning.models import BatchMeta, PlanOutputRow
from db.models import (
    AnalyticGroup,
    LoadBatch,
    PlanDirection,
    PlanIndicator,
    PlanKind,
    PlanOutputFact,
)

log = logging.getLogger("fin_plan.planning.writer")

#: Единственный статус, попадающий в журнал: неуспешная загрузка следа не оставляет
#: (Clarifications Q2 spec.md — расходится с предположением 001/data-model.md §3).
STATUS_SUCCEEDED = "succeeded"

#: Длина `load_batch.source_file` (NVARCHAR(400)) — имя длиннее обрезаем, а не роняем загрузку.
_SOURCE_FILE_MAX = 400

#: Длина `load_batch.loaded_by` (NVARCHAR(255)).
_LOADED_BY_MAX = 255

_UNKNOWN_SOURCE_FILE = "unknown.xlsx"

#: Сколько значений перечислять в сообщении об отказе, прежде чем свернуть в «и ещё N».
_LISTING_LIMIT = 10

#: Длина одного значения в перечислении: метка из битой ячейки может быть сколь угодно
#: длинной, а сообщение уходит и в HTTP-ответ, и в лог.
_LISTING_VALUE_MAX = 60


@dataclass(eq=False)
class LoadRejectedError(Exception):
    """Детерминированный отказ загрузки на этапе записи (не дефект разбора файла).

    Причины: метка измерения не сопоставлена справочнику, справочник неоднозначен, файл без
    плановых значений, нарушение ссылочной целостности. Во всех случаях — 0 строк регистра.
    """

    message: str

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True, slots=True)
class WritePayload:
    """Ровно то, что уйдёт в INSERT. Предмет golden-master.

    `load_batch_id` в строках отсутствует осознанно: он известен только после вставки версии,
    и его включение сделало бы эталон зависимым от автоинкремента БД.
    """

    batch: dict[str, Any]
    facts: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DimensionIndex:
    """Снимок справочников измерений — вход валидации перед записью.

    Проверять ВСЕ пять измерений в приложении, а не полагаться на FK и длину колонки:
    FK-отказ даёт понятное сообщение только случайно, а метка длиннее NVARCHAR(50) на MS SQL
    вообще обернулась бы `DataError` (не `IntegrityError`) — то есть 500 вместо
    детерминированного 400 (FR-005, принцип IV). FK остаётся страховкой, а не механизмом.
    """

    analytic_group: Mapping[str, str]  # наименование → код зеркала
    indicators: frozenset[str]
    plan_kinds: frozenset[str]
    directions: frozenset[str]


@dataclass(frozen=True, slots=True)
class LoadResult:
    """Сводка состоявшейся загрузки — вход для ответа эндпоинта."""

    load_batch_id: int
    loaded_at: datetime
    loaded_by: str
    source_file: str
    param_year: int
    param_plan_kind: str
    as_of: date | None
    row_count: int


def build_analytic_group_index(
    rows: Iterable[tuple[str, str]],
) -> dict[str, str]:
    """Индекс «наименование → код» по строкам справочника-зеркала.

    Сравнение при трансляции — точное посимвольное, поэтому индекс строится по имени как есть
    (Clarifications Q1: сверка регистра символов делается в приложении, а не collation'ом СУБД,
    иначе поведение зависело бы от среды и тесты перестали бы воспроизводить прод).

    Raises:
        LoadRejectedError: два значения справочника с одинаковым именем — трансляция перестала бы
            быть функцией, а «взять первое попавшееся» — тихий маппинг.
    """
    index: dict[str, str] = {}
    for code, name in rows:
        previous = index.get(name)
        if previous is not None:
            codes = ", ".join(sorted((previous, code)))
            raise LoadRejectedError(
                f"Неоднозначное имя аналитической группы «{name}» в справочнике: коды {codes}"
            )
        index[name] = code
    return index


def _listed(values: Iterable[str]) -> str:
    """«a», «b» … и ещё N — перечисление для сообщения об отказе.

    Перечисляем сразу ВСЕ проблемные значения (а не первое): чинить источник по одной строке
    за загрузку — столько попыток, сколько дефектов. Свёртка после `_LISTING_LIMIT` — чтобы
    файл, битый целиком, не превратил сообщение в простыню.
    """
    items = sorted(values)
    head = ", ".join(f"«{_shortened(item)}»" for item in items[:_LISTING_LIMIT])
    rest = len(items) - _LISTING_LIMIT
    return f"{head} и ещё {rest}" if rest > 0 else head


def _shortened(value: str) -> str:
    return value if len(value) <= _LISTING_VALUE_MAX else value[: _LISTING_VALUE_MAX - 1] + "…"


def _mass_is_writable(mass: Decimal) -> bool:
    return MASS_MIN <= mass <= MASS_MAX


def build_write_payload(
    rows: Sequence[PlanOutputRow],
    meta: BatchMeta,
    *,
    loaded_by: str,
    dimensions: DimensionIndex,
    as_of_override: date | None = None,
) -> WritePayload:
    """Собрать нагрузку на запись из payload парсера. Чистая функция: без БД, без времени.

    Проверяет все пять измерений и ресурс ДО обращения к БД и собирает ВСЕ претензии разом,
    чтобы оператор увидел полный список дефектов источника за одну попытку.

    Raises:
        LoadRejectedError: файл без плановых значений, значение измерения вне справочника
            либо масса вне допустимого диапазона.
    """
    if not rows:
        raise LoadRejectedError("Файл не содержит ни одного планового значения")

    facts: list[dict[str, Any]] = []
    unknown: dict[str, set[str]] = {
        "Аналитические группы": set(),
        "Направления": set(),
        "Показатели": set(),
        "Виды плана": set(),
    }
    bad_mass: set[str] = set()

    for row in rows:
        # Парсер кладёт в это поле МЕТКУ из Excel (см. его docstring): ссылочная валидация —
        # зона ответственности F4. Здесь метка становится кодом зеркала (NVARCHAR(5)).
        group_code = dimensions.analytic_group.get(row.analytic_group_code)
        if group_code is None:
            unknown["Аналитические группы"].add(row.analytic_group_code)
        if row.direction_code not in dimensions.directions:
            unknown["Направления"].add(row.direction_code)
        if row.indicator_code not in dimensions.indicators:
            unknown["Показатели"].add(row.indicator_code)
        if row.plan_kind_code not in dimensions.plan_kinds:
            unknown["Виды плана"].add(row.plan_kind_code)
        if not _mass_is_writable(row.mass_g):
            bad_mass.add(f"{_row_key(row)} = {row.mass_g}")

        if group_code is None:
            continue
        facts.append(
            {
                "period": row.period,
                "indicator_code": row.indicator_code,
                "plan_kind_code": row.plan_kind_code,
                "direction_code": row.direction_code,
                "analytic_group_code": group_code,
                "mass_g": row.mass_g,
            }
        )

    problems = [
        # «reject-don't-map» — про измерения: политика в том, что несопоставленную метку не
        # подбирают по похожести. К ресурсу термин не относится, поэтому суффикс здесь, а не
        # в общем хвосте сообщения.
        f"{dimension} не найдены в справочнике: {_listed(values)} (reject-don't-map)"
        for dimension, values in unknown.items()
        if values
    ]
    if bad_mass:
        problems.append(
            f"Масса вне допустимого диапазона {MASS_MIN}…{MASS_MAX}: {_listed(bad_mass)}"
        )
    if problems:
        raise LoadRejectedError("; ".join(problems) + ". Загрузка отклонена целиком")

    batch = {
        "loaded_by": loaded_by[:_LOADED_BY_MAX],
        "source_file": _normalize_source_file(meta.source_file),
        "param_year": meta.param_year,
        "param_plan_kind": meta.param_plan_kind,
        # Явный параметр перекрывает дату из файла «На ДД.ММ» (Clarifications Q4).
        "as_of": as_of_override if as_of_override is not None else meta.as_of,
        "row_count": len(facts),
        "status": STATUS_SUCCEEDED,
    }
    return WritePayload(batch=batch, facts=facts)


def _row_key(row: PlanOutputRow) -> str:
    """Человекочитаемая координата строки payload — в терминах измерений, не ячеек Excel."""
    return f"{row.direction_code} / {row.analytic_group_code} / {row.period:%Y-%m}"


def _normalize_source_file(source_file: str | None) -> str:
    name = (source_file or "").strip()
    if not name:
        return _UNKNOWN_SOURCE_FILE
    return name[:_SOURCE_FILE_MAX]


async def load_dimension_index(session: AsyncSession) -> DimensionIndex:
    """Прочитать справочники измерений целиком (десятки строк) — вход валидации.

    Без фильтра по `is_active`: деактивированное значение остаётся валидной ссылкой (строки
    прежних версий на него ссылаются), а подменить его на загрузке всё равно нечем.
    """
    groups = await session.execute(select(AnalyticGroup.code, AnalyticGroup.name))
    indicators = await session.execute(select(PlanIndicator.code))
    plan_kinds = await session.execute(select(PlanKind.code))
    directions = await session.execute(select(PlanDirection.code))
    return DimensionIndex(
        analytic_group=build_analytic_group_index(
            (row.code, row.name) for row in groups.all()
        ),
        indicators=frozenset(indicators.scalars()),
        plan_kinds=frozenset(plan_kinds.scalars()),
        directions=frozenset(directions.scalars()),
    )


async def write_plan_version(
    session: AsyncSession,
    rows: Sequence[PlanOutputRow],
    meta: BatchMeta,
    *,
    loaded_by: str,
    as_of_override: date | None = None,
) -> LoadResult:
    """Записать новую версию плана: журнал + строки регистра, одной транзакцией.

    Порядок: INSERT версии → flush (нужен её id как FK) → пакетный INSERT строк → commit.
    Любой отказ откатывает транзакцию целиком: в регистре не остаётся ни одной строки, в
    журнале — ни одной записи (Clarifications Q2).

    Raises:
        LoadRejectedError: несопоставленные измерения, пустой файл, нарушение ссылочной целостности.
    """
    dimensions = await load_dimension_index(session)
    payload = build_write_payload(
        rows,
        meta,
        loaded_by=loaded_by,
        dimensions=dimensions,
        as_of_override=as_of_override,
    )

    try:
        batch = LoadBatch(**payload.batch)
        session.add(batch)
        await session.flush()
        # loaded_at ставит СУБД (SYSDATETIME()) — основа правила «текущий план = max(loaded_at)»;
        # значение читаем в той же транзакции, лениво в async его подгрузить нельзя.
        await session.refresh(batch)

        # Снимаем значения до commit: так результат не зависит от политики expire_on_commit.
        batch_id = batch.id
        loaded_at = batch.loaded_at
        await session.execute(
            insert(PlanOutputFact),
            [{**fact, "load_batch_id": batch_id} for fact in payload.facts],
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        # Страховочная ветка: все пять измерений и ресурс проверены выше, так что сюда можно
        # попасть только при рассинхроне (справочник изменился между чтением индекса и
        # вставкой). Детали БД — в лог: `exc.orig` на MS SQL несёт имя базы, схемы, таблицы и
        # констрейнта, и отдавать их в HTTP-ответ ни к чему.
        log.warning("Отказ записи плана по целостности БД: %s", exc.orig)
        raise LoadRejectedError(
            "Запись отклонена проверкой целостности БД: значение измерения отсутствует в "
            "справочнике либо кортеж измерений повторяется внутри версии. "
            "Загрузка отклонена целиком"
        ) from exc
    except Exception:
        await session.rollback()
        raise

    return LoadResult(
        load_batch_id=batch_id,
        loaded_at=loaded_at,
        loaded_by=payload.batch["loaded_by"],
        source_file=payload.batch["source_file"],
        param_year=payload.batch["param_year"],
        param_plan_kind=payload.batch["param_plan_kind"],
        as_of=payload.batch["as_of"],
        row_count=payload.batch["row_count"],
    )


def payload_to_jsonable(payload: WritePayload) -> dict[str, Any]:
    """Сериализовать нагрузку для golden-master: даты — ISO, `Decimal` — строкой.

    Строкой, а не float: `Decimal("100.00")` и `Decimal("100.0")` — разные значения ресурса
    (2 знака — часть контракта), и эталон обязан их различать.
    """

    def _value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, date):
            return value.isoformat()
        return value

    return {
        "batch": {key: _value(val) for key, val in payload.batch.items()},
        "facts": [{key: _value(val) for key, val in fact.items()} for fact in payload.facts],
    }
