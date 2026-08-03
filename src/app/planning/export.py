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

#: Заголовки — человекочитаемые (не имена полей JSON); `indicator_code` не включён (research.md R3
#: — единственное значение справочника не несёт информации).
_HEADERS = (
    "Версия",
    "Дата загрузки",
    "Период",
    "Вид плана",
    "Направление",
    "Код группы",
    "Аналитическая группа",
    "Масса, г",
)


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
    """Собрать `.xlsx`: один лист, строки — как в `GET /batches/rows` (без пагинации, без indicator)."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "План выпуска"
    sheet.append(_HEADERS)
    for row in rows:
        sheet.append(
            [
                _cell_value(row, "load_batch_id"),
                _cell_value(row, "loaded_at"),
                _cell_value(row, "period"),
                _cell_value(row, "plan_kind_code"),
                _cell_value(row, "direction_code"),
                _cell_value(row, "analytic_group_code"),
                _cell_value(row, "analytic_group_name"),
                _cell_value(row, "mass_g"),
            ]
        )
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
