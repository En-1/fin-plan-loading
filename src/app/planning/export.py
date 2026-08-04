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
#: дальнейшей обработки (R3), хотя на экране (F7.2) он уже не показывается.
_HEADERS = (
    "Версия",
    "Дата загрузки",
    "Период",
    "Показатель",
    "Вид плана",
    "Направление",
    "Код группы",
    "Аналитическая группа",
    "Масса, г",
)

#: 1-based номер колонки «Дата загрузки» в `_HEADERS` — для явного `number_format` (см. ниже).
_LOADED_AT_COLUMN = 2


def _cell_value(row: dict[str, Any], key: str) -> Any:
    value = row[key]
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


def build_batches_workbook(rows: list[dict[str, Any]]) -> bytes:
    """Собрать `.xlsx`: один лист, строки — как в `GET /batches/rows` (без пагинации).

    «Дата загрузки» — значение-ДАТА (не datetime) с явным форматом `yyyy-mm-dd`: смена формата
    ячейки пользователем в Excel не должна заново показать время (`research.md` R9) — в отличие
    от JSON-ответов `/batches`/`/batches/rows`, где `loaded_at` остаётся полным (ключ версии).
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "План выпуска"
    sheet.append(_HEADERS)
    for row in rows:
        sheet.append(
            [
                _cell_value(row, "load_batch_id"),
                row["loaded_at"].date(),
                _cell_value(row, "period"),
                _cell_value(row, "indicator_name"),
                _cell_value(row, "plan_kind_code"),
                _cell_value(row, "direction_code"),
                _cell_value(row, "analytic_group_code"),
                _cell_value(row, "analytic_group_name"),
                _cell_value(row, "mass_g"),
            ]
        )
        sheet.cell(row=sheet.max_row, column=_LOADED_AT_COLUMN).number_format = "yyyy-mm-dd"
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
