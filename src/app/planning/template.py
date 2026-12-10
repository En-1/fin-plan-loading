"""Шаблон загрузки по показателю, построенный из справочников (F7.2; параметр показателя — F9.2).

Чистая функция: принимает уже прочитанные подписи измерений (список строк), не знает ни про
FastAPI, ни про SQLAlchemy — как и `export.py`. Структура листа следует правилам разбора
(`specs/001-registr-plan-vypuska/contracts/parsing-rules.md` +
`specs/011-raskladki-po-pokazatelyu/contracts/parsing-rules-multi-indicator.md`), поэтому шаблон,
заполненный по своей раскладке, гарантированно проходит `parser.parse_plan_output` тем же
показателем (round-trip тест `tests/unit/test_planning_template.py`) — контракт форм связан с
контрактом парсинга, не самодостаточен.
"""
from __future__ import annotations

from datetime import date
from io import BytesIO
from typing import Literal

from openpyxl import Workbook

from app.planning import indicators, measures
from app.planning.layouts import (
    INDICATOR_CODE,
    MONTHS,
    format_as_of_label,
    format_basis_label,
)
from app.planning.models import ParsingError

PlanKind = Literal["Годовой", "Оперативный"]

#: Названия месяцев по номеру — тот же справочник, что использует парсер (`layouts.MONTHS`).
MONTH_NAMES: tuple[str, ...] = tuple(sorted(MONTHS, key=MONTHS.get))

#: Немерные подписи годовой плоской раскладки — те же, что читает
#: `parser._FLAT_ANNUAL_DIMENSION_LABELS` (F11.1, specs/014-mass-fine-measure/research.md R1/R7).
_FLAT_ANNUAL_DIMENSION_HEADERS: tuple[str, ...] = (
    "Период",
    "Направление",
    "Вид договора",
    "Аналитическая группа",
)


def _write_month_header(sheet, row_idx: int, *, start_col: int = 2) -> None:
    for offset, month_name in enumerate(MONTH_NAMES):
        sheet.cell(row=row_idx, column=start_col + offset, value=month_name)


def _build_annual(
    indicator: str,
    directions: list[str],
    analytic_groups: list[str],
    *,
    capture_id: int | None = None,
) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = indicator

    row_idx = 1
    if capture_id is not None:
        # F18: служебная строка над первым блоком — в столбце B (титульная метка показателя
        # живёт там же): столбец A парсер читает как заголовок блока и отказал бы на ней как
        # на нераспознанной шапке. Строка с пустым A — преамбула (PR-PREAMBLE), из которой
        # метка батча-основы и потребляется (PR-BASIS).
        sheet.cell(row=row_idx, column=2, value=format_basis_label(capture_id))
        row_idx += 1
    for direction in directions:
        sheet.cell(row=row_idx, column=1, value=direction)
        _write_month_header(sheet, row_idx)
        row_idx += 1
        for group in analytic_groups:
            sheet.cell(row=row_idx, column=1, value=group)
            row_idx += 1
        # Пустая строка-разделитель ОБЯЗАТЕЛЬНА: заголовок следующего блока парсер распознаёт
        # только после пустой строки (`parser._parse_annual`, `expecting_header`).
        row_idx += 1
    return workbook


def _flat_annual_headers(indicator: str) -> tuple[str, ...]:
    measure_codes = indicators.FLAT_LAYOUT_MEASURES[indicator]
    return _FLAT_ANNUAL_DIMENSION_HEADERS + tuple(
        measures.MEASURE_LABEL[code] for code in measure_codes
    )


def _build_flat_annual(
    indicator: str,
    directions: list[str],
    analytic_groups: list[str],
    *,
    year: int | None,
    capture_id: int | None = None,
) -> Workbook:
    """Годовая плоская раскладка (F9.2 «План продаж»; F11.1 обобщена на «План выпуска»).

    «План продаж»: только шапка — направление/группа/вид договора и период задаются оператором
    для каждой строки, перечислять их заранее блоками не нужно (у раскладки нет структуры «один
    блок = одно значение измерения»). Поведение БЕЗ ИЗМЕНЕНИЙ (regression, research.md R7).

    «План выпуска»: ключевые колонки (период/направление/группа) ПРЕДЗАПОЛНЯЮТСЯ декартовым
    произведением направление × группа × месяц — оператор вносит только значения мер
    (действующее заключение F11, раздел 10.4: «~960 строк по два значения»). Асимметрия с
    «Планом продаж» — решение владельца, названное в мандате явно, не скрытая ветка «на будущее».
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = indicator
    if capture_id is not None:
        sheet.append([format_basis_label(capture_id)])  # F18: PR-BASIS, над шапкой
    sheet.append(_flat_annual_headers(indicator))
    if indicator == INDICATOR_CODE:
        target_year = year if year is not None else date.today().year
        for direction in directions:
            for group in analytic_groups:
                for month_num in range(1, 13):
                    sheet.append([date(target_year, month_num, 1), direction, None, group])
    return workbook


def _build_flat_operational(
    directions: list[str],
    analytic_groups: list[str],
    *,
    year: int | None,
    capture_id: int | None = None,
    as_of: date | None = None,
) -> Workbook:
    """Оперативная плоская раскладка «Плана выпуска» (F11.1, research.md R3/R7; П.6/REQ-6
    окно 026, ФД v7 §2): колонка «Направление» — по образцу плоской годовой. Предзаполнение —
    реальные коды справочника; сентинел «Итого» («без разбивки», исторические версии) шаблон
    не предлагает — вносится оператором вручную, парсер принимает. Ключевые колонки
    предзаполняются (направление × группа × месяц), как и у годовой формы того же показателя.
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = INDICATOR_CODE
    measure_codes = indicators.FLAT_LAYOUT_MEASURES[INDICATOR_CODE]
    if capture_id is not None:
        sheet.append([format_basis_label(capture_id)])  # F18: PR-BASIS, над строкой даты версии/шапкой
    if as_of is not None:
        # 028/П.9(б): строка даты версии от as_of слепка-основы (до этого владелец
        # вписывал руками). Полный год — год параметра не должен подменять дату
        # переходящего плана (инцидент 07.12, батч 19). Читается обратно парсером.
        sheet.append([format_as_of_label(as_of)])
    sheet.append((
        "Период",
        "Направление",
        "Аналитическая группа",
        *(measures.MEASURE_LABEL[c] for c in measure_codes),
    ))
    target_year = year if year is not None else date.today().year
    for direction in directions:
        for group in analytic_groups:
            for month_num in range(1, 13):
                sheet.append([date(target_year, month_num, 1), direction, group])
    return workbook


