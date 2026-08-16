"""Потоковый разбор набора строк захвата: gzip → CSV → порции готовых к вставке строк.

Модуль чистый: без FastAPI и без SQLAlchemy. На вход — двоичный файловый объект, на выход —
порции словарей, каждый из которых по составу ключей совпадает со строкой `capture_row`.

**Почему потоково.** Набор недельной гранулярности — до 150 тыс. строк. Читать его целиком в
память незачем: Starlette и так сохраняет крупное тело запроса во временный файл, и его можно
разбирать по мере чтения. В памяти находится порция (`CHUNK_ROWS`), а не набор.

Потоковость — про ПАМЯТЬ, а не про атомарность: порции вставляются внутри ОДНОЙ транзакции
(`writer.py`), поэтому отказ на любой из них откатывает публикацию целиком.

**Что проверяется, а что нет.** Регистр принадлежит потребителю (конституция v1.2.0,
принцип I): сервис проверяет структуру и правила приёма и НЕ проверяет бизнес-смысл. Поэтому
здесь есть разбор типов, границы значений и длины полей — и нет ни перечня допустимых
источников, ни сверки кода группы со справочником, ни поиска дублей строк.

**Длины проверяются в приложении, а не отдаются СУБД.** Урок F4: значение длиннее
`NVARCHAR(n)` на MS SQL даёт `DataError`, а не `IntegrityError`, то есть 500 вместо
детерминированного отказа, — и на SQLite это не воспроизводится вовсе, поэтому тест
«проходил» бы, а бой падал.
"""
from __future__ import annotations

import csv
import gzip
import io
import zlib
from collections.abc import Iterator
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import IO, Any

from app.capture.models import (
    GRAIN_DETAIL,
    GRAIN_SUMMARY,
    HEX_DIGITS,
    CaptureRejectedError,
    shortened,
)

#: Колонки суточной гранулярности — состав и ПОРЯДОК фиксированы контрактом §3.1.
COLUMNS_SUMMARY: tuple[str, ...] = (
    "period",
    "channel",
    "analytic_group_code",
    "analytic_group_name",
    "source_code",
    "contract_type_d",
    "use_flag",
    "qty_pcs",
    "mass_g",
)

#: Дополнительные колонки недельной гранулярности — контракт §3.2.
COLUMNS_DETAIL_EXTRA: tuple[str, ...] = (
    "request_ref",
    "request_name",
    "plan_ref",
    "plan_name",
    "cw_ref",
    "cw_name",
    "nomenclature_ref",
    "plan_type_name",
)

COLUMNS_DETAIL: tuple[str, ...] = COLUMNS_SUMMARY + COLUMNS_DETAIL_EXTRA

COLUMNS_BY_GRAIN: dict[str, tuple[str, ...]] = {
    GRAIN_SUMMARY: COLUMNS_SUMMARY,
    GRAIN_DETAIL: COLUMNS_DETAIL,
}

#: Предельные длины строковых полей — те же, что у колонок таблицы.
TEXT_LIMITS: dict[str, int] = {
    "channel": 30,
    "analytic_group_code": 5,
    "analytic_group_name": 150,
    "source_code": 20,
    "request_name": 200,
    "plan_name": 200,
    "cw_name": 200,
    "plan_type_name": 150,
}

#: Поля, которые обязаны быть непустыми. `*_name` недельной гранулярности могут быть
#: пустыми: у ссылки-пустышки наименования нет, и это законное состояние источника.
REQUIRED_TEXT: frozenset[str] = frozenset(
    {"channel", "analytic_group_code", "analytic_group_name", "source_code"}
)

REF_COLUMNS: frozenset[str] = frozenset(
    {"request_ref", "plan_ref", "cw_ref", "nomenclature_ref"}
)

BOOL_COLUMNS: frozenset[str] = frozenset({"contract_type_d", "use_flag"})

MEASURE_COLUMNS: tuple[str, ...] = ("qty_pcs", "mass_g")

#: Длина ссылки 1С в шестнадцатеричном виде (16 байт). Пустая ссылка — 32 нуля, а НЕ
#: пустое значение: конвенция владельца убирает особую семантику отсутствия в джойнах.
REF_HEX_LENGTH = 32

#: Мера: NUMERIC(18,3) — не более 3 знаков дробной части и 15 знаков целой.
MEASURE_SCALE = 3
MEASURE_MAX = Decimal(10) ** 15 - Decimal(1) / Decimal(10) ** MEASURE_SCALE
_MEASURE_QUANT = Decimal(1).scaleb(-MEASURE_SCALE)

#: Размер порции. Ограничивает память, а не единицу атомарности: все порции одной
#: публикации вставляются внутри одной транзакции.
CHUNK_ROWS = 5_000

_ZERO = Decimal(0)


