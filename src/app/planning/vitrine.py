"""Общие константы витрины экрана «План выпуска» (Э2) — один канон для чтения и записи.

Читающий путь (`app.routers.planning_screen`, Э2-1) и пишущий (`app.planning.screen_version`,
Э2-2/окно 027) обязаны делить ОДИН канон: PQ-маппинг каналов, виды фактов ФД §2, шкалы мер
и правило последней годовой версии. Дублирование канона в двух модулях — второй источник
правды, который расходится молча. Модуль — домен: знает SQLAlchemy, НЕ знает FastAPI/HTTP.

`VITRINE_NAME_TO_CODE`/`VITRINE_CODE_TO_NAME` — соответствие «имя направления витрины ↔
код справочника `dict_plan_direction`» (тот же канон, что несёт фронт в
`web/src/plan/model.ts` — зеркало PQ; соответствие — предмет владельца, ФД §2).
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import LoadBatch, PlanOutputFact

# --- PQ-маппинг channel → направление (PowerQuery.txt: ReplaceValue-цепочка) ---------------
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

#: Имя направления витрины → код справочника (запись входов/версий; Р-8, ФД §2).
VITRINE_NAME_TO_CODE: dict[str, str] = {
    "Клиенты ВЭД": "ВЭД",
    "Клиенты Сетевики": "Сети",
    "Клиенты ОСП": "ОПТ заявки",
    "Розница": "Розница",
    "Е-ком": "Е-ком",
    "Казахстан": "Казахстан",
    "Остатки ОСП": "ОПТ остатки",
    "Остатки Выст": "ОСП",
}

#: Код справочника → имя направления витрины (обратный канон).
VITRINE_CODE_TO_NAME: dict[str, str] = {
    code: name for name, code in VITRINE_NAME_TO_CODE.items()
}

#: Металл — производный группы (PQ: Text.Contains(Группа, "Серебро")).
SILVER = "Серебро"
GOLD = "Золото"


def metal_of(group_name: str) -> str:
    return SILVER if SILVER in group_name else GOLD


#: Виды фактов экрана (ФД §2): всё, что читает витрина. `Коррект` не входит (решение
#: 23.11 — не показывается и в ЕщеЗаяв не входит), `ОстаткиНепр`/`ОстатокПланов`/`СОстСУ` —
#: открытые пункты ФД §9, операндами экрана не объявлены. `ЗаяУтвД` в таблице нет —
#: производный от `ЗаяУтв` + вид договора «Д».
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

#: Шкала сумм: захват/входы — 3 знака (Numeric(18,3)), план-выпуск — 2 (Numeric(18,2)).
#: Квантование ЯВНОЕ: `SUM` на SQLite не держит масштаб, а ответ обязан быть одинаковым
#: на обоих диалектах (детерминизм повторного запроса — байт в байт).
GRAMS_3 = Decimal("0.001")
GRAMS_2 = Decimal("0.01")


async def latest_annual_batch(session: AsyncSession) -> LoadBatch | None:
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
