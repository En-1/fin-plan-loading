"""Выгрузка загруженных версий регистра в `.xlsx` (F7.1).

Чистая функция: принимает уже прочитанные строки (список словарей — тот же состав, что отдаёт
`queries.fetch_batch_rows`), не знает ни про FastAPI, ни про SQLAlchemy. `openpyxl` — уже
зависимость сервиса (F3, чтение Excel); здесь та же библиотека используется для записи.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook

#: Заголовки — человекочитаемые (не имена полей JSON). «Показатель» добавлен в F7.2 (стал
#: фильтруемым полем — скрывать его из файла означало бы, что файл не проверить оффлайн на
#: соответствие фильтру, `research.md` R3). «Код группы» остаётся — технический ключ для
#: дальнейшей обработки (R3), хотя на экране (F7.2) он уже не показывается. «Вид договора»
#: добавлен БЕЗУСЛОВНО в F9.3 (Р3 task-spec F9.3, research.md «Итог») — независимо от того, несёт
#: ли конкретный показатель разрез фактически; без него две строки, различающиеся только видом
#: договора, в файле неотличимы (specs/012-.../research.md R10 — код колонки = отображаемое имя,
#: как у `plan_kind_code`/`direction_code`).
_FIXED_HEADERS = (
    "Версия",
    # F18: метка батча-основы версии — рядом с «Версия» (REQ-2): происхождение версии — батч
    # слепка, из которого файл сформирован (`load_batch.capture_id`); NULL (версия без связи)
    # остаётся пустой ячейкой, не нулём.
    "Батч-основа",
    "Дата загрузки",
    "Период",
    "Показатель",
    "Вид плана",
    "Направление",
    "Код группы",
    "Аналитическая группа",
    "Вид договора",
)

#: 1-based номер колонки «Дата загрузки» в `_FIXED_HEADERS` — для явного `number_format` (см. ниже).
_LOADED_AT_COLUMN = 3

#: Числовой формат ячеек мер (F9.3, research.md R8) — включая уже существующую массу: ячейка была
#: числовой (не текстовой) с F7.1 специально ради возможности считать сумму в Excel, явный формат
#: только делает разрядность видимой без ручной настройки, тип ячейки не меняет.
_MEASURE_NUMBER_FORMAT = "#,##0.00"


def _cell_value(row: dict[str, Any], key: str) -> Any:
    # `.get`, не `[]` (найдено `/speckit-review`, S1): `measure_columns` приходят из
    # `dict_plan_measure` (данные), а не из фиксированного перечня — мера, добавленная в
    # справочник без синхронной правки `queries.fetch_batch_rows`, не должна ронять выгрузку 500-й,
    # только показать пустую ячейку (тот же исход, что и для мер с `None`).
    value = row.get(key)
    if isinstance(value, Decimal):
        # Единственное место сервиса, где точность Decimal осознанно приносится в жертву
        # представлению в Excel: openpyxl не умеет писать Decimal напрямую, а числовая ячейка
        # (не строка) даёт возможность считать сумму в самом Excel. В JSON-ответах (queries.py,
        # writer.py, reconciliation.py) — наоборот, всегда строка, без этого компромисса.
        return float(value)
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return value
    return value


#: Имя листа-приложения со списком очищенных версий (F10). Отдельный ЛИСТ, а не примечание в
#: основном: примечание сдвинуло бы индексы строк и сломало оффлайн-разбор файла, ради которого
#: плоская таблица F7.1 и существует. Лист виден при открытии и не может быть принят за данные.
PURGED_SHEET_TITLE = "Очищенные версии"

_PURGED_HEADERS = ("Версия", "Файл", "Строк при загрузке", "Строки удалены")


def build_batches_workbook(
    rows: list[dict[str, Any]],
    measure_columns: list[dict[str, Any]],
    sheet_title: str,
    purged_batches: list[dict[str, Any]] | None = None,
) -> bytes:
    """Собрать `.xlsx`: один лист, строки — как в `GET /batches/rows` (без пагинации).

    «Дата загрузки» — значение-ДАТА (не datetime) с явным форматом `yyyy-mm-dd`: смена формата
    ячейки пользователем в Excel не должна заново показать время (`research.md` R9) — в отличие
    от JSON-ответов `/batches`/`/batches/rows`, где `loaded_at` остаётся полным (ключ версии).

    `measure_columns` — УЖЕ отобранные и упорядоченные вызывающим колонки мер (F9.3,
    `queries.select_measure_columns`, правило Р2/Р4 в `contracts/measure-column-selection-rule.md`
    specs/012-.../): здесь функция ЧИСТАЯ и не решает, какие меры показывать — только как их
    записать. Каждый элемент — `{"code": ..., "name": ...}`; заголовок — `name` (источник —
    `dict_plan_measure.name`, research.md R9), значение ячейки — `row[code]`, пустая мера (`None`)
    остаётся пустой ячейкой через уже существующую обработку в `_cell_value` (Р6).

    `sheet_title` — F9.3 (найдено `/speckit-verify`, З-2): до этой правки лист ЛЮБОГО показателя
    назывался «План выпуска» — та же ложь о содержимом, которую FR-012 уже устранил для ИМЕНИ
    ФАЙЛА, только внутри самого файла. Обязательный параметр (без дефолта, найдено
    `/speckit-review`, N1: дефолт-заглушка воспроизвёл бы ровно ту ложь, ради устранения которой
    его ввели, если будущий вызывающий его забудет) — единственный вызывающий
    (`routers/plan_output.py`) вычисляет значение тем же guard'ом, что и слаг имени файла (один
    показатель, ЕСТЬ в `_INDICATOR_FILENAME_SLUGS` → его название; иначе — нейтральное «Планы»).

    `purged_batches` — F10: версии из выборки, строки которых удалены (или удаляются). Если список
    непуст, книга получает ДОПОЛНИТЕЛЬНЫЙ лист «Очищенные версии». Без него файл выглядел бы
    полной выгрузкой запрошенных версий, хотя часть данных в него не попала — то самое «неполное
    как полное», которое FR-018 запрещает. Пустой список (или `None`) листа не создаёт: лишний
    пустой лист в каждом файле был бы шумом, а его отсутствие здесь ЗНАЧИМО — очищенных версий в
    выборке нет.
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_title
    headers = (*_FIXED_HEADERS, *(column["name"] for column in measure_columns))
    sheet.append(headers)
    measure_column_start = len(_FIXED_HEADERS) + 1  # 1-based, первая колонка меры
    for row in rows:
        sheet.append(
            [
                _cell_value(row, "load_batch_id"),
                _cell_value(row, "capture_id"),
                row["loaded_at"].date(),
                _cell_value(row, "period"),
                _cell_value(row, "indicator_name"),
                _cell_value(row, "plan_kind_code"),
                _cell_value(row, "direction_code"),
                _cell_value(row, "analytic_group_code"),
                _cell_value(row, "analytic_group_name"),
                _cell_value(row, "contract_type_code"),
                *(_cell_value(row, column["code"]) for column in measure_columns),
            ]
        )
        sheet.cell(row=sheet.max_row, column=_LOADED_AT_COLUMN).number_format = "yyyy-mm-dd"
        for offset in range(len(measure_columns)):
            sheet.cell(
                row=sheet.max_row, column=measure_column_start + offset
            ).number_format = _MEASURE_NUMBER_FORMAT
    if purged_batches:
        _append_purged_sheet(workbook, purged_batches)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _append_purged_sheet(workbook: Workbook, purged_batches: list[dict[str, Any]]) -> None:
    """Лист-приложение: какие версии из выборки очищены и когда.

    `row_count` здесь — объявленное при ЗАГРУЗКЕ число строк, а не «сколько удалили»: у
    очищенной версии первое сохранилось, второе в этом файле не при чём. Колонка названа «Строк
    при загрузке» именно поэтому — «Строк» читалось бы как «столько в файле».
    """
    sheet = workbook.create_sheet(PURGED_SHEET_TITLE)
    sheet.append(_PURGED_HEADERS)
    for batch in purged_batches:
        sheet.append(
            [
                batch["id"],
                batch["source_file"],
                batch["row_count"],
                _cell_value(batch, "rows_purged_at"),
            ]
        )
        sheet.cell(row=sheet.max_row, column=len(_PURGED_HEADERS)).number_format = (
            "yyyy-mm-dd hh:mm:ss"
        )
