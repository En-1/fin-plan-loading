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

from io import BytesIO
from typing import Literal

from openpyxl import Workbook

from app.planning import indicators
from app.planning.layouts import INDICATOR_CODE, MONTHS
from app.planning.models import ParsingError

PlanKind = Literal["Годовой", "Оперативный"]

#: Названия месяцев по номеру — тот же справочник, что использует парсер (`layouts.MONTHS`).
MONTH_NAMES: tuple[str, ...] = tuple(sorted(MONTHS, key=MONTHS.get))

#: Шапка плоского шаблона «Плана продаж» — те же подписи, что читает `parser._parse_sales_header`.
_SALES_HEADERS: tuple[str, ...] = (
    "Период",
    "Направление",
    "Вид договора",
    "Аналитическая группа",
    "Масса",
    "Выручка",
    "Маржа",
)


def _write_month_header(sheet, row_idx: int, *, start_col: int = 2) -> None:
    for offset, month_name in enumerate(MONTH_NAMES):
        sheet.cell(row=row_idx, column=start_col + offset, value=month_name)


def _build_annual(indicator: str, directions: list[str], analytic_groups: list[str]) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = indicator

    row_idx = 1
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


def _build_operational(analytic_groups: list[str]) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = INDICATOR_CODE

    # Столбец A шапки пуст — направление в оперативной раскладке не указывается (сентинел
    # «Итого» подставляется парсером, не файлом).
    _write_month_header(sheet, 1)
    row_idx = 2
    for group in analytic_groups:
        sheet.cell(row=row_idx, column=1, value=group)
        row_idx += 1
    return workbook


def _build_sales(indicator: str) -> Workbook:
    """Плоский шаблон «Плана продаж» (F9.2): только шапка — направление/группа/вид договора и
    период задаются оператором для каждой строки, перечислять их заранее блоками не нужно (у
    раскладки нет структуры «один блок = одно значение измерения», в отличие от годовой).
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = indicator
    sheet.append(_SALES_HEADERS)
    return workbook


def build_plan_template(
    plan_kind: PlanKind,
    *,
    directions: list[str],
    analytic_groups: list[str],
    indicator: str = INDICATOR_CODE,
) -> bytes:
    """Собрать пустой `.xlsx`-шаблон под раскладку, которую несёт (`plan_kind`, `indicator`).

    `directions` игнорируется для `Оперативный` и для плоской раскладки (раскладки без структуры
    «блок = направление»). Для блочных показателей `directions` предварительно фильтруется от
    `indicators.TEMPLATE_DIRECTIONS_EXCLUDED.get(indicator, frozenset())` (F9.2: например, «ОСП» не
    входит в блочные шаблоны ДВУХ новых показателей, где его не было ни в одном образце; «План
    выпуска» — уже развёрнутый показатель, эта фича его шаблон не трогает, research.md R8). Пустые
    списки — штатный случай (справочник пока не заполнен): шаблон формируется без строк данных, не
    отказом.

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
        workbook = _build_operational(analytic_groups)
    elif plan_kind == "Годовой":
        layout = indicators.LAYOUT_BY_INDICATOR.get(indicator)
        if layout == "flat":
            workbook = _build_sales(indicator)
        elif layout == "block":
            excluded = indicators.TEMPLATE_DIRECTIONS_EXCLUDED.get(indicator, frozenset())
            filtered_directions = [d for d in directions if d not in excluded]
            workbook = _build_annual(indicator, filtered_directions, analytic_groups)
        else:
            raise ParsingError(f"Раскладка шаблона не объявлена для (Годовой, {indicator!r})")
    else:
        raise ParsingError(f"Неизвестный вид плана: {plan_kind!r}")

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
