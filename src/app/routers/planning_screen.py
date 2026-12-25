"""Снимок операндов экрана «План выпуска» (Э2-1/Э2-2) — один агрегирующий GET.

ФД 023 §13/спека §13: срез экрана собирается на ОДНОМ согласованном снимке операндов —
факты слепка захвата, действующие объявленные входы, базис и годовой планы отдаются одним
ответом, чтобы клиент не склеивал три чтения с тремя разными моментами. Формулы витрины
(ЕщеЗаяв, План новый, Плановый выпуск, балансы) считает КЛИЕНТ (REQ-4): сервер отдаёт
только операнды; ЗАПИСЬ версии (окно 027, Э2-2) пересчитывает те же формулы сервером —
`app.planning.formulas` — и пишет `POST /planning/versions` (роутер `plan_versions`).
Сам этот модуль остаётся read-only: write-поверхность входов — существующий
`POST /declared-inputs/load` (019), записи версий — отдельный роутер.

**Слепок-основа** — последний принятый `grain=summary` (порядок `(as_of, capture_id) DESC`,
канон `capture.queries.latest_capture_batches`); явный `capture_id`-параметр (окно 027, П.5)
выбирает слепок среза (селект ФД §2): несуществующий или не-`summary` — 422. Захвата нет →
`snapshot: null`, остальные блоки пусты: экран честно показывает «нет витрины», а не нули.
`captures` — список 5 последних слепков с счётчиком планов слепка (подсветка, П.5).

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
request_period`) и переносы (оси различны). Каждая строка несёт свой `batch_id` (окно 027,
П.5/П.6: фронт собирает набор входов версии и `reverts_batch_id` отката). Направление
входов — код справочника `dict_plan_direction` (пишет UI через 019); соответствие кодов
направлениям витрины — предмет владельца, GET коды проходит как есть и не изобретает
отображение.

**Scoped-выдача входов (035/П.4, модель «эталон — цепочка — факт», решения
владельца 16.12):** воспроизведение входов — от ЦЕПОЧКИ ВЕРСИЙ, не от пары. Селект
«Версия» (параметр `version_batch_id`; его отсутствие — дефолт «последняя сохранённая
под базисом», `version_is_new=true` — «— новая») определяет набор входов записи версии
(`plan_version_input`) — входы её пачек с перекрытием по max(batch_id) ВНУТРИ набора,
как в наборе записи; «— новая» → пусто (чистый лист). Пачки ТЕКУЩЕЙ пары (базис,
слепок) поверх набора версии — «правки между планами», живы при возврате к паре
(индикатор П.3, метка пары — аудит 032, семантика БД не меняется). Фронт не фильтрует
сам: семантика серверная. `unsaved_formations` — пары с входами, не вошедшими ни в
один набор версий.

**Базис** — «оперативный» план, привязанный к батчу выгрузки (`load_batch.capture_id`
заполнен, F18). **Список базисов (035/П.1) — только эталоны: согласованные экранные
версии (⬤) и файловые Excel-планы (заголовка экранной записи нет — «эталоны по
построению», пометка «файл»)**; черновики в списке НЕ показываются — доступны только как
«Версия» под своим базисом. Дефолт — последний согласованный ПО ВСЕМУ СПИСКУ (не в
пределах топ-5 — живой дефект 8 волны 035), согласованных нет — последний файловый;
дефолт гарантированно входит в выдачу селекта (release_plan дописывает его при
необходимости). Список — для селекта экрана: 5 последних (окно 027, П.2), записи несут
поля
экранной записи (`plan_status`/`plan_identity`/`plan_comment`, NULL у файловых). **Годовой** — последний план «Годовой» (стр. 2
«Сравнение итогов»); 031/П.2 — по ГОДУ МЕСЯЦА окна (`annual_batches`, не один latest:
переходящее окно читает годовые обоих своих годов); годовой файл несёт несколько
показателей — берётся последняя версия, у которой строки «План выпуска» есть. Оба — строки `plan_output_fact` показателя
«План выпуска», мера `mass_g` (план пишет 2 знака, захват/входы — 3; витрина приводится
клиентом). Вычищенные версии (`rows_purged_at`) не отдают строки и не попадают в список
базиса (канон planning.queries: версия НЕПОЛНА — не отдавать).

Массы сериализуются СТРОКОЙ (канон «суммы строкой» — двоичное float теряет десятичную
точность раньше сравнения). Порядки везде полные: повторный запрос идентичен байт в байт.
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.capture.models import GRAIN_SUMMARY, STATUS_ACCEPTED
from app.capture.queries import rows_are_hidden
from app.declared_inputs.models import DeclaredRejectedError
from app.planning.screen_version import (
    STATUS_AGREED as STATUS_PLAN_AGREED,
)
from app.planning.screen_version import (
    basis_repro_sums,
)
from app.planning.vitrine import (
    CHANNEL_TO_DIRECTION,
    DIRECTION_REFERENCE,
    FACT_SOURCE_CODES,
    GRAMS_2,
    GRAMS_3,
    INDICATOR,
    PLAN_KIND_OPERATIONAL,
    latest_annual_batch,
    metal_of,
)
from db.models import (
    AnalyticGroup,
    CaptureBatch,
    CaptureRow,
    DeclaredInputBatch,
    DeclaredInputRow,
    LoadBatch,
    PlanOutputFact,
    PlanVersion,
    PlanVersionInput,
    ScrapRate,
)
from db.session import get_session

router = APIRouter()

log = logging.getLogger("fin_plan.planning.screen")

#: Селект базиса экрана — последние привязанные оперативные версии (П.2 окна 027:
#: 5 записей для селекта — метка слепка-основы, дата, статус, комментарий, identity;
#: реже — редкий случай, обрабатываемый перезапросом с явным basis_batch_id).
BASIS_VERSIONS_LIMIT = 5

#: Селект слепка экрана (П.5 окна 027, ФД §2 «Управление срезом»): список последних
#: принятых `summary`-слепков с счётчиком планов, привязанных к слепку.
CAPTURES_LIMIT = 5

#: Горизонт окна: ≥1 и ≤12 (год); значение по умолчанию 4 — ФД §6.
HORIZON_MAX = 12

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


def _version_to_jsonable(
    batch: LoadBatch, version: PlanVersion | None
) -> dict[str, Any]:
    """Запись селекта базиса (П.2): метаданные версии + поля экранной записи.

    `plan_status`/`plan_identity`/`plan_comment` — NULL у файловых версий (заголовка
    экранной записи нет); селект фронта различает черновики и группирует по identity.
    """
    entry = _batch_to_jsonable(batch)
    entry["plan_version_id"] = version.id if version else None
    entry["plan_status"] = version.status if version else None
    entry["plan_identity"] = version.plan_identity if version else None
    entry["plan_comment"] = version.comment if version else None
    # 034/П.2: эталон версии — списки «версии под базисом» строятся по нему
    # (фронт и сервер сходятся на одном поле; файловые версии — NULL).
    entry["basis_batch_id"] = version.basis_batch_id if version else None
    return entry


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


async def _capture_list(session: AsyncSession) -> list[dict[str, Any]]:
    """Список слепков для селекта среза (П.5): 5 последних принятых `summary`.

    `plan_count` — счётчик планов, привязанных к слепку (подсветка слепков, по которым
    сохранены планы, ФД §2): считаем `load_batch` по `capture_id` — и файловые загрузки
    с меткой батча-основы (F18), и экранную запись версии (окно 027), которая создаёт
    `load_batch` той же привязкой. Скрытые очисткой строки — не признак «не показывать»:
    селект выбирает СЛЕПОК, а видимость его строк — отдельное правило `rows_are_hidden`.
    """
    captures = list(
        (
            await session.execute(
                select(CaptureBatch)
                .where(
                    CaptureBatch.grain == GRAIN_SUMMARY,
                    CaptureBatch.status == STATUS_ACCEPTED,
                )
                .order_by(CaptureBatch.as_of.desc(), CaptureBatch.capture_id.desc())
                .limit(CAPTURES_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    counts: dict[int, int] = {}
    if captures:
        rows = (
            await session.execute(
                select(LoadBatch.capture_id, func.count())
                .where(LoadBatch.capture_id.in_([c.capture_id for c in captures]))
                .group_by(LoadBatch.capture_id)
            )
        ).all()
        counts = {capture_id: int(total) for capture_id, total in rows}
    return [
        {
            "capture_id": capture.capture_id,
            "as_of": capture.as_of.isoformat(),
            "row_count": capture.row_count,
            "grain": capture.grain,
            "plan_count": counts.get(capture.capture_id, 0),
        }
        for capture in captures
    ]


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
    session: AsyncSession, window: list[date], batch_ids: set[int]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Действующие входы ФОРМИРОВАНИЯ окна: корректировки и переносы (032/П.2).

    Кандидаты — батчи scoped-выдачи (`_formation_batch_ids`: метка пары ∪ набор
    записи версии в коррекции); правило «последняя» — max(batch_id) по полному
    ключу, канон `declared_inputs.queries.current_value`, одним запросом, чтобы
    страница и total жили одним снимком (тот же приём, что `fetch_current`).
    «Последняя» считается ВНУТРИ формирования: фильтр пачек стоит в подзапросе
    `latest` (до `group_by`), поэтому чужая пачка с более свежей строкой того же
    ключа не гасит ключ своей пары — «последняя — в пределах формирования»
    (решение владельца 14.12: правка видна при возврате к паре). Пустые
    кандидаты — пустые списки: чистый старт формирования.
    """
    if not batch_ids:
        return [], []
    latest = (
        select(
            DeclaredInputRow.period,
            DeclaredInputRow.request_period,
            DeclaredInputRow.direction_code,
            DeclaredInputRow.analytic_group_code,
            func.max(DeclaredInputRow.batch_id).label("max_batch"),
        )
        # «Последняя» — В ПРЕДЕЛАХ формирования: фильтр пачек внутри
        # подзапроса (до group_by); глобальный max(batch_id) гасил бы ключ
        # чужой пачкой с более свежей строкой (review кр.1 must_fix).
        .where(DeclaredInputRow.batch_id.in_(batch_ids))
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
                | DeclaredInputRow.request_period.in_(window),
                DeclaredInputRow.batch_id.in_(batch_ids),
            )
        )
    ).scalars()

    corrections: list[dict[str, Any]] = []
    transfers: list[dict[str, Any]] = []
    for row in rows:
        if row.period == row.request_period:
            corrections.append(
                {
                    "batch_id": row.batch_id,
                    "direction_code": row.direction_code,
                    "analytic_group_code": row.analytic_group_code,
                    "period": row.period.isoformat(),
                    "mass_g": str(row.mass_g),
                }
            )
        else:
            transfers.append(
                {
                    "batch_id": row.batch_id,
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


async def _formation_batch_ids(
    session: AsyncSession,
    selected: LoadBatch | None,
    snapshot: CaptureBatch | None,
    version_batch_id: int | None,
) -> set[int]:
    """Батчи-кандидаты scoped-выдачи входов формирования (035/П.4, REQ-4).

    Воспроизведение — от ВЫБРАННОЙ ВЕРСИИ (`version_batch_id` — запись цепочки
    под базисом): набор входов ЕЁ записи (`plan_version_input`), БЕЗ условия
    «слепок = основе версии» — строгость v8 снята решением 16.12, смена слепка
    НЕ меняет воспроизведение. Поверх набора — пачки ТЕКУЩЕЙ пары (базис,
    слепок): метка 032 жива (аудит), «правки между планами» видны при возврате
    к паре. Перекрытие ключей — max(batch_id) ВНУТРИ объединения
    (`_declared_current`, как в наборе записи). `version_batch_id=None` —
    только пачки пары (ранний контур без селекта «Версии»); «— новая» сюда не
    доходит — пусто решается в `release_plan` (чистый лист).
    """
    if selected is None or snapshot is None:
        return set()
    ids = set(
        (
            await session.execute(
                select(DeclaredInputBatch.id).where(
                    DeclaredInputBatch.basis_batch_id == selected.id,
                    DeclaredInputBatch.capture_id == snapshot.capture_id,
                )
            )
        ).scalars()
    )
    if version_batch_id is not None:
        version = await session.scalar(
            select(PlanVersion).where(PlanVersion.load_batch_id == version_batch_id)
        )
        if version is not None:
            ids |= set(
                (
                    await session.execute(
                        select(PlanVersionInput.declared_batch_id).where(
                            PlanVersionInput.version_id == version.id
                        )
                    )
                ).scalars()
            )
    return ids


async def _unsaved_formations(session: AsyncSession) -> list[dict[str, Any]]:
    """Пары с несохранёнными входами (032/П.3): индикатор экрана.

    Пачка с меткой, не вошедшая НИ В ОДИН набор версий (`plan_version_input`) —
    «правки между планами»: записаны после последнего «Сохранить» и не
    зафиксированы версией. Пары свежими первыми (max(batch_id) DESC): индикатор
    ведёт к самой свежей паре одним кликом.
    """
    in_versions = select(PlanVersionInput.declared_batch_id).distinct()
    rows = (
        await session.execute(
            select(
                DeclaredInputBatch.basis_batch_id,
                DeclaredInputBatch.capture_id,
                func.max(DeclaredInputBatch.id),
            )
            .where(
                DeclaredInputBatch.basis_batch_id.is_not(None),
                DeclaredInputBatch.capture_id.is_not(None),
                DeclaredInputBatch.id.not_in(in_versions),
            )
            .group_by(
                DeclaredInputBatch.basis_batch_id,
                DeclaredInputBatch.capture_id,
            )
            .order_by(func.max(DeclaredInputBatch.id).desc())
        )
    ).all()
    return [
        {"basis_batch_id": basis, "capture_id": capture} for basis, capture, _ in rows
    ]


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
        reference.append({"code": code, "name": name, "metal": metal_of(name)})
    return reference


async def _basis_versions(
    session: AsyncSession,
) -> list[tuple[LoadBatch, PlanVersion | None]]:
    """Оперативные версии (пары «батч + заголовок экранной записи») — от свежей к старым.

    Вычищенные (rows_purged_at) не предлагаются: селект базиса обязан предлагать только
    версии, чьи строки читаются (канон planning.queries: «версия НЕПОЛНА — не отдавать»).
    Показатель не фильтруем: «Оперативный» объявлен только для «План выпуска» (FR-020).
    Заголовок `PlanVersion` — LEFT JOIN: файловые версии его не имеют (NULL-поля статуса/
    identity/комментария — селект фронта помечает их «файл»), экранные (окно 027) —
    имеют. П.2: список несёт метку слепка-основы, дату, статус, комментарий, identity —
    поля для селекта базиса.

    **035/П.1: список — только эталоны** (согласованные записи ⬤ + файловые планы);
    черновики НЕ показываются (доступны как «Версия» под своим базисом — живой дефект 7:
    записанная версия «создала новый базис»). Топ-5 — размер селекта; дефолт ищется
    ОТДЕЛЬНО по всему списку и дописывается в выдачу, если вне топ-5 (`_default_basis`).
    """
    return list(
        (
            await session.execute(
                select(LoadBatch, PlanVersion)
                .outerjoin(PlanVersion, PlanVersion.load_batch_id == LoadBatch.id)
                .where(
                    LoadBatch.param_plan_kind == PLAN_KIND_OPERATIONAL,
                    LoadBatch.capture_id.is_not(None),
                    LoadBatch.rows_purged_at.is_(None),
                    or_(
                        PlanVersion.id.is_(None),
                        PlanVersion.status == STATUS_PLAN_AGREED,
                    ),
                )
                .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
                .limit(BASIS_VERSIONS_LIMIT)
            )
        )
        .all()
    )


async def _versions_under(
    session: AsyncSession, selected: LoadBatch | None
) -> list[tuple[LoadBatch, PlanVersion]]:
    """Рабочие версии ПОД выбранным эталоном (034/П.2): `basis_batch_id` = ему.

    Это список селекта «Версия» (плюс строка «— новая» на фронте): дефолт —
    последняя сохранённая, сюда переключает stale-диалог. Заголовок обязателен
    (только экранные записи несут эталон), строки живы (вычищенная версия
    неполна — канон planning.queries). Свежие сверху, лимит паритетен
    `BASIS_VERSIONS_LIMIT`.
    """
    if selected is None:
        return []
    return list(
        (
            await session.execute(
                select(LoadBatch, PlanVersion)
                .join(PlanVersion, PlanVersion.load_batch_id == LoadBatch.id)
                .where(
                    PlanVersion.basis_batch_id == selected.id,
                    LoadBatch.rows_purged_at.is_(None),
                )
                .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
                .limit(BASIS_VERSIONS_LIMIT)
            )
        )
        .all()
    )


async def _default_basis(session: AsyncSession) -> LoadBatch | None:
    """Дефолт эталона (035/П.1): последний согласованный ПО ВСЕМУ списку.

    Согласованных нет — последний ФАЙЛОВЫЙ (эталоны по построению); ни тех ни
    других — None (эталона нет). Поиск — отдельным запросом БЕЗ лимита, не в
    пределах топ-5 выдачи селекта: живой дефект 8 (16.12) — согласованный
    эталон выпал из топ-5 (свежие записи сверху), дефолт «не нашёлся» при
    переоткрытии. Дефолт обязан быть в селекте: `release_plan` дописывает его
    в `versions`, когда тот вне топ-5. Черновики эталоном не бывают (список
    их не показывает вовсе — фильтр `_basis_versions`).
    """
    agreed = (
        (
            await session.execute(
                select(LoadBatch)
                .join(PlanVersion, PlanVersion.load_batch_id == LoadBatch.id)
                .where(
                    LoadBatch.param_plan_kind == PLAN_KIND_OPERATIONAL,
                    LoadBatch.capture_id.is_not(None),
                    LoadBatch.rows_purged_at.is_(None),
                    PlanVersion.status == STATUS_PLAN_AGREED,
                )
                .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if agreed is not None:
        return agreed
    return (
        (
            await session.execute(
                select(LoadBatch)
                .outerjoin(PlanVersion, PlanVersion.load_batch_id == LoadBatch.id)
                .where(
                    LoadBatch.param_plan_kind == PLAN_KIND_OPERATIONAL,
                    LoadBatch.capture_id.is_not(None),
                    LoadBatch.rows_purged_at.is_(None),
                    PlanVersion.id.is_(None),
                )
                .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def _latest_version_under(session: AsyncSession, basis_id: int) -> int | None:
    """Последняя сохранённая версия ПОД базисом (035/П.2): дефолт селекта «Версия».

    Порядок — тот же, что `_versions_under` (loaded_at DESC, id DESC); вычищенная
    версия неполна (канон planning.queries) и дефолтом не бывает. Нет версий —
    None («— новая», чистый лист).
    """
    row = (
        await session.execute(
            select(PlanVersion.load_batch_id)
            .join(LoadBatch, PlanVersion.load_batch_id == LoadBatch.id)
            .where(
                PlanVersion.basis_batch_id == basis_id,
                LoadBatch.rows_purged_at.is_(None),
            )
            .order_by(LoadBatch.loaded_at.desc(), LoadBatch.id.desc())
            .limit(1)
        )
    ).first()
    return row[0] if row is not None else None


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
    capture_id: int | None = Query(
        None, ge=1, description="Селект слепка-основы; по умолчанию — последний"
    ),
    version_batch_id: int | None = Query(
        None,
        ge=1,
        description=(
            "Селект «Версия» (035/П.4): запись цепочки под базисом — набор входов"
            " ЕЁ записи; отсутствие — дефолт «последняя сохранённая под базисом»"
        ),
    ),
    version_is_new: bool = Query(
        False,
        description=(
            "«— новая» (035/П.2, чистый лист): набор входов версии НЕ"
            " воспроизводится — пусто"
        ),
    ),
) -> dict[str, Any]:
    """Согласованный снимок операндов экрана «План выпуска» на окно (REQ-2).

    П.5 окна 027: `capture_id` собирает снимок от указанного слепка (селект среза
    ФД §2); несуществующий или не-`summary` — 422. `captures` — список для селекта
    (5 последних, с счётчиком планов слепка). 035/П.4: `version_batch_id`/
    `version_is_new` — селект «Версии»: scoped-выдача входов от ЦЕПОЧКИ ВЕРСИЙ
    (набор входов выбранной записи версии), не от пары. 033/REQ-2: `basis_repro` —
    итогы ВОСПРОИЗВЕДЕНИЯ базиса за пересечение (второй расчёт снимка).
    """
    if start is None:
        start = _month_start(date.today())
    _first_day_of_month_or_422(start, "start")
    window = _month_window(start, horizon)

    snapshot = await _latest_snapshot(session)
    if capture_id is not None:
        found = (
            (
                await session.execute(
                    select(CaptureBatch).where(CaptureBatch.capture_id == capture_id)
                )
            )
            .scalars()
            .one_or_none()
        )
        if found is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"capture_id {capture_id}: слепок не найден (capture_batch)",
            )
        if found.grain != GRAIN_SUMMARY:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"capture_id {capture_id}: селект слепка — только зерно"
                f" «{GRAIN_SUMMARY}», получено «{found.grain}»",
            )
        snapshot = found
    facts: list[dict[str, Any]] = []
    if snapshot is not None and not rows_are_hidden(snapshot):
        facts = await _fact_sums(session, snapshot.capture_id, window)

    versions = await _basis_versions(session)
    # 035/П.1: дефолт эталона — последний согласованный ВСЕГО списка (нет —
    # последний файловый; черновики эталоном не бывают). Поиск вне топ-5.
    selected: LoadBatch | None = None
    if basis_batch_id is None:
        selected = await _default_basis(session)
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
    # 035/П.1: дефолт обязан быть в селекте даже вне топ-5 (дефект 8): запись
    # дописывается в выдачу версий, если выдача её не содержит.
    if selected is not None and all(batch.id != selected.id for batch, _ in versions):
        header = await session.scalar(
            select(PlanVersion).where(PlanVersion.load_batch_id == selected.id)
        )
        versions.append((selected, header))

    # 035/П.4: scoped-воспроизведение входов — от ВЫБРАННОЙ ВЕРСИИ («— новая» —
    # пусто, чистый лист; отсутствие селекта — дефолт «последняя сохранённая под
    # базисом», нет версий → «— новая»). Поверх набора — пачки текущей пары
    # (метка 032 жива). Кандидаты определяются от выбранного базиса (валидация
    # выше), поэтому входы читаются после него.
    version_id = version_batch_id
    fresh_start = version_is_new
    if not fresh_start and version_id is None and selected is not None:
        version_id = await _latest_version_under(session, selected.id)
        if version_id is None:
            fresh_start = True  # нет версий под базисом → «— новая» (П.2)
    formation_ids: set[int] = (
        set()
        if fresh_start
        else await _formation_batch_ids(session, selected, snapshot, version_id)
    )
    corrections, transfers = await _declared_current(session, window, formation_ids)

    # Канон planning.queries: вычищенная версия НЕПОЛНА — строки не отдаются, план пуст
    # («—» на экране), метаданные версии остаются в ответе.
    basis_plan: list[dict[str, Any]] = []
    if selected is not None and selected.rows_purged_at is None:
        basis_plan = await _plan_sums(session, selected.id, window)

    # 033/REQ-2: Δвыпуска/Δзаказов за пересечение — базис воспроизводится
    # ВТОРЫМ расчётом снимка (load_operands от ЕГО операндов → compute_rollup,
    # `basis_repro_sums`); блок — рядом с basis_plan. Пересечение = месяцы
    # окна с плановыми строками базиса (basis_plan уже читается по окну).
    # Воспроизведение — вспомогательный расчёт: смерть его операндов (слепок
    # базиса вычищен, справочник потерял код) НЕ роняет снимок — блок пуст,
    # Δ на экране «—» (как «Изм от» без базиса), причина — в логе.
    basis_repro: list[dict[str, Any]] | None = None
    basis_repro_pairs: list[dict[str, Any]] | None = None
    if basis_plan:
        try:
            repro = await basis_repro_sums(
                session,
                basis_batch=selected,
                months=tuple(window),
                basis_months=frozenset(
                    date.fromisoformat(row["period"]) for row in basis_plan
                ),
            )
        except DeclaredRejectedError as error:
            log.warning(
                "basis_repro: воспроизведение базиса %s отклонено: %s",
                selected.id if selected is not None else None,
                error,
            )
            repro = None
        if repro is not None:
            basis_repro = [
                {
                    "direction_code": direction,
                    "pv": str(repro.pv[direction].quantize(GRAMS_2)),
                    "pn": str(repro.pn[direction].quantize(GRAMS_2)),
                }
                for direction in sorted(repro.pv)
            ]
            # 038/REQ-1 (П.1): разрез пар «направление × группа» — числа строк
            # групп в блоке «Выпуск»; золото в сумме = итогу направления (П.2),
            # серебро — справочно. Живёт и гаснет вместе с basis_repro.
            basis_repro_pairs = [
                {
                    "direction_code": pair.direction,
                    "analytic_group_code": pair.group,
                    "pv": str(pair.pv.quantize(GRAMS_2)),
                    "pn": str(pair.pn.quantize(GRAMS_2)),
                }
                for pair in repro.pairs
            ]

    # 031/П.2: годовой — ПО ГОДУ МЕСЯЦА окна (не «один latest на всё окно»):
    # переходящее окно ноя-26…фев-27 читает годовой-2026 для 2026-месяцев и
    # годовой-2027 для 2027-месяцев. Ответ — список батчей по годам окна и
    # единый annual_plan (строки обоих годов, окно уже режет их по месяцам);
    # прежнее поле annual_batch (один батч) снято СОЗНАННО: единственный батч
    # не выражает двухгодовой подбор — совместимость не держим (потребитель один —
    # экран Э2, фронт обновлён тем же окном).
    annual_batches: list[LoadBatch] = []
    annual_plan: list[dict[str, Any]] = []
    for year in sorted({month.year for month in window}):
        annual = await latest_annual_batch(session, year=year)
        if annual is None:
            continue
        annual_batches.append(annual)
        annual_plan.extend(await _plan_sums(session, annual.id, window))
    annual_plan.sort(
        key=lambda item: (
            item["direction_code"],
            item["analytic_group_code"],
            item["period"],
        )
    )

    groups = await _group_reference(
        session,
        snapshot.capture_id if snapshot is not None else None,
        facts,
        corrections,
        transfers,
        [*basis_plan, *annual_plan],
    )

    # 033/REQ-3+REQ-4 (review к.1, must_fix): ставки «% планового брака» — в
    # снимок. Читается ЦЕЛИКОМ, как в load_operands (screen_version.py): фронт
    # считает рабочее значение брака тем же справочником, что и сервер при
    # записи, — инвариант «экран = запись». Код группы → строка Decimal в
    # масштабе колонки («0.0500»); отсутствие кода = 0% (NULL-политика фронта).
    scrap_rates: dict[str, str] = {
        code: str(rate)
        for code, rate in (
            await session.execute(
                select(ScrapRate.analytic_group_code, ScrapRate.rate)
            )
        ).all()
    }

    captures = await _capture_list(session)
    unsaved_formations = await _unsaved_formations(session)
    versions_under = await _versions_under(session, selected)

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
        "captures": captures,
        "window": [month.isoformat() for month in window],
        "basis": {
            "selected": None if selected is None else _batch_to_jsonable(selected),
            "versions": [_version_to_jsonable(batch, version) for batch, version in versions],
            # 034/П.2: рабочие версии под эталоном — список селекта «Версия».
            "versions_under": [
                _version_to_jsonable(batch, version)
                for batch, version in versions_under
            ],
        },
        "annual_batches": [
            _batch_to_jsonable(batch) for batch in annual_batches
        ],
        "directions": DIRECTION_REFERENCE,
        "groups": groups,
        # 033/REQ-3+REQ-4: справочник «% планового брака» — код группы → доля
        # строкой («0.0500» = 5%); питает рабочее значение брака на фронте.
        "scrap_rates": scrap_rates,
        "facts": facts,
        "declared_current": corrections,
        "transfers": transfers,
        "unsaved_formations": unsaved_formations,
        "basis_plan": basis_plan,
        # 033/REQ-2: итоги воспроизведения базиса за пересечение по
        # направлениям (pv — «Расчётный выпуск» базиса, pn — Σ ПланНовый);
        # null — воспроизведения нет: базиса/пересечения нет либо операнды
        # мертвы (деградация блока, не снимка).
        "basis_repro": basis_repro,
        # 038/REQ-1: разрез пар воспроизведения (direction_code,
        # analytic_group_code, pv, pn); null — вместе с basis_repro.
        "basis_repro_pairs": basis_repro_pairs,
        "annual_plan": annual_plan,
    }
