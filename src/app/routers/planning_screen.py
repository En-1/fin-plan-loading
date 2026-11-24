"""Снимок операндов экрана «План выпуска» (Э2-1, UI-2.1) — один агрегирующий GET.

ФД 023 §13/спека §13: срез экрана собирается на ОДНОМ согласованном снимке операндов —
факты слепка захвата, действующие объявленные входы, базис и годовой планы отдаются одним
ответом, чтобы клиент не склеивал три чтения с тремя разными моментами. Формулы витрины
(ЕщеЗаяв, План новый, Плановый выпуск, балансы) считает КЛИЕНТ (REQ-4): сервер отдаёт
только операнды. Read-only: write-поверхность окна — существующий `POST /declared-inputs/load`
(019), новых write-эндпоинтов нет.

**Слепок-основа** — последний принятый `grain=summary` (порядок `(as_of, capture_id) DESC`,
канон `capture.queries.latest_capture_batches`); его `capture_id` несётся в ответе: «Сохранить»
(окно 025) привяжет версию плана именно к нему (F18). Захвата нет → `snapshot: null`,
остальные блоки пусты: экран честно показывает «нет витрины», а не нули.

**Факты** — суммы `mass_g` регистра захвата по `(направление × группа × месяц × вид)`;
`channel` перерабатывается в направление по Power Query (`specs/023-e2-design/sources/
PowerQuery.txt`, ФД §2). `ЗаяУтвД` — производный вид: сумма `ЗаяУтв` по строкам с видом
договора «Д»; общий `ЗаяУтв` не расщепляется (давалка — справочная строка поверх факта).
NULL-политика: отсутствующий операнд — ОТСУТСТВУЮЩАЯ запись («—» на экране), не 0.000.

**Фильтры PQ.** `Биром = 1` и «склад без „емонт"/„секц"» — фильтры АПСТРИМА (Power Query
ФинПлана до публикации): в регистре захвата этих колонок НЕТ (контракт §4.1 — 9 колонок
summary), повторно применить их сервис не может и не должен — данные приходят уже
отфильтрованными (расхождение с брифом REQ-2, ожидавшим фильтры в сервисе,
зафиксировано окном 024 и передано планирующему чату). `группа ≠ null` держит сам приём
захвата (обязательное поле у summary, контракт §4.1); фильтр в `_fact_sums` — защита от
прямого DML в обход контракта.

**Declared current** — действующие значения регистра входов (последняя строка полного
ключа, канон `declared_inputs.queries.current_value`): корректировки (`period =
request_period`) и переносы (оси различны). Направление входов — код справочника
`dict_plan_direction` (пишет UI через 019); соответствие кодов направлениям витрины —
предмет владельца, GET коды проходит как есть и не изобретает отображение.

**Базис** — «оперативный» план, привязанный к батчу выгрузки (`load_batch.capture_id`
заполнен, F18): последний по умолчанию, явный `basis_batch_id` — выбор версии из списка.
Список версий — для селекта экрана. **Годовой** — последний план «Годовой» (стр. 2
«Сравнение итогов»); годовой файл несёт несколько показателей — берётся последняя версия,
у которой строки «План выпуска» есть. Оба — строки `plan_output_fact` показателя
«План выпуска», мера `mass_g` (план пишет 2 знака, захват/входы — 3; витрина приводится
клиентом). Вычищенные версии (`rows_purged_at`) не отдают строки и не попадают в список
базиса (канон planning.queries: версия НЕПОЛНА — не отдавать).

Массы сериализуются СТРОКОЙ (канон «суммы строкой» — двоичное float теряет десятичную
точность раньше сравнения). Порядки везде полные: повторный запрос идентичен байт в байт.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.capture.models import GRAIN_SUMMARY, STATUS_ACCEPTED
from app.capture.queries import rows_are_hidden
from db.models import (
    AnalyticGroup,
    CaptureBatch,
    CaptureRow,
    DeclaredInputRow,
    LoadBatch,
    PlanOutputFact,
)
from db.session import get_session

router = APIRouter()

# --- PQ-маппинг channel → направление (PowerQuery.txt: ReplaceValue-цепочка) -----------------
#: Соответствие направлений ФД §2. Каналы, которых нет в таблице, проходят под своим
#: именем (правило «Казахстан, Е-ком — имена совпадают» — общий случай совпадения).
CHANNEL_TO_DIRECTION: dict[str, str] = {
    "ВЭД": "Клиенты ВЭД",
    "Сетевики+ТМ": "Клиенты Сетевики",
    "Суриков": "Клиенты ОСП",
    "Розн": "Розница",
    "Выст": "Остатки Выст",
    "ОСП": "Остатки ОСП",
    "Казахстан": "Казахстан",
    "Е-ком": "Е-ком",
}

#: Справочник направлений ответа — сам маппинг (соответствия), не перечень строк.
DIRECTION_REFERENCE: list[dict[str, str]] = [
    {"channel": channel, "name": name} for channel, name in CHANNEL_TO_DIRECTION.items()
]

#: Металл — производный группы (PQ: Text.Contains(Группа, "Серебро")).
SILVER = "Серебро"
GOLD = "Золото"

#: Виды фактов экрана (ФД §2): всё, что читает витрина. `Коррект` не входит (решение
#: 23.11 — не показывается и в ЕщеЗаяв не входит), `ОстаткиНепр`/`ОстатокПланов`/`СОстСУ` —
#: открытые пункты ФД §9, операндами экрана не объявлены. `ЗаяУтвД` в таблице нет —
#: производный от `ЗаяУтв` + вид договора «Д», собирается в `_fact_sums`.
FACT_SOURCE_CODES: tuple[str, ...] = (
    "ЗаяУтв",
    "ЗаяНеСогл",
    "Остатки",
    "ФактПлан",
    "ФактБрак",
)

#: Фиксированные параметры чтения планов: показатель «План выпуска», мера mass_g.
INDICATOR = "План выпуска"
PLAN_KIND_OPERATIONAL = "Оперативный"
PLAN_KIND_ANNUAL = "Годовой"

#: Селект базиса экрана — последние привязанные оперативные версии (реже — редкий
#: случай, обрабатываемый перезапросом с явным basis_batch_id).
BASIS_VERSIONS_LIMIT = 10

#: Горизонт окна: ≥1 и ≤12 (год); значение по умолчанию 4 — ФД §6.
HORIZON_MAX = 12

#: Шкала сумм: захват/входы — 3 знака (Numeric(18,3)), план-выпуск — 2 (Numeric(18,2)).
#: Квантование ЯВНОЕ: `SUM` на SQLite не держит масштаб, а ответ обязан быть одинаковым
#: на обоих диалектах (детерминизм повторного запроса — байт в байт).
GRAMS_3 = Decimal("0.001")
GRAMS_2 = Decimal("0.01")

#: Сумма мер захвата. qty_pcs витрине не нужен (§3 ФД: кортеж и меры — масса).
MASS = func.sum(CaptureRow.mass_g)


def _month_window(start: date, horizon: int) -> list[date]:
    """Месяцы окна от старта включительно: `start` — первый день месяца."""
    months: list[date] = []
    year, month = start.year, start.month
    for _ in range(horizon):
        months.append(date(year, month, 1))
        month += 1
        if month == 13:
            month, year = 1, year + 1
    return months


def _metal(group_name: str) -> str:
    return SILVER if SILVER in group_name else GOLD


def _batch_to_jsonable(batch: LoadBatch) -> dict[str, Any]:
    return {
        "load_batch_id": batch.id,
        "loaded_at": batch.loaded_at.isoformat(),
        "param_year": batch.param_year,
        "param_plan_kind": batch.param_plan_kind,
        "as_of": batch.as_of.isoformat() if batch.as_of else None,
        "source_file": batch.source_file,
        "capture_id": batch.capture_id,
    }


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _first_day_of_month_or_422(value: date, field: str) -> date:
    if value.day != 1:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{field}: месяц обязан начинаться первым днём, получено {value.isoformat()}",
        )
    return value


async def _latest_snapshot(session: AsyncSession) -> CaptureBatch | None:
    """Последний принятый слепок `summary` — основа среза (см. докстринг модуля)."""
    result = await session.execute(
        select(CaptureBatch)
        .where(
            CaptureBatch.grain == GRAIN_SUMMARY,
            CaptureBatch.status == STATUS_ACCEPTED,
        )
        .order_by(CaptureBatch.as_of.desc(), CaptureBatch.capture_id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _fact_sums(
    session: AsyncSession, capture_id: int, window: list[date]
) -> list[dict[str, Any]]:
    """Суммы фактов слепка по (направление × группа × месяц × вид), включая ЗаяУтвД.

    Группировка идёт по `channel` и флагу вида договора: `channel` → направление
    здесь же (маппинг PQ), `ЗаяУтв` расщепляется на общий итог и давалку — витрина
    читает оба вида, не зная о флаге строки.
    """
    rows = (
        await session.execute(
            select(
                CaptureRow.channel,
                CaptureRow.analytic_group_code,
                CaptureRow.source_code,
                CaptureRow.contract_type_d,
                CaptureRow.period,
                MASS,
            )
            .where(
                CaptureRow.capture_id == capture_id,
                CaptureRow.period.in_(window),
                CaptureRow.source_code.in_(FACT_SOURCE_CODES),
                # PQ: группа ≠ null — строки без группы не основание витрины.
                # Обязательность группы у summary держит приём захвата; фильтр здесь —
                # защита от прямого DML в обход контракта (и брак основания не ретейнится).
                CaptureRow.analytic_group_code.is_not(None),
            )
            .group_by(
                CaptureRow.channel,
                CaptureRow.analytic_group_code,
                CaptureRow.source_code,
                CaptureRow.contract_type_d,
                CaptureRow.period,
            )
        )
    ).all()

    # (направление, группа, месяц, вид) → сумма; ЗаяУтв накапливается без флага,
    # ЗаяУтвД — только по строкам с видом договора «Д».
    totals: dict[tuple[str, str, date, str], Decimal] = {}
    davalka: dict[tuple[str, str, date], Decimal] = {}
    for channel, group_code, source_code, contract_d, period, mass in rows:
        direction = CHANNEL_TO_DIRECTION.get(channel, channel)
        totals[(direction, group_code, period, source_code)] = (
            totals.get((direction, group_code, period, source_code), Decimal(0)) + mass
        )
        if source_code == "ЗаяУтв" and contract_d:
            key = (direction, group_code, period)
            davalka[key] = davalka.get(key, Decimal(0)) + mass

    facts = [
        {
            "direction": direction,
            "analytic_group_code": group_code,
            "period": period.isoformat(),
            "source_code": source_code,
            "mass_g": str(mass.quantize(GRAMS_3)),
        }
        for (direction, group_code, period, source_code), mass in totals.items()
    ]
    facts.extend(
        {
            "direction": direction,
            "analytic_group_code": group_code,
            "period": period.isoformat(),
            "source_code": "ЗаяУтвД",
            "mass_g": str(mass.quantize(GRAMS_3)),
        }
        for (direction, group_code, period), mass in davalka.items()
    )
    facts.sort(
        key=lambda item: (
            item["direction"],
            item["analytic_group_code"],
            item["period"],
            item["source_code"],
        )
    )
    return facts


async def _declared_current(
    session: AsyncSession, window: list[date]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Действующие входы окна: корректировки и переносы (последняя строка ключа).

    Правило «последняя» — max(batch_id) по полному ключу, канон
    `declared_inputs.queries.current_value`; здесь одним запросом, чтобы страница и
    total жили одним снимком (тот же приём, что `fetch_current`).
    """
    latest = (
        select(
            DeclaredInputRow.period,
            DeclaredInputRow.request_period,
            DeclaredInputRow.direction_code,
            DeclaredInputRow.analytic_group_code,
            func.max(DeclaredInputRow.batch_id).label("max_batch"),
        )
        .group_by(
            DeclaredInputRow.period,
            DeclaredInputRow.request_period,
            DeclaredInputRow.direction_code,
            DeclaredInputRow.analytic_group_code,
        )
        .subquery()
    )
    rows = (
        await session.execute(
            select(DeclaredInputRow)
            .join(
                latest,
                and_(
                    DeclaredInputRow.period == latest.c.period,
                    DeclaredInputRow.request_period == latest.c.request_period,
                    DeclaredInputRow.direction_code == latest.c.direction_code,
                    DeclaredInputRow.analytic_group_code
                    == latest.c.analytic_group_code,
                    DeclaredInputRow.batch_id == latest.c.max_batch,
                ),
            )
            .where(
                DeclaredInputRow.period.in_(window)
                | DeclaredInputRow.request_period.in_(window)
            )
        )
    ).scalars()

    corrections: list[dict[str, Any]] = []
    transfers: list[dict[str, Any]] = []
    for row in rows:
        if row.period == row.request_period:
            corrections.append(
                {
                    "direction_code": row.direction_code,
                    "analytic_group_code": row.analytic_group_code,
                    "period": row.period.isoformat(),
                    "mass_g": str(row.mass_g),
                }
            )
        else:
            transfers.append(
                {
                    "direction_code": row.direction_code,
                    "analytic_group_code": row.analytic_group_code,
                    "period": row.period.isoformat(),
                    "request_period": row.request_period.isoformat(),
                    "mass_g": str(row.mass_g),
                }
            )
    corrections.sort(
        key=lambda item: (
            item["direction_code"],
            item["analytic_group_code"],
            item["period"],
        )
    )
    transfers.sort(
        key=lambda item: (
            item["direction_code"],
            item["analytic_group_code"],
            item["period"],
            item["request_period"],
        )
    )
    return corrections, transfers