class CaptureRowReader:
    """Разбор набора строк порциями с попутным накоплением того, что нужно для сверки.

    После того как порции исчерпаны, доступны `row_count`, `checksum_qty_pcs`,
    `checksum_mass_g` и `unknown_analytic_group_codes`. Считать их вторым проходом было бы
    нельзя: поток одноразовый, а держать набор в памяти ради второго прохода — ровно то,
    чего потоковый разбор и избегает.
    """

    def __init__(
        self,
        stream: IO[bytes],
        grain: str,
        *,
        known_group_codes: frozenset[str] = frozenset(),
        chunk_size: int = CHUNK_ROWS,
        expected_rows: int | None = None,
    ) -> None:
        self._stream = stream
        self._grain = grain
        self._columns = COLUMNS_BY_GRAIN[grain]
        self._known_group_codes = known_group_codes
        self._chunk_size = chunk_size
        #: Объявленное в `meta` число строк. Задано — разбор останавливается на ПЕРВОЙ
        #: лишней строке. Иначе набор, который заведомо закончится отказом (декартово
        #: соединение у владельца вместо 150 тыс. дало бы миллионы), успел бы целиком
        #: проехать через БД в одной транзакции и только потом откатиться: раздутый
        #: журнал, удерживаемая блокировка и съеденное ночное окно ради гарантированного 422.
        self._expected_rows = expected_rows
        self._consumed = False
        self.row_count = 0
        self.checksum_qty_pcs = _ZERO
        self.checksum_mass_g = _ZERO
        self._unknown_group_codes: set[str] = set()

    @property
    def unknown_analytic_group_codes(self) -> tuple[str, ...]:
        """Коды групп, которых нет в зеркале. Строки с ними ПРИНЯТЫ (FR-016)."""
        return tuple(sorted(self._unknown_group_codes))

    def chunks(self) -> Iterator[list[dict[str, Any]]]:
        """Порции разобранных строк. Ленивый генератор: набор в памяти не собирается."""
        if self._consumed:
            # Поток одноразовый: второй проход дал бы пустой результат при удвоенных
            # счётчиках и суммах — то есть тихо испорченную структурную сверку.
            raise RuntimeError("Набор строк захвата уже разобран: повторный проход невозможен")
        self._consumed = True
        with gzip.GzipFile(fileobj=self._stream, mode="rb") as archive:
            # utf-8-sig эквивалентен utf-8 на входе без BOM и снимает BOM, если он есть:
            # отказ «неверный заголовок» из-за невидимого символа диагностируется плохо.
            text = io.TextIOWrapper(archive, encoding="utf-8-sig", newline="")
            reader = csv.reader(text)
            self._read_header(reader)

            chunk: list[dict[str, Any]] = []
            for values in self._iter_raw_rows(reader):
                self.row_count += 1
                if self._expected_rows is not None and self.row_count > self._expected_rows:
                    raise CaptureRejectedError(
                        f"Объявлено {self._expected_rows} строк, а в наборе их больше: "
                        f"разбор остановлен на строке {self.row_count}",
                        code="row_count_mismatch",
                        row=self.row_count,
                    )
                chunk.append(self._build_row(values, self.row_count))
                if len(chunk) >= self._chunk_size:
                    yield chunk
                    chunk = []
            if chunk:
                yield chunk

    # --- чтение ------------------------------------------------------------

    def _read_header(self, reader: Any) -> None:
        try:
            header = next(reader, None)
        except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
            raise _gzip_error(exc) from exc
        except UnicodeDecodeError as exc:
            raise _encoding_error() from exc
        if header is None:
            raise CaptureRejectedError(
                "Набор строк пуст: нет даже строки заголовка", code="header_mismatch"
            )
        actual = tuple(cell.strip() for cell in header)
        if actual != self._columns:
            raise CaptureRejectedError(
                f"Заголовок не соответствует гранулярности «{self._grain}». "
                f"Ожидается: {', '.join(self._columns)}. Получено: {', '.join(actual)}",
                code="header_mismatch",
            )

    def _iter_raw_rows(self, reader: Any) -> Iterator[list[str]]:
        """Обёртка над итерацией: отказы gzip и кодировки всплывают именно здесь.

        `gzip` и `TextIOWrapper` разбирают лениво, поэтому повреждение архива
        обнаруживается не при открытии, а на середине чтения — и должно давать тот же
        детерминированный отказ, что и повреждение в начале.
        """
        while True:
            try:
                values = next(reader, None)
            except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
                raise _gzip_error(exc) from exc
            except UnicodeDecodeError as exc:
                raise _encoding_error() from exc
            except csv.Error as exc:
                raise CaptureRejectedError(
                    f"Набор строк не разбирается как CSV: {exc}",
                    code="row_invalid",
                    row=self.row_count + 1,
                ) from exc
            if values is None:
                return
            if not values:
                # Пустая строка в конце файла — обычный хвост, а не дефект.
                continue
            yield values

    # --- разбор строки -----------------------------------------------------

    def _build_row(self, values: list[str], row_no: int) -> dict[str, Any]:
        if len(values) != len(self._columns):
            raise CaptureRejectedError(
                f"Строка {row_no}: ожидается {len(self._columns)} колонок, "
                f"получено {len(values)}",
                code="row_invalid",
                row=row_no,
            )

        row: dict[str, Any] = {"row_no": row_no}
        for column, raw in zip(self._columns, values, strict=True):
            row[column] = self._parse_value(column, raw, row_no)

        group_code = row["analytic_group_code"]
        if group_code not in self._known_group_codes:
            self._unknown_group_codes.add(group_code)

        self.checksum_qty_pcs += row["qty_pcs"]
        self.checksum_mass_g += row["mass_g"]

        if self._grain == GRAIN_SUMMARY:
            # Поля недельной гранулярности у суточной строки ОТСУТСТВУЮТ. Явные None
            # нужны, чтобы состав ключей всех строк был одинаков: разнородные словари
            # ломают пакетную вставку — SQLAlchemy собирает INSERT по первой строке.
            row.update(dict.fromkeys(COLUMNS_DETAIL_EXTRA))
        return row

    def _parse_value(self, column: str, raw: str, row_no: int) -> Any:
        value = raw.strip()
        if column == "period":
            return _parse_date(value, row_no, column)
        if column in BOOL_COLUMNS:
            return _parse_flag(value, row_no, column)
        if column in MEASURE_COLUMNS:
            return _parse_measure(value, row_no, column)
        if column in REF_COLUMNS:
            return _parse_ref(value, row_no, column)
        return _parse_text(value, column, row_no)


