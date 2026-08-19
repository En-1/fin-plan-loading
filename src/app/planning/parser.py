"""Парсинг Excel «План выпуска» → payload (F3).

Чистая функция `(байты, параметры) → (payload, метаданные) | ParsingError` (принцип «чистое
чтение», FR-010 specs/002-excel-parsing-plan-output/spec.md): без обращения к БД, без HTTP, без
побочных эффектов. Ссылочная валидация значений измерений по справочникам — вне скоупа (Decision 1
в spec.md Clarifications) — коды измерений передаются как есть, F4 проверит их через FK.
"""
from __future__ import annotations

import zipfile
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Literal

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet

from app.planning.layouts import (
    ANNUAL_AGGREGATE_DIRECTION,
    INDICATOR_CODE,
    MASS_MAX,
    MONTHS,
    YEAR_COLUMN_LABEL,
    is_mass_representable,
    is_number,
    parse_as_of_label,
    round_mass,
)
from app.planning.models import (
    AggregateScope,
    BatchMeta,
    ParsingError,
    PlanOutputRow,
    SourceAggregate,
)

PlanKind = Literal["Годовой", "Оперативный"]

_OPERATIONAL_SENTINEL_DIRECTION = "Итого"


def parse_plan_output(
    file_bytes: bytes,
    *,
    plan_kind: PlanKind,
    year: int,
    source_file: str,
) -> tuple[list[PlanOutputRow], BatchMeta]:
    """Разобрать байты `.xlsx` в payload по контракту `parsing-rules.md` (specs/001-...).

    Raises:
        ParsingError: любой структурный дефект — без частичного результата (принцип III).
    """
    worksheet = _load_worksheet(file_bytes)

    if plan_kind == "Годовой":
        rows = _parse_annual(worksheet, year=year, plan_kind=plan_kind)
        as_of = None
    elif plan_kind == "Оперативный":
        rows, as_of = _parse_operational(worksheet, year=year, plan_kind=plan_kind)
    else:  # pragma: no cover - Literal сужает на этапе тайпчека, оставляем на рантайм-вход
        raise ParsingError(f"Неизвестный вид плана: {plan_kind!r}")

    meta = BatchMeta(
        param_year=year,
        param_plan_kind=plan_kind,
        source_file=source_file,
        row_count=len(rows),
        as_of=as_of,
    )
    return rows, meta


def _load_worksheet(file_bytes: bytes) -> Worksheet:
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, OSError, KeyError, ValueError) as exc:
        raise ParsingError(f"Файл не является корректным .xlsx: {exc}") from exc
    if not workbook.worksheets:
        raise ParsingError("В книге нет ни одного листа")
    return workbook.worksheets[0]


def _row_cells(row: tuple) -> dict[int, object]:
    """Непустые ячейки строки: {номер_столбца(1-based): значение}.

    Позиция считается через `enumerate(row, start=1)`, а не `cell.column`/`cell.row`:
    в read-only режиме openpyxl подставляет `EmptyCell`-заглушки для незаполненных
    позиций (у них этих атрибутов нет), а `worksheet.iter_rows()` без явных
    `min_row`/`min_col` всегда отдаёт кортеж ячеек с 1-й строки/столбца листа —
    даже если фактические данные начинаются глубже (проверено эмпирически).
    """
    cells: dict[int, object] = {}
    for col_idx, cell in enumerate(row, start=1):
        if cell.value is not None and cell.value != "":
            cells[col_idx] = cell.value
    return cells


def _col_letter(col_idx: int) -> str:
    return get_column_letter(col_idx)


# ---------------------------------------------------------------------------
# Годовая раскладка: блоки по направлениям (см. research.md)
# ---------------------------------------------------------------------------