def build_plan_template(
    plan_kind: PlanKind,
    *,
    directions: list[str],
    analytic_groups: list[str],
    indicator: str = INDICATOR_CODE,
    year: int | None = None,
    capture_id: int | None = None,
    as_of: date | None = None,
) -> bytes:
    """Собрать пустой `.xlsx`-шаблон под раскладку, которую несёт (`plan_kind`, `indicator`).

    `directions` игнорируется для плоской раскладки «Плана продаж» (нет структуры «блок =
    направление»; П.6/REQ-6 окно 026: оперативный шаблон «Плана выпуска» направление теперь
    НЕСЁТ — предзаполнение декартовым произведением, как у годовой). Для блочных показателей
    `directions` предварительно фильтруется от
    `indicators.TEMPLATE_DIRECTIONS_EXCLUDED.get(indicator, frozenset())` (F9.2: например, «ОСП» не
    входит в блочные шаблоны ДВУХ новых показателей, где его не было ни в одном образце). Пустые
    списки — штатный случай (справочник пока не заполнен): шаблон формируется без строк данных, не
    отказом.

    `year` (F11.1) — год, на который предзаполняются периоды плоского шаблона «Плана выпуска»
    (годовой И оперативный); при `None` берётся текущий календарный год
    (`specs/014-mass-fine-measure/research.md` R7) — источник истины по факту загрузки всё равно
    параметр `/plan-output/load`, здесь год лишь населяет ячейки периода. Для «Плана продаж» и
    блочных показателей `year` не используется — их шаблон периодов не предзаполняет.

    `capture_id` (F18) — метка батча-основы: НЕБОЛЬШОЙ опциональный параметр; при `None` шаблон
    служебной строки не несёт вовсе (переходная опциональность PR-BASIS — весь живой поток
    оператора до этой фичи). Заданное значение попадает в первую строку листа строкой
    «Батч-основа: <N>» (блочная раскладка — в столбец B, столбец A обязан быть пуст) и читается
    обратно парсером (`round-trip`), а затем пишется в `load_batch.capture_id`. Существование
    слепка шаблон НЕ проверяет — единственная точка валидации приём `/load`, до записи.

    `as_of` (028/П.9б) — дата версии «На ДД.ММ.ГГГГ» от as_of слепка-основы: строка пишется
    строкой РЯДОМ с меткой «Батч-основа» (только оперативная раскладка — строку даты версии
    читает только её парсер) и читается обратно парсером; год из строки приоритетнее параметра
    загрузки. Без значения (слепок не найден) строка не пишется — как без `capture_id`.

    Raises:
        ParsingError: комбинация (`plan_kind`, `indicator`) без объявленной раскладки —
            `«Оперативный»` объявлен только для «Плана выпуска» (см. `indicators.LAYOUT_BY_INDICATOR`
            и research.md R4/FR-020: та же частичная функция, что и у парсера, во избежание тихого
            шаблона «Плана выпуска» под именем файла другого показателя). Проверка — ЧЛЕНСТВОМ в
            объявлении (reject-by-inclusion), не исключением частных случаев: иначе пятый показатель,
            добавленный в `LAYOUT_BY_INDICATOR`, но забытый здесь, тихо получил бы блочный шаблон
            под своим именем файла (найдено /speckit-verify).
    """
    if plan_kind == "Оперативный":
        if indicator != INDICATOR_CODE:
            raise ParsingError(f"Раскладка шаблона не объявлена для (Оперативный, {indicator!r})")
        workbook = _build_flat_operational(
            directions,
            analytic_groups,
            year=year,
            capture_id=capture_id,
            as_of=as_of,
        )
    elif plan_kind == "Годовой":
        layout = indicators.LAYOUT_BY_INDICATOR.get(indicator)
        if layout == "flat":
            workbook = _build_flat_annual(
                indicator, directions, analytic_groups, year=year, capture_id=capture_id
            )
        elif layout == "block":
            excluded = indicators.TEMPLATE_DIRECTIONS_EXCLUDED.get(indicator, frozenset())
            filtered_directions = [d for d in directions if d not in excluded]
            workbook = _build_annual(
                indicator, filtered_directions, analytic_groups, capture_id=capture_id
            )
        else:
            raise ParsingError(f"Раскладка шаблона не объявлена для (Годовой, {indicator!r})")
    else:
        raise ParsingError(f"Неизвестный вид плана: {plan_kind!r}")

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