# --- разбор отдельных значений ---------------------------------------------


def _reject(message: str, row_no: int, column: str) -> CaptureRejectedError:
    return CaptureRejectedError(
        f"Строка {row_no}, поле «{column}»: {message}",
        code="row_invalid",
        row=row_no,
        column=column,
    )


def _parse_date(value: str, row_no: int, column: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise _reject(f"ожидается дата в формате ГГГГ-ММ-ДД, получено «{shortened(value)}»", row_no, column) from exc


def _parse_flag(value: str, row_no: int, column: str) -> bool:
    if value not in ("0", "1"):
        raise _reject(f"ожидается 0 или 1, получено «{shortened(value)}»", row_no, column)
    return value == "1"


def _parse_measure(value: str, row_no: int, column: str) -> Decimal:
    """Мера: неотрицательное десятичное, представимое в `NUMERIC(18,3)`.

    Отклоняется реальная потеря точности, а НЕ форма записи. `«1.5000»` — это ровно
    `1.500`, и отказывать в нём нельзя: выгрузки 1С и BI регулярно пишут фиксированное
    число знаков, и такое расхождение форматирования роняло бы всю ночную публикацию 422-м,
    причём починить его на нашей стороне было бы нечем. Значение приводится к трём знакам,
    чтобы и хранение, и контрольные суммы считались в одной шкале.
    """
    if "e" in value.lower():
        raise _reject(
            f"экспоненциальная запись не принимается, получено «{shortened(value)}»",
            row_no,
            column,
        )
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise _reject(
            f"ожидается десятичное число, получено «{shortened(value)}»", row_no, column
        ) from exc
    if not parsed.is_finite():
        raise _reject(
            f"значение должно быть конечным, получено «{shortened(value)}»", row_no, column
        )
    if parsed < _ZERO:
        raise _reject(f"отрицательное значение «{shortened(value)}»", row_no, column)
    if parsed > MEASURE_MAX:
        raise _reject(f"значение превышает допустимое «{shortened(value)}»", row_no, column)
    quantized = parsed.quantize(_MEASURE_QUANT)
    if quantized != parsed:
        raise _reject(
            f"не более {MEASURE_SCALE} знаков дробной части, получено «{shortened(value)}»",
            row_no,
            column,
        )
    return quantized


def _parse_ref(value: str, row_no: int, column: str) -> bytes:
    if len(value) != REF_HEX_LENGTH or not set(value) <= HEX_DIGITS:
        raise _reject(
            f"ссылка должна быть {REF_HEX_LENGTH} шестнадцатеричными символами "
            f"(пустая ссылка — {REF_HEX_LENGTH} нулей), получено «{shortened(value)}»",
            row_no,
            column,
        )
    return bytes.fromhex(value)


def _parse_text(value: str, column: str, row_no: int) -> str:
    if column in REQUIRED_TEXT and not value:
        raise _reject("значение обязательно и не может быть пустым", row_no, column)
    limit = TEXT_LIMITS[column]
    if len(value) > limit:
        raise _reject(
            f"длина {len(value)} превышает допустимые {limit} символов", row_no, column
        )
    return value


def _gzip_error(exc: Exception) -> CaptureRejectedError:
    return CaptureRejectedError(
        f"Набор строк не разбирается как gzip: {exc}", code="gzip_invalid"
    )


def _encoding_error() -> CaptureRejectedError:
    return CaptureRejectedError(
        "Набор строк должен быть в кодировке UTF-8", code="encoding_invalid"
    )
