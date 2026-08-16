"""Доменные типы приёма захвата: метаданные версии, отказы, сводка результата.

Модуль чистый: без FastAPI, без SQLAlchemy, без обращения к времени. Всё, что здесь есть,
проверяется без БД и без HTTP.

Разделение отказов существенно и повторяет требование заказчика:

  - `CaptureRejectedError` — **дефект содержимого или метаданных** (HTTP 422). Несёт код
    причины и, где применимо, координаты: номер строки набора и имя колонки.
  - `CaptureConflictError` — **конфликт** (HTTP 409): на момент и гранулярность уже есть
    версия с другим отпечатком, либо отпечаток совпал, а объявленные характеристики от
    сохранённых отличаются.

Граница между ними — не косметика. Первичная публикация, где объявленное число строк не
сходится с фактическим, это дефект запроса (422); конфликт — это когда клиент утверждает
«то же содержимое», предъявляя другое (409).
"""
from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

log = logging.getLogger("fin_plan.capture.models")

#: Гранулярности захвата. `summary` — суточная (~900 строк), `detail` — недельная
#: (50–150 тыс. строк), она же несёт строки с `use_flag = 0`.
GRAIN_SUMMARY = "summary"
GRAIN_DETAIL = "detail"
GRAINS: tuple[str, ...] = (GRAIN_SUMMARY, GRAIN_DETAIL)

#: Единственный статус, попадающий в регистр: неуспешная публикация записи не создаёт
#: (критерий приёмки «после отказа — ноль записей» понимается буквально).
STATUS_ACCEPTED = "accepted"

#: Отпечаток — SHA-256 в шестнадцатеричном виде. Для сервиса это НЕПРОЗРАЧНАЯ строка:
#: длина и алфавит проверяются, значение — нет (пересчёт означал бы вторую реализацию
#: канонизации владельца, а две реализации одного пути расходятся, а не проверяют себя).
FINGERPRINT_LENGTH = 64

#: Предел `capture_batch.loaded_by` (NVARCHAR(255)).
LOADED_BY_MAX = 255

#: Потолок объявленного числа строк. Проверяется ДО открытия транзакции: заведомо
#: невыполнимую публикацию (декартово соединение или зацикленный экспорт у владельца)
#: надо отклонить сразу, а не после того, как миллионы строк прошли через БД и откатились.
#: Верхняя граница объёма по решению владельца — 150 тыс.; здесь запас почти на порядок.
ROW_COUNT_MAX = 1_000_000

#: Сколько символов значения из входного файла показывать в сообщении об отказе. Ячейка CSV
#: может быть до 128 КиБ, а сообщение уходит и в HTTP-ответ, и в лог. Та же конвенция, что
#: в выходном контуре (`planning/writer.py`); общего модуля не заводим — контуры разделены
#: намеренно (конституция v1.2.0, принцип I), и трёхстрочный помощник этого не стоит.
LISTED_VALUE_MAX = 60

HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def shortened(value: str) -> str:
    """Обрезать значение для сообщения об отказе."""
    return value if len(value) <= LISTED_VALUE_MAX else value[: LISTED_VALUE_MAX - 1] + "…"


def encode_unknown_codes(codes: Sequence[str]) -> str | None:
    """Список неизвестных кодов групп документом; `None`, если их не было.

    `None`, а не пустой массив: «неизвестных не встретилось» и «поле не заполняли» здесь
    одно и то же состояние, и заводить для него два представления незачем.
    """
    if not codes:
        return None
    return json.dumps(sorted(codes), ensure_ascii=False)


def decode_unknown_codes(document: str | None) -> tuple[str, ...]:
    if not document:
        return ()
    try:
        codes = json.loads(document)
    except (json.JSONDecodeError, ValueError):
        # Документ мог быть записан прежней версией сервиса; терять из-за него чтение всей
        # версии нельзя — это диагностика, а не данные захвата.
        log.warning("Не удалось разобрать unknown_group_codes: %r", document)
        return ()
    return tuple(str(code) for code in codes) if isinstance(codes, list) else ()


@dataclass(eq=False)
class CaptureRejectedError(Exception):
    """Детерминированный отказ по содержимому. Регистр при этом не меняется.

    `code` — машинный признак причины для клиента-автомата: `meta_invalid`,
    `gzip_invalid`, `encoding_invalid`, `header_mismatch`, `row_invalid`,
    `row_count_mismatch`, `checksum_mismatch`.
    """

    message: str
    code: str = "row_invalid"
    row: int | None = None
    column: str | None = None

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

    def as_detail(self) -> dict[str, Any]:
        detail: dict[str, Any] = {"error": self.code, "message": self.message}
        if self.row is not None:
            detail["row"] = self.row
        if self.column is not None:
            detail["column"] = self.column
        return detail


@dataclass(eq=False)
class CaptureConflictError(Exception):
    """Конфликт с уже опубликованной версией на тот же момент и гранулярность.

    `code`: `fingerprint_conflict` — предъявлен другой отпечаток; `checksum_conflict` —
    отпечаток тот же, а объявленные число строк или контрольные суммы отличаются от
    сохранённых, то есть клиент выдаёт другое содержимое за то же самое.
    """

    message: str
    code: str
    capture_id: int
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

    def as_detail(self) -> dict[str, Any]:
        return {
            "error": self.code,
            "message": self.message,
            "capture_id": self.capture_id,
            **self.details,
        }


