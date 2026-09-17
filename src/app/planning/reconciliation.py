"""Сверка загруженного плана выпуска с исходным Excel (F5).

Единственный write-путь остаётся у F4 (`writer.py`) — этот модуль ТОЛЬКО ЧИТАЕТ регистр
(`plan_output_fact`) и журнал (`load_batch`); ничего не создаёт, не изменяет и не удаляет
(specs/004-sverka-s-istochnikom/spec.md, FR-011/FR-013). Знает про SQLAlchemy, но НЕ про
FastAPI/HTTP — веб-адаптер `app/routers/plan_output.py`, как `writer.py` в F4.

Три проверки (FR-003…FR-009):
  1. построчно — каждый листовой факт источника ↔ строка ТЕКУЩЕЙ версии регистра, точное равенство;
  2. контрольные суммы — отброшенные агрегаты источника («ИТОГ», подытоги, столбец «Год») против
     пересчитанных сумм регистра, с допуском на накопленную ошибку округления;
  3. число строк источника ↔ `load_batch.row_count` проверяемой версии.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.planning import measures, queries
from app.planning.models import AggregateScope, PlanOutputRow, SourceAggregate
from app.planning.parser import PlanKind, extract_source_aggregates, parse_plan_output
from app.planning.writer import DimensionIndex, load_dimension_index
from db.models import LoadBatch, PlanOutputFact

#: Параметры допуска контрольной суммы живут ПО МЕРЕ в `measures.MEASURE_TOLERANCE` (F9.1) —
#: там же обоснование чисел (`0.005` = половина шага округления до 2 знаков, `0.01` — минимум для
#: агрегатов с малым числом слагаемых; Clarifications spec.md, data-model.md §4). Локальных копий
#: здесь нет намеренно: правка копии не меняла бы поведение, но выглядела бы как смена допуска.

_LISTING_LIMIT = 10


@dataclass(eq=False)
class ReconciliationNotFoundError(Exception):
    """Проверяемая версия загрузки (`load_batch_id`) не найдена — 404, до попытки разбора файла."""

    message: str

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


@dataclass(eq=False)
class ReconciliationRejectedError(Exception):
    """Детерминированный отказ сверки целиком: файл не проходит те же проверки, что при загрузке
    (несопоставленная метка измерения) — FR-014 spec.md. Аналог `writer.LoadRejectedError`, но со
    словом «Сверка» в сообщении: пользователь должен видеть, какая операция отклонена.
    """

    message: str

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


class ReconciliationPurgedError(ReconciliationRejectedError):
    """Строки версии удалены (или удаляются) — сверять файл не с чем (F10).

    Подкласс `ReconciliationRejectedError` НАМЕРЕННО: роутер перехватывает этот тип РАНЬШЕ общей
    ветки и отдаёт `409` (конфликт с состоянием версии, а не «запрос не той формы»). Но если новый
    обработчик когда-нибудь забудет его перехватить, сработает существующая ветка `400` — понятный
    отказ, а не `500`. Тот же приём безопасного исхода по умолчанию, что `confirm=False` у удаления.
    """


@dataclass(frozen=True, slots=True)
class RegistryRow:
    """Срез строки текущей версии регистра, нужный сверке — не ORM-объект.

    `contract_type_code` (F9.1) входит в ключ индексации: без него вторая строка, отличающаяся
    только видом договора, ПЕРЕЗАПИСАЛА бы первую в словаре (`dict[key] = value`), и сверка
    сравнивала бы источник не с тем, с чем думает.

    F9.2: все четыре меры — `Decimal | None`, как в самом регистре (не только масса): показатель
    строки определяет, какие из них заполнены (`measures.BLOCK_LAYOUT_MEASURE` для блочных
    раскладок, все три для «Плана продаж»). F11.1: пятая мера `mass_fine_g` — та же схема.
    """

    period: date
    direction_code: str
    analytic_group_code: str
    contract_type_code: str
    mass_g: Decimal | None
    revenue: Decimal | None
    margin: Decimal | None
    turnover_months: Decimal | None
    mass_fine_g: Decimal | None = None


@dataclass(frozen=True, slots=True)
class RowDiscrepancy:
    """Построчное расхождение источник → регистр (data-model.md §5.2).

    Обратное направление (строка регистра без пары в источнике) не проверяется — append-only
    модель допускает, что «текущий план» содержит строки из более ранних версий по кортежам,
    отсутствующим в новом файле (см. plan.md, решение 4).

    F9.2: `measure_code` называет, КАКАЯ мера расходится — строка «Плана продаж» несёт до трёх
    мер одновременно, и без этого поля два независимых расхождения (масса и маржа одной и той же
    строки) неотличимы одно от другого в отчёте.
    """

    kind: str  # "missing_in_registry" | "value_mismatch"
    sheet: str | None
    row: int | None
    column: str | None
    period: date
    direction_code: str
    analytic_group_code: str
    measure_code: str
    expected: Decimal
    actual: Decimal | None
    delta: Decimal | None


@dataclass(frozen=True, slots=True)
class AggregateCheck:
    """Проверка одной контрольной суммы (data-model.md §5.3). Присутствует в отчёте ВСЕГДА —
    включая случаи `within_tolerance = True` (FR-008: не молчать о проверках в пределах допуска).
    """

    label: str
    sheet: str
    row: int
    column: str
    scope: AggregateScope
    expected: Decimal
    actual: Decimal
    delta: Decimal
    tolerance: Decimal
    within_tolerance: bool


@dataclass(frozen=True, slots=True)
class RowCountCheck:
    source_count: int
    load_batch_row_count: int
    match: bool


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    load_batch_id: int
    param_year: int
    param_plan_kind: str
    status: str  # "match" | "discrepancies_found"
    row_count: RowCountCheck
    row_discrepancies: list[RowDiscrepancy] = field(default_factory=list)
    aggregate_checks: list[AggregateCheck] = field(default_factory=list)


def tolerance(n_terms: int, measure_code: str = measures.MASS) -> Decimal:
    """Допуск контрольной суммы меры: `max(минимум, цена_знака × N)` (data-model.md §4).

    `N` — число листовых фактов ИСТОЧНИКА (не регистра), см. `_n_terms_for_scope` и
    specs/004-sverka-s-istochnikom/research.md §R4 — иначе пропавшая строка регистра уменьшала бы
    `N` и вместе с ним допуск ровно тогда, когда данных не хватает.

    F9.1: параметры берутся ПО МЕРЕ. Сегодня они совпадают у всех четырёх мер, и это стоит
    сказать прямо, а не выдавать за разные правила: `0.005` — половина шага округления до
    2 знаков, а шаг у граммов, рублей и месяцев одинаков. Раздельное объявление нужно затем,
    чтобы смена точности ОДНОЙ меры не поменяла молча допуск остальных.
    """
    minimum, per_term = measures.MEASURE_TOLERANCE[measure_code]
    return max(minimum, per_term * n_terms)


async def fetch_load_batch_or_404(session: AsyncSession, load_batch_id: int) -> LoadBatch:
    batch = await session.get(LoadBatch, load_batch_id)
    if batch is None:
        raise ReconciliationNotFoundError(f"Версия загрузки с id={load_batch_id} не найдена")
    return batch


async def fetch_current_registry_rows(
    session: AsyncSession,
    *,
    plan_kind_code: str,
    year: int,
    indicator_code: str,
    allowed_measures: frozenset[str],
) -> list[RegistryRow]:
    """Текущая версия регистра (`max(loaded_at)`), отфильтрованная под параметры проверяемой версии.

    F9.2: `indicator_code` — показатель ПРОВЕРЯЕМОЙ версии (определяется `run_reconciliation` из
    строк регистра этой версии, не параметром запроса, research.md R7), не всегда «План выпуска».
    `allowed_measures` — объявленные показателю меры (`DimensionIndex.measures_by_indicator`);
    INV-5, ослабленное F9.2 для показателей с несколькими мерами (spec.md FR-022, Clarifications
    Q6, `writer._measure_problems`), гарантирует не «все объявленные меры заполнены», а «хотя бы
    одна из них» — здесь та же формула: строка без единой из своих мер нарушает инвариант (это не
    плановый факт), частично заполненная — нет.
    """
    current = queries.current_plan_statement().subquery()
    statement = select(
        current.c.period,
        current.c.direction_code,
        current.c.analytic_group_code,
        current.c.contract_type_code,
        current.c.mass_g,
        current.c.revenue,
        current.c.margin,
        current.c.turnover_months,
        current.c.mass_fine_g,
    ).where(
        current.c.plan_kind_code == plan_kind_code,
        current.c.indicator_code == indicator_code,
        current.c.period >= date(year, 1, 1),
        # Верхняя граница — ИСКЛЮЧАЮЩАЯ, начало следующего года, а не «31 декабря» и тем более не
        # «1 декабря»: блочные раскладки нормализуют период к 1-му числу месяца (день всегда 01),
        # но плоская раскладка продаж (F9.2) сохраняет день из данных как есть (Clarifications
        # Q1) — `<= date(year, 12, 1)` молча вырезал бы из сверки любую строку продаж со 2 по
        # 31 декабря: не структурный отказ, а правдоподобный на вид отчёт «строки нет в
        # регистре», хотя она там есть (найдено третьим прогоном /speckit-verify).
        current.c.period < date(year + 1, 1, 1),
    )
    result = await session.execute(statement)
    rows = result.all()
    without_any_measure = sum(
        1 for row in rows if not any(getattr(row, code) is not None for code in allowed_measures)
    )
    if without_any_measure:
        raise ReconciliationRejectedError(
            f"В текущей версии регистра {without_any_measure} строк «{indicator_code}» без "
            "единой из объявленных ему мер: нарушен инвариант «строка несёт хотя бы одну "
            "объявленную для показателя меру». Сверка отклонена целиком"
        )
    return [
        RegistryRow(
            period=row.period,
            direction_code=row.direction_code,
            analytic_group_code=row.analytic_group_code,
            contract_type_code=row.contract_type_code,
            mass_g=row.mass_g,
            revenue=row.revenue,
            margin=row.margin,
            turnover_months=row.turnover_months,
            mass_fine_g=row.mass_fine_g,
        )
        for row in rows
    ]


def _listed(values: Iterable[str]) -> str:
    items = sorted(set(values))
    head = ", ".join(f"«{v}»" for v in items[:_LISTING_LIMIT])
    rest = len(items) - _LISTING_LIMIT
    return f"{head} и ещё {rest}" if rest > 0 else head


def validate_dimensions(
    rows: Sequence[PlanOutputRow],
    aggregates: Sequence[SourceAggregate],
    dimensions: DimensionIndex,
) -> None:
    """Проверить ссылочную целостность измерений — ТЕМ ЖЕ индексом и ТЕМ ЖЕ правилом (точное
    посимвольное сравнение, reject-don't-map), что `writer.build_write_payload` при загрузке
    (research.md R6). Объекты НЕ изменяет: перевод метки группы в код зеркала делается лениво, на
    месте сравнения (`_group_code`) — так отчёт показывает читателю ИСХОДНУЮ метку из Excel, а не
    внутренний код регистра.

    Raises:
        ReconciliationRejectedError: несопоставленная метка хотя бы одного измерения — сверка
            отклоняется целиком, без частичного отчёта (FR-014).
    """
    unknown_groups: set[str] = set()
    unknown_directions: set[str] = set()

    for row in rows:
        if row.analytic_group_code not in dimensions.analytic_group:
            unknown_groups.add(row.analytic_group_code)
        if row.direction_code not in dimensions.directions:
            unknown_directions.add(row.direction_code)
    for agg in aggregates:
        group = agg.scope.analytic_group_code
        if group is not None and group not in dimensions.analytic_group:
            unknown_groups.add(group)
        direction = agg.scope.direction_code
        if direction is not None and direction not in dimensions.directions:
            unknown_directions.add(direction)

    problems = []
    if unknown_groups:
        problems.append(f"Аналитические группы не найдены в справочнике: {_listed(unknown_groups)}")
    if unknown_directions:
        problems.append(f"Направления не найдены в справочнике: {_listed(unknown_directions)}")
    if problems:
        raise ReconciliationRejectedError(
            "; ".join(problems) + ". Сверка отклонена целиком (reject-don't-map)"
        )


def build_registry_index(
    rows: Sequence[RegistryRow],
) -> dict[tuple[date, str, str, str], dict[str, Decimal]]:
    """Индекс `(period, direction_code, analytic_group_code, contract_type_code) → {код меры:
    значение}` (F9.2: раньше — только `mass_g`, теперь строка может нести несколько мер сразу,
    «План продаж»).

    Вид договора в ключе с F9.1 (см. докстринг `RegistryRow`): без него две строки, различающиеся
    только им, схлопнулись бы в одну запись словаря молча.
    """
    return {
        (
            row.period,
            row.direction_code,
            row.analytic_group_code,
            row.contract_type_code,
        ): {
            code: value
            for code in measures.MEASURE_CODES
            if (value := getattr(row, code)) is not None
        }
        for row in rows
    }


def compare_leaf_rows(
    source_rows: Sequence[PlanOutputRow],
    registry_index: Mapping[tuple[date, str, str, str], Mapping[str, Decimal]],
    group_index: Mapping[str, str],
) -> list[RowDiscrepancy]:
    """Построчная сверка источник → регистр, точное равенство (FR-003/FR-004/FR-005).

    F9.2: сравниваются МЕРЫ, ПРИСУТСТВУЮЩИЕ в строке источника (`measures.measure_values`), а не
    жёстко `mass_g` — строка «Плана продаж» может нести до трёх мер одновременно, каждая сверяется
    независимо (`RowDiscrepancy.measure_code`).

    `group_index` (имя → код зеркала) переводит метку источника в код регистра ТОЛЬКО для поиска
    по `registry_index`; в самом расхождении координаты и метка измерения — как в Excel-файле
    (`group_index` предполагается уже проверенным `validate_dimensions` — здесь не перехватывается
    `KeyError`).
    """
    discrepancies: list[RowDiscrepancy] = []
    for row in source_rows:
        # Источник без разреза по виду договора описывает планы под покупателя — тот же дефолт,
        # что подставляет запись (`writer`), иначе сверка искала бы строку по другому ключу,
        # чем тот, под которым она записана.
        key = (
            row.period,
            row.direction_code,
            group_index[row.analytic_group_code],
            row.contract_type_code or measures.DEFAULT_CONTRACT_TYPE,
        )
        actual_measures = registry_index.get(key)
        for measure_code, expected in measures.measure_values(row).items():
            actual = actual_measures.get(measure_code) if actual_measures is not None else None
            if actual is None:
                discrepancies.append(
                    RowDiscrepancy(
                        kind="missing_in_registry",
                        sheet=row.sheet,
                        row=row.row,
                        column=row.column,
                        period=row.period,
                        direction_code=row.direction_code,
                        analytic_group_code=row.analytic_group_code,
                        measure_code=measure_code,
                        expected=expected,
                        actual=None,
                        delta=None,
                    )
                )
            elif actual != expected:
                discrepancies.append(
                    RowDiscrepancy(
                        kind="value_mismatch",
                        sheet=row.sheet,
                        row=row.row,
                        column=row.column,
                        period=row.period,
                        direction_code=row.direction_code,
                        analytic_group_code=row.analytic_group_code,
                        measure_code=measure_code,
                        expected=expected,
                        actual=actual,
                        delta=actual - expected,
                    )
                )
    return discrepancies


def _matches_scope(dims: tuple[date, str, str], scope: AggregateScope) -> bool:
    period, direction_code, analytic_group_code = dims
    return (
        (scope.period is None or scope.period == period)
        and (scope.direction_code is None or scope.direction_code == direction_code)
        and (scope.analytic_group_code is None or scope.analytic_group_code == analytic_group_code)
    )


def _registry_scope(scope: AggregateScope, group_index: Mapping[str, str]) -> AggregateScope:
    """`scope` с меткой группы, переведённой в код регистра — для фильтрации `RegistryRow`."""
    if scope.analytic_group_code is None:
        return scope
    return replace(scope, analytic_group_code=group_index[scope.analytic_group_code])


def compute_aggregate_checks(
    aggregates: Sequence[SourceAggregate],
    source_rows: Sequence[PlanOutputRow],
    registry_rows: Sequence[RegistryRow],
    group_index: Mapping[str, str],
    *,
    indicator: str,
) -> list[AggregateCheck]:
    """Пересчитать контрольные суммы регистра и сравнить с агрегатами источника, с допуском
    (FR-006/FR-007/FR-008; формула — data-model.md §3/§4, research.md R3/R4).

    F9.2: суммируется мера, объявленная показателю блочной раскладки
    (`measures.BLOCK_LAYOUT_MEASURE`) — масса для «Плана выпуска»/«Плана остатков», месяцы для
    «Плана оборачиваемости» (агрегат «Год»/подытог для неё — СУММА месяцев, контроль чтения ячеек,
    не бизнес-величина, `contracts/reconciliation-by-measure.md` §3). Показатели без объявленной
    блочной меры (сегодня — «План продаж») не имеют строк-агрегатов в источнике вовсе
    (`extract_source_aggregates` возвращает `[]`), поэтому `aggregates` в этом случае и так пуст;
    защита ниже — на случай рассинхрона, а не штатный путь.

    `n_terms` считается по `source_rows` СО СВОИМИ (не переведёнными) метками — сравнение с
    `agg.scope` корректно без перевода, т.к. обе стороны из источника; `actual` считается по
    `registry_rows` (коды) — фильтр берёт `_registry_scope` (см. research.md R4: N не должен
    падать вместе с пропавшими строками регистра).
    """
    measure_code = measures.BLOCK_LAYOUT_MEASURE.get(indicator)
    if measure_code is None or not aggregates:
        return []

    checks: list[AggregateCheck] = []
    for agg in aggregates:
        registry_scope = _registry_scope(agg.scope, group_index)
        actual = sum(
            (
                value
                for row in registry_rows
                if _matches_scope(
                    (row.period, row.direction_code, row.analytic_group_code), registry_scope
                )
                and (value := getattr(row, measure_code)) is not None
            ),
            start=Decimal("0"),
        )
        n_terms = sum(
            1
            for row in source_rows
            if _matches_scope((row.period, row.direction_code, row.analytic_group_code), agg.scope)
        )
        tol = tolerance(n_terms, measure_code=measure_code)
        delta = actual - agg.expected_value
        checks.append(
            AggregateCheck(
                label=agg.label,
                sheet=agg.sheet,
                row=agg.row,
                column=agg.column,
                scope=agg.scope,
                expected=agg.expected_value,
                actual=actual,
                delta=delta,
                tolerance=tol,
                within_tolerance=abs(delta) <= tol,
            )
        )
    return checks


def check_row_count(source_count: int, load_batch: LoadBatch) -> RowCountCheck:
    """Число листовых фактов источника ↔ `load_batch.row_count` (FR-009)."""
    return RowCountCheck(
        source_count=source_count,
        load_batch_row_count=load_batch.row_count,
        match=source_count == load_batch.row_count,
    )


async def _batch_indicator(session: AsyncSession, load_batch_id: int) -> str:
    """Показатель проверяемой версии — из уже вставленных строк, БЕЗ новой колонки в `load_batch`
    (F9.2, research.md R7). Одна загрузка несёт ровно один показатель по построению
    (`writer.build_write_payload` кладёт единый `indicator_code` во все строки файла); ноль или
    больше одного различных значений — сигнал рассинхрона данных, не штатный случай.
    """
    result = await session.execute(
        select(PlanOutputFact.indicator_code)
        .where(PlanOutputFact.load_batch_id == load_batch_id)
        .distinct()
    )
    values = result.scalars().all()
    if len(values) != 1:
        raise ReconciliationRejectedError(
            f"Версия загрузки id={load_batch_id} ссылается на несогласованный набор "
            f"показателей ({len(values)} различных значений) — сверка отклонена целиком"
        )
    return values[0]


async def run_reconciliation(
    session: AsyncSession, *, load_batch_id: int, file_bytes: bytes
) -> ReconciliationReport:
    """Собрать полный отчёт о сверке — единственная точка вызова со стороны роутера.

    Порядок: найти версию (404) → определить её показатель из строк регистра (F9.2) → разобрать
    файл её параметрами (`ParsingError` — как при загрузке) → проверить измерения
    (`ReconciliationRejectedError`) → прочитать текущий регистр → три проверки → итоговый
    `status`. НЕ пишет в БД (FR-011).
    """
    batch = await fetch_load_batch_or_404(session, load_batch_id)
    if batch.rows_purged_at is not None:
        # F10, найдено гейтом `/speckit-review` (M1). Сверка очищенной версии обязана отказывать
        # ЯВНО, а не выдавать правдоподобный отчёт. Без этой проверки было два неверных исхода, и
        # оба хуже отказа: у полностью очищенной версии `_batch_indicator` не находил ни одной
        # строки и говорил «версия ссылается на несогласованный набор показателей (0 различных
        # значений)» — оператор искал бы рассинхрон данных там, где его нет; у версии, которая
        # ОЧИЩАЕТСЯ (отметка стоит, часть строк ещё есть), сверка сравнивала бы файл с частично
        # разрушенным регистром и выдавала отчёт о расхождениях без указания причины. Ровно то
        # «неполное как полное», против которого написана F10, только на другом пути чтения.
        raise ReconciliationPurgedError(
            f"Строки версии {load_batch_id} удалены ({batch.rows_purged_at.isoformat()}): "
            "сверка невозможна — сравнивать файл не с чем"
        )
    # `param_plan_kind` пришёл из БД как `str` (колонка `Unicode`), но значение гарантированно
    # одно из двух литералов — их же писал `/load` через ту же валидацию формы (FastAPI `Literal`).
    plan_kind = cast(PlanKind, batch.param_plan_kind)
    indicator = await _batch_indicator(session, batch.id)

    source_rows, _meta = parse_plan_output(
        file_bytes,
        plan_kind=plan_kind,
        year=batch.param_year,
        source_file=batch.source_file,
        indicator=indicator,
    )
    aggregates = extract_source_aggregates(
        file_bytes, plan_kind=plan_kind, year=batch.param_year, indicator=indicator
    )

    dimensions = await load_dimension_index(session)
    validate_dimensions(source_rows, aggregates, dimensions)

    allowed_measures = dimensions.measures_by_indicator.get(indicator, frozenset())
    if not allowed_measures:
        # Отличаем «объявления нет вовсе» (справочник `plan_indicator_measure` не накатан или
        # подчищен) от «строки регистра без единой меры» — `fetch_current_registry_rows` не
        # различила бы эти две причины и дала бы то же сообщение «без единой из объявленных мер»,
        # хотя причина другая (найдено `/speckit-review`; на записи то же различие уже есть,
        # `writer.build_write_payload`, `indicators_without_measures`).
        raise ReconciliationRejectedError(
            f"Для показателя «{indicator}» не объявлено ни одной меры (plan_indicator_measure): "
            "сверка невозможна"
        )
    registry_rows = await fetch_current_registry_rows(
        session,
        plan_kind_code=batch.param_plan_kind,
        year=batch.param_year,
        indicator_code=indicator,
        allowed_measures=allowed_measures,
    )
    registry_index = build_registry_index(registry_rows)

    row_discrepancies = compare_leaf_rows(
        source_rows, registry_index, dimensions.analytic_group
    )
    aggregate_checks = compute_aggregate_checks(
        aggregates, source_rows, registry_rows, dimensions.analytic_group, indicator=indicator
    )
    row_count = check_row_count(len(source_rows), batch)

    status = "match"
    if (
        row_discrepancies
        or not row_count.match
        or any(not check.within_tolerance for check in aggregate_checks)
    ):
        status = "discrepancies_found"

    return ReconciliationReport(
        load_batch_id=batch.id,
        param_year=batch.param_year,
        param_plan_kind=batch.param_plan_kind,
        status=status,
        row_count=row_count,
        row_discrepancies=row_discrepancies,
        aggregate_checks=aggregate_checks,
    )


def report_to_jsonable(report: ReconciliationReport) -> dict[str, Any]:
    """Сериализовать отчёт для HTTP-ответа: даты — ISO, `Decimal` — строкой (как
    `writer.payload_to_jsonable` — точность 2 знаков не должна размываться float-представлением JSON).
    """

    def _value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, date):
            return value.isoformat()
        return value

    def _scope(scope: AggregateScope) -> dict[str, Any]:
        return {
            "period": _value(scope.period),
            "direction_code": scope.direction_code,
            "analytic_group_code": scope.analytic_group_code,
        }

    return {
        "load_batch_id": report.load_batch_id,
        "param_year": report.param_year,
        "param_plan_kind": report.param_plan_kind,
        "status": report.status,
        "row_count": {
            "source_count": report.row_count.source_count,
            "load_batch_row_count": report.row_count.load_batch_row_count,
            "match": report.row_count.match,
        },
        "row_discrepancies": [
            {
                "kind": d.kind,
                "sheet": d.sheet,
                "row": d.row,
                "column": d.column,
                "period": _value(d.period),
                "direction_code": d.direction_code,
                "analytic_group_code": d.analytic_group_code,
                "measure_code": d.measure_code,
                "expected": _value(d.expected),
                "actual": _value(d.actual),
                "delta": _value(d.delta),
            }
            for d in report.row_discrepancies
        ],
        "aggregate_checks": [
            {
                "label": c.label,
                "sheet": c.sheet,
                "row": c.row,
                "column": c.column,
                "scope": _scope(c.scope),
                "expected": _value(c.expected),
                "actual": _value(c.actual),
                "delta": _value(c.delta),
                "tolerance": _value(c.tolerance),
                "within_tolerance": c.within_tolerance,
            }
            for c in report.aggregate_checks
        ],
    }


__all__ = [
    "AggregateCheck",
    "ReconciliationNotFoundError",
    "ReconciliationPurgedError",
    "ReconciliationRejectedError",
    "ReconciliationReport",
    "RegistryRow",
    "RowCountCheck",
    "RowDiscrepancy",
    "build_registry_index",
    "check_row_count",
    "compare_leaf_rows",
    "compute_aggregate_checks",
    "fetch_current_registry_rows",
    "fetch_load_batch_or_404",
    "report_to_jsonable",
    "run_reconciliation",
    "tolerance",
    "validate_dimensions",
]
