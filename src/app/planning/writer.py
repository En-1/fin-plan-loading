"""Запись версии плана в регистр (F4; шестое измерение и меры — F9.1).

Единственный путь записи в `plan_output_fact`/`load_batch` (принцип II). Модуль знает про
SQLAlchemy, но НЕ про FastAPI/HTTP: веб-адаптер — `app/routers/plan_output.py`. Такое деление
позволяет проверять запись и отказы без HTTP-слоя и переиспользовать логику в F6 (автозагрузка).

Гарантии принципа III (NON-NEGOTIABLE):
  - транзакционность: строки регистра и запись журнала пишутся одной транзакцией «всё или ничего»;
  - append-only: прежние версии не изменяются, каждая загрузка добавляет новую;
  - идемпотентность версии: UNIQUE(load_batch_id + 6 измерений) не даёт дублей внутри версии;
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

from app.planning import measures
from app.planning.layouts import INDICATOR_CODE
from app.planning.models import BatchMeta, PlanOutputRow
from db.models import (
    AnalyticGroup,
    LoadBatch,
    PlanContractType,
    PlanDirection,
    PlanIndicator,
    PlanIndicatorMeasure,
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
    #: Сколько строк получили вид договора по умолчанию (источник его не несёт). Не часть
    #: записи — свидетельство для аудита (INV-6): без него «дефолт применён» неотличимо от
    #: «в файле честно было „С покупателем“». В golden-master не входит по той же причине,
    #: по которой в нём нет `load_batch_id`: это не содержимое версии.
    defaults_applied: int = 0
    #: F9.2: сколько строк несут отрицательную маржу (плановый убыток акции/промо, диапазон
    #: расширен `measures.MEASURE_RANGE[MARGIN]`). Не претензия — факт для аудита загрузки
    #: (Clarifications Q3, specs/011/spec.md FR-021), тем же приёмом, что `defaults_applied`.
    negative_margin_rows: int = 0


@dataclass(frozen=True, slots=True)
class DimensionIndex:
    """Снимок справочников измерений и объявления мер — вход валидации перед записью.

    Проверять ВСЕ шесть измерений в приложении, а не полагаться на FK и длину колонки:
    FK-отказ даёт понятное сообщение только случайно, а метка длиннее NVARCHAR(50) на MS SQL
    вообще обернулась бы `DataError` (не `IntegrityError`) — то есть 500 вместо
    детерминированного 400 (FR-005, принцип IV). FK остаётся страховкой, а не механизмом.

    `measures_by_indicator` — объявление «показатель → допустимые меры» (F9.1), прочитанное из
    `plan_indicator_measure`. Правило живёт ДАННЫМИ: показатель есть в самой строке, поэтому
    проверить «строка несёт ровно свои меры» стоит дёшево, а без проверки правило однажды
    нарушается молча (строка «Плана остатков» с выручкой нигде не падает).
    """

    analytic_group: Mapping[str, str]  # наименование → код зеркала
    indicators: frozenset[str]
    plan_kinds: frozenset[str]
    directions: frozenset[str]
    # Без значений по умолчанию: снимок без вида договора или без объявления мер — это дефект
    # вызывающего кода, и он должен быть виден при сборке индекса, а не в виде отказа загрузки.
    contract_types: frozenset[str]
    measures_by_indicator: Mapping[str, frozenset[str]]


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
    # F18: метка батча-основы, записанная в `load_batch.capture_id`; None — файл метки не нёс.
    capture_id: int | None
    row_count: int
    #: F9.3: донести факт до ТЕЛА ответа `/load` (аудит в лог уже есть — этот же счётчик, см.
    #: `WritePayload.negative_margin_rows`). Дефолт — существующие вызовы (если появятся) не ломаются.
    negative_margin_rows: int = 0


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


def _measure_problems(
    row: PlanOutputRow,
    allowed: frozenset[str] | None,
) -> tuple[set[str], set[str], dict[str, set[str]], dict[str, set[str]]]:
    """Претензии к мерам одной строки: (лишние, недостающие, вне диапазона, точнее 2 знаков).

    Правило INV-5, ОСЛАБЛЕНО F9.2 для показателей с НЕСКОЛЬКИМИ объявленными мерами: строка НЕ
    ИМЕЕТ ПРАВА нести ни одной лишней меры (лишняя мера отдаёт потребителю число, которого у
    показателя не бывает, например выручку у плана остатков), но из объявленных ей достаточно
    нести ХОТЯ БЫ ОДНУ, не обязательно все. Для показателя с ЕДИНСТВЕННОЙ объявленной мерой это
    условие эквивалентно прежнему «мера обязана присутствовать» — поведение показателей F9.1
    (План выпуска/План остатков/План оборачиваемости) не меняется. Для «Плана продаж» (три
    объявленные меры) строка с частично заполненными мерами (например, без выручки) — валидные
    данные источника (FR-009 specs/011-raskladki-po-pokazatelyu/spec.md: пустая ячейка меры =
    мера отсутствует, а не 0), а не дефект: отказ нужен только когда строка не несёт НИ ОДНОЙ из
    объявленных ей мер — тогда это строка без единого планового значения, и её присутствие в
    файле уже подозрительно.

    `allowed is None` означает «у показателя не объявлено ни одной меры»: запись невозможна —
    иначе «объявления нет» толковалось бы как «разрешено всё», то есть отсутствие правила
    работало бы как самое слабое правило.
    """
    present = measures.measure_values(row)
    out_of_range: dict[str, set[str]] = {}
    too_precise: dict[str, set[str]] = {}
    for code, value in present.items():
        if not measures.is_within_range(code, value):
            out_of_range.setdefault(code, set()).add(f"{_row_key(row)} = {value}")
        elif value.as_tuple().exponent < -2:
            # `elif`, а не `if`: `Decimal("NaN").as_tuple().exponent` это строка `"n"`, и
            # сравнение с числом бросило бы `TypeError` (500 вместо 400). Нечисло не проходит
            # проверку диапазона выше, поэтому сюда не доходит. Цена — при значении, которое и
            # вне диапазона, и с тремя знаками, оператор увидит первую претензию, не обе.
            # DECIMAL(…,2) округлил бы третий знак МОЛЧА, изменив значение уже после приёма.
            too_precise.setdefault(code, set()).add(f"{_row_key(row)} = {value}")

    if allowed is None:
        return set(), set(), out_of_range, too_precise

    extra = {measures.MEASURE_LABEL[code] for code in present.keys() - allowed}
    # F9.2: «недостающая» претензия — только когда присутствующих мер и объявленных не пересекается
    # ВООБЩЕ (ни одной из своих мер); частичное покрытие (1 из 3 у «Плана продаж») — не претензия.
    if present.keys() & allowed:
        missing: set[str] = set()
    else:
        missing = {measures.MEASURE_LABEL[code] for code in allowed}
    return extra, missing, out_of_range, too_precise


def _fineness_problems(row: PlanOutputRow) -> tuple[set[str], set[str]]:
    """Претензии к паре (масса, масса в чистоте) одной строки «Плана выпуска» (F11.1,
    specs/014-mass-fine-measure/research.md R5) — межмерная проверка (два поля ОДНОЙ строки), которую
    `measures.MEASURE_RANGE` (одномерная, без сведения о соседнем поле) выразить не может.

    Возвращает (без_массы, вне_диапазона). Нижняя граница (`mass_fine_g < 0`) уже отклоняется
    родовой проверкой диапазона (`_measure_problems`, `measures.MEASURE_RANGE[MASS_FINE]`) — здесь
    не дублируется, чтобы один дефект не порождал два сообщения. Мера, не связанная с «Планом
    выпуска», и пустая мера — не претензия: `mass_fine_g` заполняется ТОЛЬКО вместе с массой
    (действующее заключение F11, раздел 10.1), поэтому активна только при её присутствии.
    """
    if row.indicator_code != INDICATOR_CODE or row.mass_fine_g is None:
        return set(), set()
    if row.mass_g is None:
        return {f"{_row_key(row)} = {row.mass_fine_g}"}, set()
    if row.mass_fine_g > row.mass_g:
        return set(), {
            f"{_row_key(row)}: масса в чистоте {row.mass_fine_g} больше массы {row.mass_g}"
        }
    return set(), set()


def build_write_payload(
    rows: Sequence[PlanOutputRow],
    meta: BatchMeta,
    *,
    loaded_by: str,
    dimensions: DimensionIndex,
    as_of_override: date | None = None,
) -> WritePayload:
    """Собрать нагрузку на запись из payload парсера. Чистая функция: без БД, без времени.

    Проверяет все шесть измерений и меры ДО обращения к БД и собирает ВСЕ претензии разом,
    чтобы оператор увидел полный список дефектов источника за одну попытку (чинить источник по
    одной строке за загрузку — столько попыток, сколько дефектов).

    Вид договора, не заданный источником, замещается `measures.DEFAULT_CONTRACT_TYPE`; число
    таких строк возвращается в `WritePayload.defaults_applied`, чтобы вызывающий записал факт
    подстановки в журнал (INV-6): иначе «дефолт применён» неотличимо от «в файле честно было
    „С покупателем“».

    Raises:
        LoadRejectedError: файл без плановых значений, значение измерения вне справочника,
            мера не объявлена для показателя (или объявленная отсутствует), значение меры вне
            допустимого диапазона либо точнее 2 знаков.
    """
    if not rows:
        raise LoadRejectedError("Файл не содержит ни одного планового значения")

    facts: list[dict[str, Any]] = []
    unknown: dict[str, set[str]] = {
        "Аналитические группы": set(),
        "Направления": set(),
        "Показатели": set(),
        "Виды плана": set(),
        "Виды договора": set(),
    }
    out_of_range: dict[str, set[str]] = {}
    too_precise: dict[str, set[str]] = {}
    extra_measures: dict[str, set[str]] = {}
    missing_measures: dict[str, set[str]] = {}
    indicators_without_measures: set[str] = set()
    defaults_applied = 0
    negative_margin_rows = 0
    fine_without_mass: set[str] = set()
    fine_exceeds_mass: set[str] = set()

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

        if row.contract_type_code is None:
            contract_type = measures.DEFAULT_CONTRACT_TYPE
            defaults_applied += 1
        else:
            contract_type = row.contract_type_code
        # Сверяется и ПОДСТАВЛЕННОЕ значение: если справочник не содержит дефолта (не накатана
        # миграция, значение удалено), отказ должен быть детерминированным «нет в справочнике»,
        # а не `IntegrityError` из драйвера, то есть 500 вместо 400 (принцип IV).
        if contract_type not in dimensions.contract_types:
            unknown["Виды договора"].add(contract_type)

        allowed = dimensions.measures_by_indicator.get(row.indicator_code)
        if allowed is None and row.indicator_code in dimensions.indicators:
            indicators_without_measures.add(row.indicator_code)
        extra, missing, bad_range, bad_scale = _measure_problems(row, allowed)
        # F9.2: маржа принимает отрицательные значения (measures.MEASURE_RANGE) — это не
        # претензия к диапазону, а факт для аудита (INV-6-подобная гарантия: подстановка/факт
        # обязан быть виден, Clarifications Q3 specs/011/spec.md). Считаем независимо от
        # претензий к другим полям строки — если загрузка в итоге отклонена, счётчик не уйдёт
        # никуда дальше `raise` ниже.
        if row.margin is not None and row.margin < 0:
            negative_margin_rows += 1
        if extra:
            extra_measures.setdefault(row.indicator_code, set()).update(extra)
        if missing:
            missing_measures.setdefault(row.indicator_code, set()).update(missing)
        for code, coords in bad_range.items():
            out_of_range.setdefault(code, set()).update(coords)
        for code, coords in bad_scale.items():
            too_precise.setdefault(code, set()).update(coords)
        without_mass, exceeds_mass = _fineness_problems(row)
        fine_without_mass.update(without_mass)
        fine_exceeds_mass.update(exceeds_mass)

        if group_code is None:
            continue
        facts.append(
            {
                "period": row.period,
                "indicator_code": row.indicator_code,
                "plan_kind_code": row.plan_kind_code,
                "direction_code": row.direction_code,
                "analytic_group_code": group_code,
                "contract_type_code": contract_type,
                # Меры перечисляются ПО `measures.MEASURE_CODES`, а не поимённо: при хардкоде
                # новая мера, добавленная в объявление, стала бы требоваться валидацией и при
                # этом не записывалась бы — расхождение, которое не падает.
                **{code: getattr(row, code) for code in measures.MEASURE_CODES},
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
    for indicator in sorted(indicators_without_measures):
        problems.append(
            f"Для показателя «{indicator}» не объявлено ни одной меры "
            "(plan_indicator_measure): записать его строки нельзя"
        )
    for indicator, labels in sorted(extra_measures.items()):
        problems.append(
            f"Показатель «{indicator}» не несёт меры {_listed(labels)} — они не объявлены "
            "для него"
        )
    for indicator, labels in sorted(missing_measures.items()):
        # После ослабления INV-5 (F9.2) `missing` наступает ТОЛЬКО когда нет ни одной из
        # объявленных мер сразу (см. `_measure_problems`) — формулировка не должна читаться как
        # «нужны все перечисленные», иначе оператор многомерного показателя решит, что не хватает
        # только части мер, и станет заполнять их по одной (найдено `/speckit-review`).
        problems.append(
            f"У показателя «{indicator}» строка не несёт ни одной из объявленных ему мер "
            f"(нужна хотя бы одна): {_listed(labels)}"
        )
    for code in measures.MEASURE_CODES:
        if coords := out_of_range.get(code):
            low, high = measures.MEASURE_RANGE[code]
            problems.append(
                f"{measures.MEASURE_LABEL[code]} вне допустимого диапазона {low}…{high}: "
                f"{_listed(coords)}"
            )
    for code in measures.MEASURE_CODES:
        if coords := too_precise.get(code):
            problems.append(
                f"{measures.MEASURE_LABEL[code]}: более 2 знаков после запятой "
                f"(DECIMAL(…,2) округлил бы значение молча): {_listed(coords)}"
            )
    if fine_without_mass:
        problems.append(f"Масса в чистоте без массы в той же строке: {_listed(fine_without_mass)}")
    if fine_exceeds_mass:
        problems.append(f"Масса в чистоте больше массы в той же строке: {_listed(fine_exceeds_mass)}")
    if problems:
        raise LoadRejectedError("; ".join(problems) + ". Загрузка отклонена целиком")

    batch = {
        "loaded_by": loaded_by[:_LOADED_BY_MAX],
        "source_file": _normalize_source_file(meta.source_file),
        "param_year": meta.param_year,
        "param_plan_kind": meta.param_plan_kind,
        # Явный параметр перекрывает дату из файла «На ДД.ММ» (Clarifications Q4).
        "as_of": as_of_override if as_of_override is not None else meta.as_of,
        # F18: метка батча-основы из служебной строки файла; None (метки нет) пишется как NULL —
        # не ноль и не сентинел. Существование слепка проверяет приём ДО этой функции
        # (routers/plan_output), здесь значение уже доверенное.
        "capture_id": meta.capture_id,
        "row_count": len(facts),
        "status": STATUS_SUCCEEDED,
    }
    return WritePayload(
        batch=batch,
        facts=facts,
        defaults_applied=defaults_applied,
        negative_margin_rows=negative_margin_rows,
    )


def _row_key(row: PlanOutputRow) -> str:
    """Человекочитаемая координата строки payload — в терминах измерений, не ячеек Excel.

    Вид договора попадает в координату только когда он задан источником: у раскладок без разреза
    он одинаков у всех строк и лишь удлинял бы сообщение, а у раскладки С разрезом (план продаж)
    без него две строки-соседки выглядели бы как одна и та же координата.
    """
    parts = [row.direction_code, row.analytic_group_code]
    if row.contract_type_code is not None:
        parts.append(row.contract_type_code)
    parts.append(f"{row.period:%Y-%m}")
    return " / ".join(parts)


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
    contract_types = await session.execute(select(PlanContractType.code))
    declared = await session.execute(
        select(PlanIndicatorMeasure.indicator_code, PlanIndicatorMeasure.measure_code)
    )
    measures_by_indicator: dict[str, set[str]] = {}
    for indicator_code, measure_code in declared.all():
        measures_by_indicator.setdefault(indicator_code, set()).add(measure_code)
    return DimensionIndex(
        analytic_group=build_analytic_group_index(
            (row.code, row.name) for row in groups.all()
        ),
        indicators=frozenset(indicators.scalars()),
        plan_kinds=frozenset(plan_kinds.scalars()),
        directions=frozenset(directions.scalars()),
        contract_types=frozenset(contract_types.scalars()),
        measures_by_indicator={
            indicator: frozenset(codes) for indicator, codes in measures_by_indicator.items()
        },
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

    if payload.defaults_applied:
        # INV-6: факт подстановки обязан быть виден в аудите, иначе «вид договора потерялся при
        # разборе» неотличимо от «в файле честно было „С покупателем“».
        log.info(
            "Вид договора не задан источником для %s строк из %s: применено значение по "
            "умолчанию «%s»",
            payload.defaults_applied,
            len(payload.facts),
            measures.DEFAULT_CONTRACT_TYPE,
        )

    if payload.negative_margin_rows:
        # F9.2/Clarifications Q3: отрицательная маржа — валидные данные (плановый убыток), но
        # факт обязан быть виден в аудите, тем же приёмом, что и подстановка вида договора выше.
        log.info(
            "Отрицательная маржа в %s строках из %s",
            payload.negative_margin_rows,
            len(payload.facts),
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
        capture_id=payload.batch["capture_id"],
        row_count=payload.batch["row_count"],
        negative_margin_rows=payload.negative_margin_rows,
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