def _parse_header_row(
    cells: dict[int, object], sheet_name: str, row_idx: int
) -> tuple[object | None, dict[int, int]]:
    """Разобрать строку-заголовок блока: направление (столбец 1) + месяцы по столбцам.

    Raises ParsingError, если среди непустых ячеек (кроме столбца 1) есть текст, не
    являющийся ни названием месяца, ни «Год» (нераспознанная шапка — PR-REJECT).
    """
    direction = cells.get(1)
    month_cols: dict[int, int] = {}
    for col_idx, value in cells.items():
        if col_idx == 1:
            continue
        if not isinstance(value, str):
            raise ParsingError(
                f"Ожидалось название месяца в шапке, получено: {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )
        label = value.strip()
        if label == YEAR_COLUMN_LABEL:
            continue
        month_num = MONTHS.get(label)
        if month_num is None:
            raise ParsingError(
                f"Нераспознанный заголовок столбца «{label}» (ожидался месяц или «Год»)",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )
        month_cols[col_idx] = month_num
    return direction, month_cols


def _parse_annual(worksheet: Worksheet, *, year: int, plan_kind: str) -> list[PlanOutputRow]:
    rows_out: list[PlanOutputRow] = []
    seen_keys: set[tuple] = set()

    expecting_header = True
    current_direction: str | None = None
    current_month_cols: dict[int, int] = {}
    is_aggregate_block = False
    any_header_found = False

    for row_idx, row in enumerate(worksheet.iter_rows(), start=1):
        cells = _row_cells(row)

        if not cells:
            expecting_header = True
            current_direction = None
            current_month_cols = {}
            is_aggregate_block = False
            continue

        if expecting_header:
            direction, month_cols = _parse_header_row(cells, worksheet.title, row_idx)
            if direction is None:
                raise ParsingError(
                    "Заголовок блока годового плана без направления в столбце A",
                    sheet=worksheet.title,
                    row=row_idx,
                    column="A",
                )
            if not month_cols:
                raise ParsingError(
                    "Заголовок блока годового плана без распознанных столбцов месяцев",
                    sheet=worksheet.title,
                    row=row_idx,
                )
            current_direction = str(direction).strip()
            current_month_cols = month_cols
            is_aggregate_block = current_direction == ANNUAL_AGGREGATE_DIRECTION
            expecting_header = False
            any_header_found = True
            continue

        # Строка данных: группа (label в столбце 1) или подытог (столбец 1 пуст, PR-DROP).
        label = cells.get(1)
        _validate_month_cells_numeric(cells, current_month_cols, worksheet.title, row_idx)

        if label is None:
            continue  # строка-подытог — агрегат, не грузим (PR-DROP)
        if is_aggregate_block:
            continue  # блок «ИТОГ» целиком — агрегат, не грузим (PR-DROP)

        # Инвариант цикла: сюда попадаем только после строки-заголовка (`expecting_header`
        # выше уже сброшен в False), значит `current_direction` всегда установлен.
        assert current_direction is not None
        analytic_group_code = str(label).strip()
        for col_idx, month_num in current_month_cols.items():
            value = cells.get(col_idx)
            if value is None:
                continue  # пустая ячейка = отсутствие строки (PR-EMPTY), не mass_g=0
            row_out = PlanOutputRow(
                period=date(year, month_num, 1),
                indicator_code=INDICATOR_CODE,
                plan_kind_code=plan_kind,
                direction_code=current_direction,
                analytic_group_code=analytic_group_code,
                mass_g=round_mass(value),
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(col_idx),
            )
            _register_unique(row_out, seen_keys, worksheet.title, row_idx)
            rows_out.append(row_out)

    if not any_header_found:
        raise ParsingError(
            "Годовой файл не содержит ни одного блока-заголовка (направление + месяцы)",
            sheet=worksheet.title,
        )

    return rows_out


def _validate_month_cells_numeric(
    cells: dict[int, object],
    month_cols: dict[int, int],
    sheet_name: str,
    row_idx: int | None,
) -> None:
    for col_idx in month_cols:
        value = cells.get(col_idx)
        if value is None:
            continue
        if not is_number(value):
            raise ParsingError(
                f"Ячейка массы содержит нечисловое значение: {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )
        # Величину проверяем ДО round_mass: на значениях порядка 1e26 и выше `quantize`
        # бросает decimal.InvalidOperation — необработанное исключение вместо отказа по
        # контракту (тот же дефект детерминированности, что и «На 32.13»). Знак и точный
        # диапазон ресурса проверяет запись (F4) — там есть кортеж измерений для сообщения.
        if not is_mass_representable(value):
            raise ParsingError(
                f"Значение массы вне допустимого диапазона (не более {MASS_MAX}): {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )


def _register_unique(
    row_out: PlanOutputRow, seen_keys: set[tuple], sheet_name: str, row_idx: int | None
) -> None:
    # Ключ — те же ШЕСТЬ измерений, что у уникального ключа версии (F9.1). Сегодняшние
    # раскладки вида договора не несут, поэтому шестой элемент всегда `None` и поведение не
    # меняется; но без него разбор раскладки С разрезом (план продаж, F9.2) отклонил бы две
    # законные строки как дубль — а сообщение указывало бы на «повтор», которого нет.
    key = (
        row_out.period,
        row_out.indicator_code,
        row_out.plan_kind_code,
        row_out.direction_code,
        row_out.analytic_group_code,
        row_out.contract_type_code,
    )
    if key in seen_keys:
        raise ParsingError(
            "Повторяющийся кортеж измерений внутри файла: "
            f"{row_out.direction_code} / {row_out.analytic_group_code} / {row_out.period:%Y-%m}",
            sheet=sheet_name,
            row=row_idx,
        )
    seen_keys.add(key)


# ---------------------------------------------------------------------------
# Оперативная раскладка: плоско, без направления (см. research.md)
# ---------------------------------------------------------------------------


def _parse_operational(
    worksheet: Worksheet, *, year: int, plan_kind: str
) -> tuple[list[PlanOutputRow], date | None]:
    rows_iter = enumerate(worksheet.iter_rows(), start=1)

    header_cells = _first_non_blank_row(rows_iter)
    if header_cells is None:
        raise ParsingError("Оперативный файл пуст — не найдена шапка месяцев", sheet=worksheet.title)
    header_row_idx, header_values = header_cells
    # Столбец A шапки оперативного плана не несёт направления (в отличие от годового) —
    # `_parse_header_row` его просто вернёт и мы игнорируем (direction здесь не нужен).
    _direction, month_cols = _parse_header_row(header_values, worksheet.title, header_row_idx)
    if not month_cols:
        raise ParsingError(
            "Шапка оперативного плана без распознанных столбцов месяцев",
            sheet=worksheet.title,
            row=header_row_idx,
        )

    # Строка «На ДД.ММ» — опциональна: если сразу после шапки идёт строка данных (не
    # похожая на дату версии), она не «съедается», а обрабатывается как первая строка
    # группы — иначе отказ по ней вводил бы в заблуждение (см. Assumptions research.md).
    as_of: date | None = None
    pending_row: tuple[int, dict[int, object]] | None = None
    next_row = _first_non_blank_row(rows_iter)
    if next_row is not None:
        next_row_idx, next_values = next_row
        label = next_values.get(1)
        parsed = parse_as_of_label(label, year) if isinstance(label, str) else None
        if parsed is not None:
            day, month = parsed
            # Регулярка проверяет только форму «На ДД.ММ», но не календарь: «На 32.13»
            # ей соответствует. Без обёртки date() бросил бы ValueError — необработанное
            # исключение вместо детерминированного отказа (контракт PR-REJECT, принцип IV).
            try:
                as_of = date(year, month, day)
            except ValueError as exc:
                raise ParsingError(
                    f"Некорректная дата версии «{str(label).strip()}»",
                    sheet=worksheet.title,
                    row=next_row_idx,
                    column="A",
                ) from exc
        else:
            pending_row = (next_row_idx, next_values)

    rows_out: list[PlanOutputRow] = []
    seen_keys: set[tuple] = set()

    def _process_data_row(row_idx: int, cells: dict[int, object]) -> None:
        _validate_month_cells_numeric(cells, month_cols, worksheet.title, row_idx)
        label = cells.get(1)
        has_data = any(cells.get(col_idx) is not None for col_idx in month_cols)
        if label is None:
            if has_data:
                raise ParsingError(
                    "Строка данных оперативного плана без метки аналитической группы",
                    sheet=worksheet.title,
                    row=row_idx,
                    column="A",
                )
            return

        analytic_group_code = str(label).strip()
        for col_idx, month_num in month_cols.items():
            value = cells.get(col_idx)
            if value is None:
                continue  # пустая ячейка = отсутствие строки (PR-EMPTY)
            row_out = PlanOutputRow(
                period=date(year, month_num, 1),
                indicator_code=INDICATOR_CODE,
                plan_kind_code=plan_kind,
                direction_code=_OPERATIONAL_SENTINEL_DIRECTION,
                analytic_group_code=analytic_group_code,
                mass_g=round_mass(value),
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(col_idx),
            )
            _register_unique(row_out, seen_keys, worksheet.title, row_idx)
            rows_out.append(row_out)

    if pending_row is not None:
        _process_data_row(*pending_row)

    for row_idx, row in rows_iter:
        cells = _row_cells(row)
        if not cells:
            continue
        _process_data_row(row_idx, cells)

    return rows_out, as_of


def _first_non_blank_row(rows_iter) -> tuple[int, dict[int, object]] | None:
    for row_idx, row in rows_iter:
        cells = _row_cells(row)
        if cells:
            return row_idx, cells
    return None


# ---------------------------------------------------------------------------
# Отбрасываемые агрегаты источника — контрольные суммы для сверки (F5).
# Второй проход по тому же листу той же логикой распознавания блоков, что и
# `_parse_annual` (см. specs/004-sverka-s-istochnikom/research.md §R2): не меняет
# поведение загрузки, только собирает то, что она отбрасывает (PR-DROP).
#
# ИЗВЕСТНЫЙ ДОЛГ (code-review перед MR F5): `_extract_annual_aggregates` — независимая копия
# блочной логики `_parse_annual` (детект заголовка/подытога/блока «ИТОГ»), а не общий проход с
# `_parse_annual`. Риск: правка контракта годовой раскладки в одном месте может разойтись с другим
# без единого сигнала об ошибке. Сознательно не рефакторено в этом MR (низкий риск [=], scope F5 —
# сверка, не переработка парсера) — вынесено отдельной задачей, а не тихо расширено здесь.
# ---------------------------------------------------------------------------


def extract_source_aggregates(
    file_bytes: bytes, *, plan_kind: PlanKind, year: int
) -> list[SourceAggregate]:
    """Собрать отбрасываемые агрегатные ячейки источника («ИТОГ», подытоги, столбец «Год»).

    Оперативная раскладка не содержит агрегатов по контракту (`parsing-rules.md` §2) — для неё
    всегда пустой список; годовая раскладка разбирается вторым проходом, не затрагивающим
    `parse_plan_output`/`_parse_annual`.

    ПРЕДУСЛОВИЕ (не проверяется в рантайме): `file_bytes` уже успешно прошли `parse_plan_output`
    с теми же `plan_kind`/`year` — иначе структурная ошибка поднимется здесь как `ParsingError`,
    но без координат уровня отдельной листовой ячейки, которые дал бы основной парсер.
    """
    if plan_kind != "Годовой":
        return []
    worksheet = _load_worksheet(file_bytes)
    return _extract_annual_aggregates(worksheet, year=year)


def _find_year_column(cells: dict[int, object]) -> int | None:
    for col_idx, value in cells.items():
        if col_idx == 1:
            continue
        if isinstance(value, str) and value.strip() == YEAR_COLUMN_LABEL:
            return col_idx
    return None


def _to_decimal(value: object) -> Decimal | None:
    """Значение агрегатной ячейки как есть — БЕЗ `round_mass` (см. `models.SourceAggregate`)."""
    if not is_number(value):
        return None
    try:
        decimal_value = Decimal(str(value))
    except InvalidOperation:
        return None
    if not decimal_value.is_finite():
        return None
    return decimal_value


def _collect_month_aggregates(
    aggregates: list[SourceAggregate],
    cells: dict[int, object],
    month_cols: dict[int, int],
    *,
    sheet_name: str,
    row_idx: int,
    year: int,
    scope_direction: str | None,
    scope_group: str | None,
    label: str,
) -> None:
    for col_idx, month_num in month_cols.items():
        value = _to_decimal(cells.get(col_idx))
        if value is None:
            continue
        aggregates.append(
            SourceAggregate(
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
                scope=AggregateScope(
                    period=date(year, month_num, 1),
                    direction_code=scope_direction,
                    analytic_group_code=scope_group,
                ),
                expected_value=value,
                label=label,
            )
        )


def _collect_year_aggregate(
    aggregates: list[SourceAggregate],
    cells: dict[int, object],
    year_col: int | None,
    *,
    sheet_name: str,
    row_idx: int,
    scope_direction: str | None,
    scope_group: str | None,
    label: str,
) -> None:
    if year_col is None:
        return
    value = _to_decimal(cells.get(year_col))
    if value is None:
        return
    aggregates.append(
        SourceAggregate(
            sheet=sheet_name,
            row=row_idx,
            column=_col_letter(year_col),
            scope=AggregateScope(direction_code=scope_direction, analytic_group_code=scope_group),
            expected_value=value,
            label=label,
        )
    )


def _extract_annual_aggregates(worksheet: Worksheet, *, year: int) -> list[SourceAggregate]:
    aggregates: list[SourceAggregate] = []

    expecting_header = True
    current_direction: str | None = None
    current_month_cols: dict[int, int] = {}
    current_year_col: int | None = None
    is_aggregate_block = False

    for row_idx, row in enumerate(worksheet.iter_rows(), start=1):
        cells = _row_cells(row)

        if not cells:
            expecting_header = True
            current_direction = None
            current_month_cols = {}
            current_year_col = None
            is_aggregate_block = False
            continue

        if expecting_header:
            # НЕ перехватываем `ParsingError`: эта функция вызывается ТОЛЬКО после успешного
            # `parse_plan_output` на тех же байтах (инвариант `run_reconciliation`) — если здесь
            # всё же поднимется `ParsingError`, это сигнал о рассинхроне между двумя проходами
            # разбора, а не штатный случай, который нужно тихо проглатывать.
            direction, month_cols = _parse_header_row(cells, worksheet.title, row_idx)
            current_direction = str(direction).strip() if direction is not None else None
            current_month_cols = month_cols
            current_year_col = _find_year_column(cells)
            is_aggregate_block = current_direction == ANNUAL_AGGREGATE_DIRECTION
            expecting_header = False
            continue

        label = cells.get(1)
        group_code = str(label).strip() if label is not None else None

        if group_code is None and not is_aggregate_block:
            # Подытог обычного блока: сумма по всем группам направления за месяц/год (PR-DROP).
            _collect_month_aggregates(
                aggregates, cells, current_month_cols,
                sheet_name=worksheet.title, row_idx=row_idx, year=year,
                scope_direction=current_direction, scope_group=None,
                label="подытог направления",
            )
            _collect_year_aggregate(
                aggregates, cells, current_year_col,
                sheet_name=worksheet.title, row_idx=row_idx,
                scope_direction=current_direction, scope_group=None,
                label="подытог направления (Год)",
            )
            continue

        if group_code is None and is_aggregate_block:
            # Подытог блока «ИТОГ»: грандтотал за месяц/год (все направления и группы).
            _collect_month_aggregates(
                aggregates, cells, current_month_cols,
                sheet_name=worksheet.title, row_idx=row_idx, year=year,
                scope_direction=None, scope_group=None,
                label="грандтотал",
            )
            _collect_year_aggregate(
                aggregates, cells, current_year_col,
                sheet_name=worksheet.title, row_idx=row_idx,
                scope_direction=None, scope_group=None,
                label="грандтотал (Год)",
            )
            continue

        if is_aggregate_block:
            # Строка блока «ИТОГ» (label = группа): сумма по всем направлениям за месяц/год.
            _collect_month_aggregates(
                aggregates, cells, current_month_cols,
                sheet_name=worksheet.title, row_idx=row_idx, year=year,
                scope_direction=None, scope_group=group_code,
                label="блок ИТОГ",
            )
            _collect_year_aggregate(
                aggregates, cells, current_year_col,
                sheet_name=worksheet.title, row_idx=row_idx,
                scope_direction=None, scope_group=group_code,
                label="блок ИТОГ (Год)",
            )
            continue

        # Обычная листовая строка: сами месячные значения ГРУЗЯТСЯ (не агрегат) — их не собираем
        # здесь (см. `_parse_annual`/PR-LEAF). Только столбец «Год» на этой строке — агрегат.
        _collect_year_aggregate(
            aggregates, cells, current_year_col,
            sheet_name=worksheet.title, row_idx=row_idx,
            scope_direction=current_direction, scope_group=group_code,
            label="столбец Год",
        )

    return aggregates
