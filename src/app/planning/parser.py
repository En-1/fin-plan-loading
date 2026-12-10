"""Парсинг Excel-раскладок регистра плановых показателей → payload (F3; показатель — F9.2).

Чистая функция `(байты, параметры) → (payload, метаданные) | ParsingError` (принцип «чистое
чтение», FR-010 specs/002-excel-parsing-plan-output/spec.md): без обращения к БД, без HTTP, без
побочных эффектов. Ссылочная валидация значений измерений по справочникам — вне скоупа (Decision 1
в spec.md Clarifications) — коды измерений передаются как есть, F4 проверит их через FK.

Раскладка и показатель строки определяются параметром `indicator` (дефолт «План выпуска» —
обратная совместимость с вызовами до F9.2), а не только `plan_kind`: см.
`specs/011-raskladki-po-pokazatelyu/contracts/parsing-rules-multi-indicator.md`.
"""
from __future__ import annotations

import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Literal

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet

from app.planning import indicators, measures
from app.planning.layouts import (
    ANNUAL_AGGREGATE_DIRECTION,
    INDICATOR_CODE,
    MASS_MAX,
    MONTHS,
    YEAR_COLUMN_LABEL,
    is_mass_representable,
    is_number,
    parse_as_of_label,
    parse_basis_label,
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
    indicator: str = INDICATOR_CODE,
) -> tuple[list[PlanOutputRow], BatchMeta]:
    """Разобрать байты `.xlsx` в payload по контракту `parsing-rules.md` (specs/001-...) +
    `parsing-rules-multi-indicator.md` (specs/011-..., F9.2).

    `indicator` выбирает и раскладку (`indicators.LAYOUT_BY_INDICATOR`, F9.2), и меру, в которую
    попадает значение блочной ячейки (`measures.BLOCK_LAYOUT_MEASURE`) — источник истины для
    показателя строки ПАРАМЕТР, не титульная строка файла (см. `contracts/parsing-rules-multi-
    indicator.md` §1). Дефолт — «План выпуска»: обратная совместимость с вызовами, предшествующими
    F9.2.

    Raises:
        ParsingError: любой структурный дефект, включая незаявленную комбинацию (вид плана,
            показатель) — без частичного результата (принцип III).
    """
    worksheet = _load_worksheet(file_bytes)
    skipped_preamble: tuple[str, ...] = ()
    capture_id: int | None = None

    if plan_kind == "Оперативный":
        if indicator != INDICATOR_CODE:
            raise ParsingError(
                f"Раскладка не объявлена для (Оперативный, {indicator!r}) — оперативные планы "
                "новых показателей вне объёма"
            )
        rows, as_of, capture_id = _parse_flat_operational(
            worksheet, year=year, plan_kind=plan_kind, indicator=indicator
        )
    elif plan_kind == "Годовой":
        layout = indicators.LAYOUT_BY_INDICATOR.get(indicator)
        if layout == "block":
            rows, skipped_preamble, capture_id = _parse_annual(
                worksheet, year=year, plan_kind=plan_kind, indicator=indicator
            )
            as_of = None
        elif layout == "flat":
            rows, capture_id = _parse_flat_annual(
                worksheet, year=year, plan_kind=plan_kind, indicator=indicator
            )
            as_of = None
        else:
            raise ParsingError(f"Раскладка не объявлена для (Годовой, {indicator!r})")
    else:  # pragma: no cover - Literal сужает на этапе тайпчека, оставляем на рантайм-вход
        raise ParsingError(f"Неизвестный вид плана: {plan_kind!r}")

    meta = BatchMeta(
        param_year=year,
        param_plan_kind=plan_kind,
        source_file=source_file,
        row_count=len(rows),
        as_of=as_of,
        capture_id=capture_id,
        skipped_preamble=skipped_preamble,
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


def _preamble_label(cells: dict[int, object]) -> str:
    """Текст первой непустой ячейки строки-преамбулы (для сводки разбора, F9.2)."""
    return str(next(iter(cells.values()))).strip()


def _check_preamble_indicator(
    label: str, indicator: str, sheet_name: str, row_idx: int
) -> None:
    """Отказ, если титульная строка называет показатель, ОТЛИЧНЫЙ от параметра (FR-017).

    Метка, которой нет в `indicators.INDICATOR_TITLE_ALIASES`, не проверяется — отсутствие
    известной пометки не повод для отказа (Clarifications Q2, specs/011/spec.md).
    """
    alias = indicators.INDICATOR_TITLE_ALIASES.get(label)
    if alias is not None and alias != indicator:
        raise ParsingError(
            f"Титульная строка файла называет показатель «{label}» ({alias!r}), а параметр "
            f"загрузки — {indicator!r}",
            sheet=sheet_name,
            row=row_idx,
        )


def _parse_annual(
    worksheet: Worksheet, *, year: int, plan_kind: str, indicator: str
) -> tuple[list[PlanOutputRow], tuple[str, ...], int | None]:
    """Блочная раскладка (specs/011/contracts/parsing-rules-multi-indicator.md §§2–4, F9.2):
    значение ячейки идёт в меру `measures.BLOCK_LAYOUT_MEASURE[indicator]`, а не всегда в массу;
    строки преамбулы перед первой шапкой (PR-PREAMBLE) собираются, а не отклоняют файл.

    F18: служебная строка «Батч-основа: N» (PR-BASIS) — тоже строка преамбулы (столбец A
    пуст, метка в B, как титульная строка показателя); распознанная метка потребляется в
    метаданные `capture_id` и НЕ попадает в `skipped_preamble` — это осмысленные данные
    происхождения, а не пропущенный шум.
    """
    rows_out: list[PlanOutputRow] = []
    seen_keys: set[tuple] = set()
    skipped: list[str] = []
    capture_id: int | None = None
    measure_field = measures.BLOCK_LAYOUT_MEASURE[indicator]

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
            # Преамбула: до первого успешно распознанного заголовка блока, столбец A (направление)
            # пуст. Настоящий заголовок блока — даже сломанный опечаткой — ВСЕГДА несёт направление
            # в столбце A, поэтому критерий не путает преамбулу со сломанным первым заголовком
            # (research.md R1): непустой столбец A разбирается строго, ниже, независимо от того,
            # была ли уже преамбула.
            if not any_header_found and cells.get(1) is None:
                label = _preamble_label(cells)
                basis = parse_basis_label(label)
                if basis is not None:
                    if capture_id is not None:
                        raise ParsingError(
                            "Метка батча-основы встречается в файле дважды",
                            sheet=worksheet.title,
                            row=row_idx,
                        )
                    capture_id = basis
                    continue
                _check_preamble_indicator(label, indicator, worksheet.title, row_idx)
                skipped.append(label)
                continue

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
                continue  # пустая ячейка = отсутствие строки (PR-EMPTY), не значение 0
            row_out = PlanOutputRow(
                period=date(year, month_num, 1),
                indicator_code=indicator,
                plan_kind_code=plan_kind,
                direction_code=current_direction,
                analytic_group_code=analytic_group_code,
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(col_idx),
                **{measure_field: round_mass(value)},
            )
            _register_unique(row_out, seen_keys, worksheet.title, row_idx)
            rows_out.append(row_out)

    if not any_header_found:
        raise ParsingError(
            "Годовой файл не содержит ни одного блока-заголовка (направление + месяцы)",
            sheet=worksheet.title,
        )

    return rows_out, tuple(skipped), capture_id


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
                f"Ячейка меры содержит нечисловое значение: {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )
        # Величину проверяем ДО round_mass: на значениях порядка 1e26 и выше `quantize`
        # бросает decimal.InvalidOperation — необработанное исключение вместо отказа по
        # контракту (тот же дефект детерминированности, что и «На 32.13»). Знак и точный
        # диапазон меры (в т.ч. меньший максимум оборачиваемости) проверяет запись (F4) — там
        # есть кортеж измерений для сообщения; здесь только представимость числа (R9).
        if not is_mass_representable(value):
            raise ParsingError(
                f"Значение меры вне допустимого диапазона (не более {MASS_MAX}): {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )


def _register_unique(
    row_out: PlanOutputRow, seen_keys: set[tuple], sheet_name: str, row_idx: int | None
) -> None:
    # Ключ — те же ШЕСТЬ измерений, что у уникального ключа версии (F9.1). Блочные раскладки не
    # несут разреза по виду договора (шестой элемент всегда `None`), а плоская раскладка продаж
    # (F9.2) несёт — без него разбор раскладки С разрезом отклонил бы две законные строки как
    # дубль, а сообщение указывало бы на «повтор», которого нет.
    key = (
        row_out.period,
        row_out.indicator_code,
        row_out.plan_kind_code,
        row_out.direction_code,
        row_out.analytic_group_code,
        row_out.contract_type_code,
    )
    if key in seen_keys:
        # `%Y-%m-%d` (не `%Y-%m`) и вид договора, когда задан: у плоской раскладки продаж день и
        # вид договора значимы для ключа (Clarifications Q1) — сообщение с точностью до месяца
        # без вида договора сделало бы координату двусмысленной именно для этой раскладки.
        coordinate = f"{row_out.direction_code} / {row_out.analytic_group_code}"
        if row_out.contract_type_code is not None:
            coordinate += f" / {row_out.contract_type_code}"
        coordinate += f" / {row_out.period:%Y-%m-%d}"
        raise ParsingError(
            f"Повторяющийся кортеж измерений внутри файла: {coordinate}",
            sheet=sheet_name,
            row=row_idx,
        )
    seen_keys.add(key)


# ---------------------------------------------------------------------------
# Оперативная плоская раскладка «Плана выпуска» (F11.1, research.md R3) — НЕ вариация
# `_parse_flat_annual`: «Итого» — сентинел «без разбивки по направлению» (действующий контракт,
# docs/consumer-guide.md), а плоская годовая раскладка сознательно ОТКЛОНЯЕТ строку с этим
# значением в колонке направления (PR-DROP). Колонки «Направление» в шапке оперативного файла
# нет вовсе — не «есть, но необязательна»: гранулярность регистра (сентинел «Итого») не меняется
# этим окном, поэтому она остаётся программной, не из файла.
# ---------------------------------------------------------------------------

#: Немерные обязательные подписи оперативной плоской раскладки. П.6/REQ-6 (окно 026, ФД v7
#: §2): «Направление» — обязательная колонка по образцу плоской годовой; значение — реальный
#: код справочника или сентинел «Итого» («без разбивки», исторические версии). Отсутствие
#: колонки (файл старого 4-колоночного формата) — отказ «без обязательных столбцов: Направление».
_FLAT_OPERATIONAL_REQUIRED_LABELS: tuple[str, ...] = ("Период", "Направление", "Аналитическая группа")


def _parse_flat_header_by_labels(
    cells: dict[int, object],
    sheet_name: str,
    row_idx: int,
    *,
    dimension_labels: dict[str, str],
    required_labels: tuple[str, ...],
    measure_codes: tuple[str, ...],
) -> dict[str, int]:
    """Шапка плоской раскладки по подписям столбцов → {внутренний ключ/код меры: № столбца}.

    Общая для годовой (`_parse_flat_annual`) и оперативной (`_parse_flat_operational`) плоских
    раскладок «Плана выпуска»/«Плана продаж» (research.md R1/R2/R3): `dimension_labels` несёт
    немерные подписи, мерные — берутся из `measures.MEASURE_LABEL[code]` для каждого кода из
    `measure_codes` (FLAT_LAYOUT_MEASURES[indicator]) — один источник подписи для шапки и для
    сообщений об отказе, вместо двух хардкод-таблиц.

    Raises ParsingError: отсутствует обязательная немерная подпись; ни одной подписи меры из
    `measure_codes`; повторяющаяся распознанная подпись.
    """
    label_to_key: dict[str, str] = dict(dimension_labels)
    for code in measure_codes:
        label_to_key[measures.MEASURE_LABEL[code]] = code

    columns: dict[str, int] = {}
    duplicates: dict[str, list[int]] = {}
    for col_idx, value in cells.items():
        if not isinstance(value, str):
            continue
        label = value.strip()
        key = label_to_key.get(label)
        if key is None:
            continue
        if key in columns:
            duplicates.setdefault(label, [columns[key]]).append(col_idx)
        columns[key] = col_idx

    if duplicates:
        details = "; ".join(
            f"«{label}» в столбцах {', '.join(_col_letter(c) for c in cols)}"
            for label, cols in duplicates.items()
        )
        raise ParsingError(
            f"Шапка плоской раскладки содержит повторяющуюся подпись: {details}",
            sheet=sheet_name,
            row=row_idx,
        )

    missing = [label for label in required_labels if label_to_key[label] not in columns]
    if missing:
        raise ParsingError(
            f"Шапка плоской раскладки без обязательных столбцов: {', '.join(missing)}",
            sheet=sheet_name,
            row=row_idx,
        )
    if not any(code in columns for code in measure_codes):
        measure_labels = ", ".join(measures.MEASURE_LABEL[code] for code in measure_codes)
        raise ParsingError(
            f"Шапка плоской раскладки не содержит ни одного столбца меры ({measure_labels})",
            sheet=sheet_name,
            row=row_idx,
        )
    return columns


def _read_flat_row_measures(
    cells: dict[int, object],
    columns: dict[str, int],
    measure_codes: tuple[str, ...],
    sheet_name: str,
    row_idx: int,
) -> dict[str, Decimal]:
    """Меры строки плоской раскладки: {код: значение}, без `None` (research.md R4).

    Общая для `_parse_flat_annual`/`_parse_flat_operational` — пустая ячейка меры пропускается
    (PR-EMPTY, «мера отсутствует», не 0), нечисловое значение — детерминированный отказ.
    """
    measure_values: dict[str, Decimal] = {}
    for measure_code in measure_codes:
        col_idx = columns.get(measure_code)
        if col_idx is None:
            continue
        value = cells.get(col_idx)
        if value is None:
            continue  # пустая ячейка = мера отсутствует (PR-EMPTY), не значение 0
        if not is_number(value):
            raise ParsingError(
                f"Ячейка меры содержит нечисловое значение: {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )
        if not is_mass_representable(value):
            raise ParsingError(
                f"Значение меры вне допустимого диапазона (не более {MASS_MAX}): {value!r}",
                sheet=sheet_name,
                row=row_idx,
                column=_col_letter(col_idx),
            )
        measure_values[measure_code] = round_mass(value)
    return measure_values


def _consume_leading_service_rows(
    rows_iter,
    *,
    year: int,
    sheet_name: str,
    allow_as_of: bool,
) -> tuple[date | None, int | None, tuple[int, dict[int, object]] | None]:
    """Служебные строки над шапкой ПЛОСКОЙ раскладки (F18, PR-BASIS; обобщение `_detect_
    optional_as_of` из F11.1, которая читала ровно одну строку «На ДД.ММ»).

    Допускается НЕ БОЛЕЕ ОДНОЙ метки батча-основы «Батч-основа: N» (первая непустая ячейка
    строки — так метка живёт и в столбце A плоской раскладки, и в столбце B над блочной, где
    столбец A обязан быть пуст) и — только у оперативной раскладки (`allow_as_of`, прежняя
    семантика) — не более одной строки версии «На ДД.ММ» (столбец A). Повтор любой из них —
    детерминированный отказ: неоднозначное происхождение молча не усредняется.

    Первая строка, не распознанная как служебная, — кандидат шапки и возвращается как
    `pending_row` (дальше её разбирают шапочные проверки); произвольной преамбулы у плоских
    раскладок по-прежнему нет (бриф F18, открытый вопрос №2 — строгое расширение синтаксиса).

    Пустой файл — `(None, None, None)`: отказ «шапка не найдена» остаётся за вызывающим.
    """
    as_of: date | None = None
    capture_id: int | None = None
    pending_row: tuple[int, dict[int, object]] | None = None
    while True:
        next_row = _first_non_blank_row(rows_iter)
        if next_row is None:
            break
        next_row_idx, next_values = next_row
        basis_label = next(iter(next_values.values()))
        if isinstance(basis_label, str):
            basis = parse_basis_label(basis_label)
            if basis is not None:
                if capture_id is not None:
                    raise ParsingError(
                        "Метка батча-основы встречается в файле дважды",
                        sheet=sheet_name,
                        row=next_row_idx,
                    )
                capture_id = basis
                continue
        if allow_as_of:
            as_of_label = next_values.get(1)
            parsed = parse_as_of_label(as_of_label) if isinstance(as_of_label, str) else None
            if parsed is not None:
                if as_of is not None:
                    raise ParsingError(
                        "Строка даты версии «На ДД.ММ[.ГГГГ]» встречается в файле дважды",
                        sheet=sheet_name,
                        row=next_row_idx,
                        column="A",
                    )
                day, month, label_year = parsed
                # Регулярка проверяет только форму «На ДД.ММ[.ГГГГ]», но не календарь: «На 32.13»
                # ей соответствует. Без обёртки date() бросил бы ValueError — необработанное
                # исключение вместо детерминированного отказа (контракт PR-REJECT, принцип IV).
                # 028/П.9: год из строки (при наличии) ПРИОРИТЕТНЕЕ параметра загрузки —
                # краткая форма оставалась на параметре (обратная совместимость).
                try:
                    as_of = date(label_year if label_year is not None else year, month, day)
                except ValueError as exc:
                    raise ParsingError(
                        f"Некорректная дата версии «{str(as_of_label).strip()}»",
                        sheet=sheet_name,
                        row=next_row_idx,
                        column="A",
                    ) from exc
                continue
        pending_row = (next_row_idx, next_values)
        break
    return as_of, capture_id, pending_row


def _parse_flat_operational(
    worksheet: Worksheet, *, year: int, plan_kind: str, indicator: str
) -> tuple[list[PlanOutputRow], date | None, int | None]:
    rows_iter = enumerate(worksheet.iter_rows(), start=1)

    as_of, capture_id, pending_row = _consume_leading_service_rows(
        rows_iter, year=year, sheet_name=worksheet.title, allow_as_of=True
    )

    header = pending_row if pending_row is not None else _first_non_blank_row(rows_iter)
    if header is None:
        raise ParsingError("Оперативный файл пуст — не найдена шапка", sheet=worksheet.title)
    header_row_idx, header_cells = header
    measure_codes = indicators.FLAT_LAYOUT_MEASURES[indicator]
    columns = _parse_flat_header_by_labels(
        header_cells,
        worksheet.title,
        header_row_idx,
        dimension_labels={
            "Период": "period",
            "Направление": "direction",
            "Аналитическая группа": "analytic_group",
        },
        required_labels=_FLAT_OPERATIONAL_REQUIRED_LABELS,
        measure_codes=measure_codes,
    )

    rows_out: list[PlanOutputRow] = []
    seen_keys: set[tuple] = set()

    # П.5 (REQ-5, ФД v7 §2): оперативный план переходящий — «конец N и начало N+1»: все
    # периоды файла принадлежат {year−1, year}. Годы вне окна собираются по всему файлу и
    # отказывают списком (контекст row/column — от первой строки вне окна). Годовая
    # раскладка осталась строго `year` — её проверка ниже не тронута.
    allowed_years = (year - 1, year)
    bad_years: set[int] = set()
    first_bad: tuple[int, int] | None = None

    for row_idx, row in rows_iter:
        cells = _row_cells(row)
        if not cells:
            continue

        period_col = columns["period"]
        period = _cell_period(
            cells.get(period_col), worksheet.title, row_idx, _col_letter(period_col)
        )
        if period.year not in allowed_years:
            bad_years.add(period.year)
            if first_bad is None:
                first_bad = (row_idx, period_col)

        # П.6 (REQ-6): направление — из файла, как у плоской годовой. Сентинел «Итого»
        # («без разбивки», исторические версии) — легальное значение, НЕ отказ (в годовой
        # раскладке он недопустим — там строка-итог порча источника; здесь — заявленный код).
        direction_col = columns["direction"]
        direction_value = cells.get(direction_col)
        if direction_value is None:
            raise ParsingError(
                "Строка плоской раскладки без направления",
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(direction_col),
            )

        group_col = columns["analytic_group"]
        group_value = cells.get(group_col)
        if group_value is None:
            raise ParsingError(
                "Строка плоской раскладки без аналитической группы",
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(group_col),
            )

        measure_values = _read_flat_row_measures(
            cells, columns, measure_codes, worksheet.title, row_idx
        )
        if not measure_values:
            # Обязательные измерения строки уже разобраны — пропуск, не отказ (research.md R4).
            continue

        row_out = PlanOutputRow(
            period=period,
            indicator_code=indicator,
            plan_kind_code=plan_kind,
            direction_code=str(direction_value).strip(),
            analytic_group_code=str(group_value).strip(),
            sheet=worksheet.title,
            row=row_idx,
            column=_col_letter(group_col),
            **measure_values,
        )
        _register_unique(row_out, seen_keys, worksheet.title, row_idx)
        rows_out.append(row_out)

    if first_bad is not None:
        # Отказ до проверки пустого файла: строка вне окна — причина, а не «нет данных»
        # (строки без мер пропускаются и не попадут в rows_out).
        row_idx, col = first_bad
        years_txt = ", ".join(str(y) for y in sorted(bad_years))
        raise ParsingError(
            f"Годы данных ({years_txt}) вне окна оперативной загрузки: допускаются "
            f"{year - 1} и {year} (параметр year={year})",
            sheet=worksheet.title,
            row=row_idx,
            column=_col_letter(col),
        )

    if not rows_out:
        raise ParsingError(
            "Файл плоской раскладки не содержит ни одной строки с данными",
            sheet=worksheet.title,
        )

    return rows_out, as_of, capture_id


def _first_non_blank_row(rows_iter) -> tuple[int, dict[int, object]] | None:
    for row_idx, row in rows_iter:
        cells = _row_cells(row)
        if cells:
            return row_idx, cells
    return None


# ---------------------------------------------------------------------------
# Годовая плоская раскладка (F9.2 «План продаж»; F11.1 обобщена на «План выпуска») — период в
# ячейке (не заголовок столбца), направление и вид договора из данных (не сентинел), набор мер —
# по показателю (`indicators.FLAT_LAYOUT_MEASURES`, research.md R1/R2), не хардкод раскладки.
# ---------------------------------------------------------------------------

#: Немерные подписи годовой плоской раскладки — не показатель-зависимы (research.md R2).
_FLAT_ANNUAL_DIMENSION_LABELS: dict[str, str] = {
    "Период": "period",
    "Направление": "direction",
    "Вид договора": "contract_type",
    "Аналитическая группа": "analytic_group",
}

#: Обязательные подписи — без них шапка не даёт однозначно собрать строку (PR-SALES §5).
_FLAT_ANNUAL_REQUIRED_LABELS: tuple[str, ...] = ("Период", "Направление", "Аналитическая группа")


def _cell_period(
    value: object, sheet_name: str, row_idx: int, column: str
) -> date:
    """Ячейка «Период» как дата — БЕЗ нормализации к 1-му числу (PR-SALES-PERIOD).

    `openpyxl` (`data_only=True`) отдаёт ячейку с датовым форматом как `datetime.datetime`
    (реже `datetime.date`); всё остальное — структурный дефект (дата ожидается, не текст/число).
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None:
        raise ParsingError(
            "Строка плоской раскладки без периода",
            sheet=sheet_name,
            row=row_idx,
            column=column,
        )
    raise ParsingError(
        f"Ячейка «Период» не распознана как дата: {value!r}",
        sheet=sheet_name,
        row=row_idx,
        column=column,
    )


def _parse_flat_annual(
    worksheet: Worksheet, *, year: int, plan_kind: str, indicator: str
) -> tuple[list[PlanOutputRow], int | None]:
    rows_iter = enumerate(worksheet.iter_rows(), start=1)
    # F18: строка метки батча-основы над шапкой — опциональна («На ДД.ММ» годовой плоской
    # раскладке по-прежнему НЕ принадлежит: не распознанная строка станет шапкой-кандидатом
    # и будет отклонена шапочными проверками, как и до этой фичи).
    _as_of, capture_id, pending_row = _consume_leading_service_rows(
        rows_iter, year=year, sheet_name=worksheet.title, allow_as_of=False
    )

    header = pending_row if pending_row is not None else _first_non_blank_row(rows_iter)
    if header is None:
        raise ParsingError("Файл плоской раскладки пуст — не найдена шапка", sheet=worksheet.title)
    header_row_idx, header_cells = header
    measure_codes = indicators.FLAT_LAYOUT_MEASURES[indicator]
    columns = _parse_flat_header_by_labels(
        header_cells,
        worksheet.title,
        header_row_idx,
        dimension_labels=_FLAT_ANNUAL_DIMENSION_LABELS,
        required_labels=_FLAT_ANNUAL_REQUIRED_LABELS,
        measure_codes=measure_codes,
    )

    rows_out: list[PlanOutputRow] = []
    seen_keys: set[tuple] = set()

    for row_idx, row in rows_iter:
        cells = _row_cells(row)
        if not cells:
            continue

        period_col = columns["period"]
        period = _cell_period(
            cells.get(period_col), worksheet.title, row_idx, _col_letter(period_col)
        )
        if period.year != year:
            # PR-SALES-YEAR: год — только проверка параметром, не источник периода (FR-007/FR-008).
            raise ParsingError(
                f"Год данных ({period.year}) не совпадает с параметром загрузки year={year}",
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(period_col),
            )

        direction_col = columns["direction"]
        direction_value = cells.get(direction_col)
        if direction_value is None:
            raise ParsingError(
                "Строка плоской раскладки без направления",
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(direction_col),
            )
        # У этой раскладки нет понятия строки-агрегата (PR-DROP неприменим — контракт §5): строка
        # с меткой сентинела/агрегата других раскладок — не листовой факт, а вероятная порча
        # источника (правка/копипаста из блочного файла); тихий приём удвоил бы сумму по
        # направлению для потребителя (найдено `/speckit-review`).
        if str(direction_value).strip() in (
            _OPERATIONAL_SENTINEL_DIRECTION,
            ANNUAL_AGGREGATE_DIRECTION,
        ):
            raise ParsingError(
                f"Строка-итог («{direction_value}») недопустима в плоской годовой раскладке",
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(direction_col),
            )

        group_col = columns["analytic_group"]
        group_value = cells.get(group_col)
        if group_value is None:
            raise ParsingError(
                "Строка плоской раскладки без аналитической группы",
                sheet=worksheet.title,
                row=row_idx,
                column=_col_letter(group_col),
            )

        contract_type_col = columns.get("contract_type")
        contract_type_value = cells.get(contract_type_col) if contract_type_col is not None else None

        measure_values = _read_flat_row_measures(
            cells, columns, measure_codes, worksheet.title, row_idx
        )
        if not measure_values:
            # Обязательные измерения строки уже разобраны выше — пропуск, не отказ (research.md
            # R4): без него оператору пришлось бы заполнить каждую строку сгенерированного
            # шаблона, а не только те, для которых есть план.
            continue

        row_out = PlanOutputRow(
            period=period,
            indicator_code=indicator,
            plan_kind_code=plan_kind,
            direction_code=str(direction_value).strip(),
            analytic_group_code=str(group_value).strip(),
            contract_type_code=(
                str(contract_type_value).strip() if contract_type_value is not None else None
            ),
            sheet=worksheet.title,
            row=row_idx,
            column=_col_letter(group_col),
            **measure_values,
        )
        _register_unique(row_out, seen_keys, worksheet.title, row_idx)
        rows_out.append(row_out)

    if not rows_out:
        raise ParsingError(
            "Файл плоской раскладки не содержит ни одной строки с данными",
            sheet=worksheet.title,
        )

    return rows_out, capture_id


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
    file_bytes: bytes,
    *,
    plan_kind: PlanKind,
    year: int,
    indicator: str = INDICATOR_CODE,
) -> list[SourceAggregate]:
    """Собрать отбрасываемые агрегатные ячейки источника («ИТОГ», подытоги, столбец «Год»).

    Оперативная раскладка не содержит агрегатов по контракту (`parsing-rules.md` §2) — для неё
    всегда пустой список; плоская раскладка «Плана продаж» (F9.2) — тоже, у неё нет строк-агрегатов
    вовсе (FR-012, `contracts/reconciliation-by-measure.md` §3); годовая блочная раскладка
    разбирается вторым проходом, не затрагивающим `parse_plan_output`/`_parse_annual`.

    ПРЕДУСЛОВИЕ (не проверяется в рантайме): `file_bytes` уже успешно прошли `parse_plan_output`
    с теми же `plan_kind`/`year`/`indicator` — иначе структурная ошибка поднимется здесь как
    `ParsingError`, но без координат уровня отдельной листовой ячейки, которые дал бы основной парсер.
    """
    if plan_kind != "Годовой":
        return []
    if indicators.LAYOUT_BY_INDICATOR.get(indicator) != "block":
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
    any_header_found = False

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
            # Преамбула (F9.2): тот же критерий, что в `_parse_annual` — до первого успешно
            # распознанного заголовка блока, столбец A пуст. Оба прохода ОБЯЗАНЫ видеть одну и ту
            # же преамбулу одинаково, иначе эта функция упала бы на титульной строке, которую
            # `_parse_annual` уже научился пропускать (research.md R1).
            if not any_header_found and cells.get(1) is None:
                continue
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
            any_header_found = True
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