@dataclass(frozen=True, slots=True)
class CaptureMeta:
    """Метаданные публикуемой версии — разобранная часть `meta` запроса."""

    as_of: datetime
    grain: str
    fingerprint: str
    row_count: int
    checksum_qty_pcs: Decimal
    checksum_mass_g: Decimal
    #: Диагностика источников владельца КАК ПРИСЛАНА. Сервис её не интерпретирует:
    #: состав метрик принадлежит владельцу и уточняется им (решение /speckit-clarify).
    source_diagnostics: dict[str, Any] | None = None

    def diagnostics_document(self) -> str | None:
        """Диагностика в виде документа для хранения; `None`, если её не прислали."""
        if self.source_diagnostics is None:
            return None
        return json.dumps(self.source_diagnostics, ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True, slots=True)
class CaptureAccepted:
    """Сводка состоявшейся публикации — вход для ответа эндпоинта.

    `created` различает «создана новая версия» (201) и «идемпотентный повтор» (200).
    Различие несут И код ответа, И это поле: код нужен автомату, а поле переживает
    промежуточные прокси, нормализующие статус.
    """

    capture_id: int
    created: bool
    as_of: datetime
    grain: str
    fingerprint: str
    row_count: int
    checksum_qty_pcs: Decimal
    checksum_mass_g: Decimal
    status: str
    loaded_at: datetime
    loaded_by: str
    unknown_analytic_group_codes: tuple[str, ...] = ()


def parse_capture_meta(raw: str | bytes) -> CaptureMeta:
    """Разобрать и проверить `meta`. Смысл диагностики не интерпретируется.

    Raises:
        CaptureRejectedError: `meta` не объект JSON, отсутствует обязательное поле либо
            значение не проходит структурную проверку.
    """
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _meta_error("meta должен быть в кодировке UTF-8") from exc
    try:
        document = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise _meta_error(f"meta не является корректным JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise _meta_error("meta должен быть объектом JSON")

    grain = _required_str(document, "grain")
    if grain not in GRAINS:
        raise _meta_error(
            f"Неизвестная гранулярность «{shortened(grain)}»: допустимы {', '.join(GRAINS)}"
        )

    fingerprint = _required_str(document, "fingerprint")
    if len(fingerprint) != FINGERPRINT_LENGTH or not set(fingerprint) <= HEX_DIGITS:
        raise _meta_error(
            f"Отпечаток должен быть {FINGERPRINT_LENGTH} шестнадцатеричными символами, "
            f"получено {len(fingerprint)}"
        )

    row_count = document.get("row_count")
    # `bool` — подкласс `int`, и `True` прошёл бы проверку как число.
    if not isinstance(row_count, int) or isinstance(row_count, bool) or row_count < 1:
        raise _meta_error(
            "row_count должен быть целым числом не меньше 1: версия из нуля строк не "
            "публикуется"
        )
    if row_count > ROW_COUNT_MAX:
        raise _meta_error(
            f"row_count {row_count} превышает предел {ROW_COUNT_MAX}: такой объём не "
            "предусмотрен контрактом (не более 150 тыс. строк на публикацию) и, скорее "
            "всего, означает дефект выборки на стороне владельца данных"
        )

    checksums = document.get("checksums")
    if not isinstance(checksums, dict):
        raise _meta_error("checksums должен быть объектом с полями qty_pcs и mass_g")

    diagnostics = document.get("source_diagnostics")
    if diagnostics is not None and not isinstance(diagnostics, dict):
        raise _meta_error("source_diagnostics должен быть объектом JSON либо отсутствовать")

    return CaptureMeta(
        as_of=_parse_as_of(_required_str(document, "as_of")),
        grain=grain,
        fingerprint=fingerprint,
        row_count=row_count,
        checksum_qty_pcs=_parse_checksum(checksums, "qty_pcs"),
        checksum_mass_g=_parse_checksum(checksums, "mass_g"),
        source_diagnostics=diagnostics,
    )


def _meta_error(message: str) -> CaptureRejectedError:
    return CaptureRejectedError(message, code="meta_invalid")


def _required_str(document: dict[str, Any], key: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _meta_error(f"meta.{key} обязателен и должен быть непустой строкой")
    return value.strip()


def _parse_as_of(value: str) -> datetime:
    """Момент захвата: ISO-8601 БЕЗ часового пояса и обязательно со временем.

    Зона отклоняется, а не приводится: `as_of` — идентичность версии, и тихий перевод в
    другой момент означал бы, что опубликована версия не на тот момент, который объявил
    владелец, — а обнаружилось бы это только при сверке.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise _meta_error(
            f"meta.as_of должен быть моментом в формате ISO-8601, получено «{shortened(value)}»"
        ) from exc
    if parsed.tzinfo is not None:
        raise _meta_error(
            f"meta.as_of не должен содержать часовой пояс, получено «{shortened(value)}»: "
            "момент захвата хранится как есть и не переводится в другую зону"
        )
    if "T" not in value and " " not in value:
        raise _meta_error(
            f"meta.as_of должен содержать время, получено «{shortened(value)}»: одной даты "
            "недостаточно, чтобы отличить два прогона одних суток"
        )
    return parsed


def _parse_checksum(checksums: dict[str, Any], key: str) -> Decimal:
    """Контрольная сумма меры. Передаётся СТРОКОЙ — иначе разбор JSON теряет точность.

    Числовой литерал JSON становится двоичным с плавающей точкой, и `987654.321`
    перестаёт быть равным самому себе ещё до сравнения.
    """
    value = checksums.get(key)
    if not isinstance(value, str):
        raise _meta_error(
            f"checksums.{key} должен передаваться строкой: числовой литерал JSON теряет "
            "точность десятичного значения"
        )
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise _meta_error(f"checksums.{key} не является десятичным числом: «{shortened(value)}»") from exc
    if not parsed.is_finite():
        raise _meta_error(f"checksums.{key} должен быть конечным числом: «{shortened(value)}»")
    return parsed