async def _plan_sums(
    session: AsyncSession, batch_id: int, window: list[date]
) -> list[dict[str, Any]]:
    """Массы плана показателя «План выпуска» по (направление × группа × месяц).

    Разрез витрины мельче плана (у плана 6 измерений — свёртка по виду договора
    здесь честная: давалка плана не справочная строка). NULL-масса не операнд:
    строка «Плана оборачиваемости»/дефект не попадает в срез.
    """
    rows = (
        await session.execute(
            select(
                PlanOutputFact.direction_code,
                PlanOutputFact.analytic_group_code,
                PlanOutputFact.period,
                func.sum(PlanOutputFact.mass_g),
            )
            .where(
                PlanOutputFact.load_batch_id == batch_id,
                PlanOutputFact.indicator_code == INDICATOR,
                PlanOutputFact.period.in_(window),
                PlanOutputFact.mass_g.is_not(None),
            )
            .group_by(
                PlanOutputFact.direction_code,
                PlanOutputFact.analytic_group_code,
                PlanOutputFact.period,
            )
        )
    ).all()
    return sorted(
        (
            {
                "direction_code": direction_code,
                "analytic_group_code": group_code,
                "period": period.isoformat(),
                "mass_g": str(mass.quantize(GRAMS_2)),
            }
            for direction_code, group_code, period, mass in rows
        ),
        key=lambda item: (
            item["direction_code"],
            item["analytic_group_code"],
            item["period"],
        ),
    )


