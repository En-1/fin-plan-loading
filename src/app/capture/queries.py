"""Чтение регистра выборки — только SELECT (F8.1).

Модуль знает про SQLAlchemy, но НЕ про FastAPI. Ни одна функция здесь не изменяет ни
регистр, ни журнал.

Две обязательные операции выбора версии (§8 контракта владельца) — «последняя» и
«последняя заданной гранулярности» — выражаются одним разрешением: `resolve_capture_id`.
Вторая обязательна не для удобства: в недельный день потребителю, которому нужна лёгкая
суточная выборка, нельзя отдавать тяжёлую недельную.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.capture.csv_reader import (
    COLUMNS_BALANCES,
    COLUMNS_DETAIL_EXTENDED,
    COLUMNS_SALES,
    COLUMNS_SUMMARY_EXTENDED,
)
from app.capture.models import (
    GRAIN_BALANCES,
    GRAIN_DETAIL,
    GRAIN_SALES,
    GRAIN_SUMMARY,
    STATUSES_WITHOUT_ROWS,
    decode_unknown_codes,
)
from db.models import CaptureBatch, CaptureRow

#: Колонки ответа чтения по зерну (F17): один кодовый путь для всех гранулярностей —
#: различие только в наборе колонок. Для `summary`/`detail` кортежи те же, что до F17
#: (в том же порядке), поэтому форма их ответов не меняется; у `balances` — 13 колонок
#: зерна. Колонок, которых нет на гранулярности, в ответе нет ВООБЩЕ — не `null`
#: (та же семантика, что detail-полей у суточной выборки).
RESPONSE_COLUMNS_BY_GRAIN: dict[str, tuple[str, ...]] = {
    GRAIN_SUMMARY: COLUMNS_SUMMARY_EXTENDED,
    GRAIN_DETAIL: COLUMNS_DETAIL_EXTENDED,
    GRAIN_BALANCES: COLUMNS_BALANCES,
    GRAIN_SALES: COLUMNS_SALES,
}


@dataclass(eq=False)
class CaptureNotFoundError(Exception):
    """Версия не найдена либо регистр (заданной гранулярности) пуст."""

    message: str

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


@dataclass(eq=False)
class CaptureGrainMismatchError(Exception):
    """Заданы и `capture_id`, и `grain`, но версия другой гранулярности.

    Отдать «не то» молча хуже отказа: потребитель опирается на неверное представление о
    версии, а обнаружит это только на числах.
    """

    message: str

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


async def latest_capture_batches(
    session: AsyncSession,
    *,
    grain: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> tuple[int, list[CaptureBatch]]:
    """Версии от самой свежей к более старым; `total` — число подходящих под фильтр.

    Упорядочение полное — `(as_of, capture_id)`: двух версий на один момент в рамках
    гранулярности не бывает, но порядок не должен зависеть от плана запроса.
    """
    condition = [CaptureBatch.grain == grain] if grain else []
    total = await session.scalar(
        select(func.count()).select_from(CaptureBatch).where(*condition)
    )
    result = await session.execute(
        select(CaptureBatch)
        .where(*condition)
        .order_by(CaptureBatch.as_of.desc(), CaptureBatch.capture_id.desc())
        .limit(limit)
        .offset(offset)
    )
    return int(total or 0), list(result.scalars())


async def resolve_capture_version(
    session: AsyncSession, *, capture_id: int | None = None, grain: str | None = None
) -> CaptureBatch:
    """Разрешить, какую версию читать.

    | `capture_id` | `grain` | что происходит |
    |---|---|---|
    | задан | не задан | читается эта версия |
    | задан | задан | эта версия; несовпадение гранулярности — отказ |
    | не задан | задан | последняя версия заданной гранулярности |
    | не задан | не задан | последняя версия вообще |
    """
    if capture_id is not None:
        batch = await session.get(CaptureBatch, capture_id)
        if batch is None:
            raise CaptureNotFoundError(f"Версия захвата {capture_id} не найдена")
        if grain is not None and batch.grain != grain:
            raise CaptureGrainMismatchError(
                f"Версия {capture_id} имеет гранулярность «{batch.grain}», "
                f"а запрошена «{grain}»"
            )
        return batch

    _, batches = await latest_capture_batches(session, grain=grain, limit=1)
    if not batches:
        suffix = f" гранулярности «{grain}»" if grain else ""
        raise CaptureNotFoundError(f"В регистре нет ни одной версии захвата{suffix}")
    return batches[0]


def _row_condition(capture_id: int, source_code: str | None) -> list[Any]:
    condition: list[Any] = [CaptureRow.capture_id == capture_id]
    if source_code:
        condition.append(CaptureRow.source_code == source_code)
    return condition


def rows_are_hidden(batch: CaptureBatch) -> bool:
    """Отдаются ли строки этой версии потребителю (F8.2).

    Версия в состоянии `purging` или `purged` строк НЕ отдаёт. Для `purged` это очевидно —
    их нет. Для `purging` существенно: строки там физически ещё есть (частично), и отдать
    их означало бы МОЛЧА вернуть неполный набор при объявленном `row_count` 150 000.
    Именно ради этого случая промежуточное состояние и введено.

    Политика живёт здесь, а не в веб-адаптере: адаптер переводит доменный исход в HTTP-код
    и прикладных решений не принимает.
    """
    return batch.status in STATUSES_WITHOUT_ROWS


async def count_capture_rows(
    session: AsyncSession, batch: CaptureBatch, *, source_code: str | None = None
) -> int:
    """Сколько строк версии подходит под фильтр. У очищаемой и очищенной версии — 0.

    Ноль возвращается БЕЗ обращения к таблице строк: у версии в `purging` там могут лежать
    остатки, и посчитать их значило бы отдать потребителю число, которого он не увидит в
    страницах.
    """
    if rows_are_hidden(batch):
        return 0
    total = await session.scalar(
        select(func.count())
        .select_from(CaptureRow)
        .where(*_row_condition(batch.capture_id, source_code))
    )
    return int(total or 0)


async def fetch_capture_rows(
    session: AsyncSession,
    batch: CaptureBatch,
    *,
    source_code: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[CaptureRow]:
    """Строки версии постранично. Порядок — `row_no`, то есть порядок публикации.

    Он же делает постраничное чтение воспроизводящим отправленный набор ПОСТРОЧНО:
    сравнение как множеств пропустило бы перестановку и дубли.

    Для очищаемой и очищенной версии возвращается пустой список — успешный ответ, а не
    отказ: версия существует, и `404` читался бы как «версии нет». Правило записано в
    контракте чтения (§5), потому что иначе пустой набор при непустом `row_count`
    выглядит дефектом сервиса.
    """
    if rows_are_hidden(batch):
        return []
    result = await session.execute(
        select(CaptureRow)
        .where(*_row_condition(batch.capture_id, source_code))
        .order_by(CaptureRow.row_no)
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars())


def batch_to_jsonable(batch: CaptureBatch) -> dict[str, Any]:
    """Сводка версии для ответа. Диагностика отдаётся В ТОМ ВИДЕ, в каком принята."""
    return {
        "capture_id": batch.capture_id,
        "as_of": batch.as_of.isoformat(),
        "grain": batch.grain,
        "fingerprint": batch.fingerprint,
        "row_count": batch.row_count,
        "checksums": {
            "qty_pcs": decimal_to_str(batch.checksum_qty_pcs),
            "mass_g": decimal_to_str(batch.checksum_mass_g),
            "mass_fine_g": decimal_to_str(batch.checksum_mass_fine_g),
            # F20: у `sales` — заявленная сумма меры; у прочих зерён — null
            # («мера не заявлена»), единая точка сериализации `decimal_to_str`.
            "cost_rub": decimal_to_str(batch.checksum_cost_rub),
        },
        "status": batch.status,
        # Признак очистки строк (F8.2). `null` = строки не удалялись. Вместе со `status`
        # он и позволяет потребителю отличить «строки истекли» от «версия пустая» —
        # версий из нуля строк регистр не принимает, поэтому третьего варианта нет.
        "rows_purged_at": batch.rows_purged_at.isoformat() if batch.rows_purged_at else None,
        "loaded_at": batch.loaded_at.isoformat(),
        "loaded_by": batch.loaded_by,
        "unknown_analytic_group_codes": list(decode_unknown_codes(batch.unknown_group_codes)),
        "source_diagnostics": _document(batch.source_diagnostics),
    }


def row_to_jsonable(row: CaptureRow, grain: str) -> dict[str, Any]:
    """Строка версии. Форма СЛЕДУЕТ гранулярности: у суточной полей `detail` нет вовсе.

    Не `null`, а отсутствие ключа: `null` потребитель прочитал бы как «поле есть, значение
    пустое», а у суточной выборки этих полей не существует в принципе. Один кодовый путь
    по зерну (F17): набор колонок берётся из `RESPONSE_COLUMNS_BY_GRAIN`, отдельной ветки
    логики под конкретное зерно нет — критерий 3 приёмки соседей.
    """
    item: dict[str, Any] = {"row_no": row.row_no}
    for column in RESPONSE_COLUMNS_BY_GRAIN[grain]:
        item[column] = _scalar(getattr(row, column))
    return item


def _scalar(value: Any) -> Any:
    if isinstance(value, Decimal):
        return decimal_to_str(value)
    if isinstance(value, bytes):
        # Ссылка отдаётся 32 hex в НИЖНЕМ регистре: на входе допускается любой,
        # хранятся 16 байт, поэтому регистр исходной записи не сохраняется — и не обещан.
        return value.hex()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def decimal_to_str(value: Decimal | None) -> str | None:
    """Меры и суммы — строкой: через `float` третий знак `NUMERIC(18,3)` терялся бы.

    Без ведущего подчёркивания (в отличие от прочих хелперов модуля): переиспользуется
    `routers/capture.py` для тех же полей на приёме и в аудите удаления (F8.4) — единая точка
    сериализации `Decimal | None`, а не две расходящиеся копии одной строки кода.
    """
    return None if value is None else str(value)


def _document(raw: str | None) -> Any:
    """Диагностика хранится документом; отдаём разобранной, но не интерпретируем."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        # Чужой документ не должен ломать чтение всей версии — отдаём как есть.
        return raw