async def _group_reference(
    session: AsyncSession,
    capture_id: int | None,
    facts: list[dict[str, Any]],
    declared: list[dict[str, Any]],
    transfers: list[dict[str, Any]],
    plans: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Справочник групп: словарь ∪ группы фактов (реестр принимает неизвестные коды).

    Имя — из словаря, если код известен (живое имя), иначе имя из фактов слепка
    (замороженное при захвате). Металл — производный имени (PQ).
    """
    names_from_dict: dict[str, str] = dict(
        (await session.execute(select(AnalyticGroup.code, AnalyticGroup.name))).all()
    )
    codes = {item["analytic_group_code"] for item in facts}
    codes.update(item["analytic_group_code"] for item in (*declared, *transfers, *plans))
    codes.update(names_from_dict)

    unknown = codes - names_from_dict.keys()
    names_from_capture: dict[str, str] = {}
    if unknown and capture_id is not None:
        # Неизвестные коды бывают только у фактов — то есть у строк ЭТОГО слепка:
        # ограничение по кластерному ключу вместо скана всех версий регистра.
        rows = (
            await session.execute(
                select(
                    CaptureRow.analytic_group_code, CaptureRow.analytic_group_name
                ).where(
                    CaptureRow.capture_id == capture_id,
                    CaptureRow.analytic_group_code.in_(unknown),
                )
            )
        ).all()
        names_from_capture = dict(rows)

    reference = []
    for code in sorted(codes):
        name = names_from_dict.get(code) or names_from_capture.get(code) or code
        reference.append({"code": code, "name": name, "metal": _metal(name)})
    return reference


async def _basis_versions(
    session: AsyncSession,
) -> list[LoadBatch]:
    """Оперативные версии, привязанные к батчу выгрузки, — от свежей к старым.

    Вычищенные (rows_purged_at) не предлагаются: селект базиса обязан предлагать только
    версии, чьи строки читаются (канон planning.queries: «версия НЕПОЛНА — не отдавать»).
    Показатель не фильтруем: «Оперативный» объявлен только для «План выпуска» (FR-020).
    """
    return list(
        (
            await session.execute(
                select(LoadBatch)
                .where(
                    LoadBatch.param_plan_kind == PLAN_KIND_OPERATIONAL,
                    LoadBatch.capture_id.is_not(None),
                    LoadBatch.rows_purged_at.is_(None),
                )
                .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
                .limit(BASIS_VERSIONS_LIMIT)
            )
        )
        .scalars()
        .all()
    )


async def _latest_annual_batch(session: AsyncSession) -> LoadBatch | None:
    """Последняя годовая версия, НЕСУЩАЯ «План выпуска» (стр. 2 «Год ФП»).

    Годовой файл несёт несколько показателей: последняя версия без «План выпуска»
    строк не операнд экрана — берётся последняя, у которой строки есть (EXISTS, а не
    JOIN — канон latest_load_batches, R6). Вычищенные версии не читаются.
    """
    has_indicator = (
        select(PlanOutputFact.id)
        .where(
            PlanOutputFact.load_batch_id == LoadBatch.id,
            PlanOutputFact.indicator_code == INDICATOR,
        )
        .exists()
    )
    result = await session.execute(
        select(LoadBatch)
        .where(
            LoadBatch.param_plan_kind == PLAN_KIND_ANNUAL,
            LoadBatch.rows_purged_at.is_(None),
            has_indicator,
        )
        .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


@router.get("/release-plan", response_model=None)
async def release_plan(
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
    start: date | None = Query(
        None, description="Месяц начала окна (первый день месяца); по умолчанию — текущий"
    ),
    horizon: int = Query(4, ge=1, le=HORIZON_MAX, description="Горизонт окна, месяцев"),
    basis_batch_id: int | None = Query(
        None, ge=1, description="Явная версия базиса (оперативный план)"
    ),
) -> dict[str, Any]:
    """Согласованный снимок операндов экрана «План выпуска» на окно (REQ-2)."""
    if start is None:
        start = _month_start(date.today())
    _first_day_of_month_or_422(start, "start")
    window = _month_window(start, horizon)

    snapshot = await _latest_snapshot(session)
    facts: list[dict[str, Any]] = []
    if snapshot is not None and not rows_are_hidden(snapshot):
        facts = await _fact_sums(session, snapshot.capture_id, window)

    corrections, transfers = await _declared_current(session, window)

    versions = await _basis_versions(session)
    selected: LoadBatch | None = versions[0] if versions else None
    if basis_batch_id is not None:
        found = (
            (
                await session.execute(
                    select(LoadBatch).where(LoadBatch.id == basis_batch_id)
                )
            )
            .scalars()
            .one_or_none()
        )
        if found is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"basis_batch_id {basis_batch_id}: версия плана не найдена",
            )
        if found.param_plan_kind != PLAN_KIND_OPERATIONAL:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"basis_batch_id {basis_batch_id}: базис обязан быть планом"
                f" «{PLAN_KIND_OPERATIONAL}», получен «{found.param_plan_kind}»",
            )
        selected = found

    # Канон planning.queries: вычищенная версия НЕПОЛНА — строки не отдаются, план пуст
    # («—» на экране), метаданные версии остаются в ответе.
    basis_plan: list[dict[str, Any]] = []
    if selected is not None and selected.rows_purged_at is None:
        basis_plan = await _plan_sums(session, selected.id, window)

    annual_batch = await _latest_annual_batch(session)
    annual_plan: list[dict[str, Any]] = []
    if annual_batch is not None:
        annual_plan = await _plan_sums(session, annual_batch.id, window)

    groups = await _group_reference(
        session,
        snapshot.capture_id if snapshot is not None else None,
        facts,
        corrections,
        transfers,
        [*basis_plan, *annual_plan],
    )

    return {
        "snapshot": (
            None
            if snapshot is None
            else {
                "capture_id": snapshot.capture_id,
                "as_of": snapshot.as_of.isoformat(),
                "row_count": snapshot.row_count,
                "grain": snapshot.grain,
            }
        ),
        "window": [month.isoformat() for month in window],
        "basis": {
            "selected": None if selected is None else _batch_to_jsonable(selected),
            "versions": [_batch_to_jsonable(batch) for batch in versions],
        },
        "annual_batch": (
            None if annual_batch is None else _batch_to_jsonable(annual_batch)
        ),
        "directions": DIRECTION_REFERENCE,
        "groups": groups,
        "facts": facts,
        "declared_current": corrections,
        "transfers": transfers,
        "basis_plan": basis_plan,
        "annual_plan": annual_plan,
    }
