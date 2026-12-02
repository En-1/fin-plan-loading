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
#: (50–150 тыс. строк), она же несёт строки с `use_flag = 0`. `balances` — товарные
#: остатки этапа 4 ФинПлана (F17; факт тела 346 516 строк, растёт от слепков по расписанию).
GRAIN_SUMMARY = "summary"
GRAIN_DETAIL = "detail"
GRAIN_BALANCES = "balances"
#: Ежедневный слепок факта продаж соседей (F20, домен 2/Э4): нетто-семантика (возвраты —
#: отрицательные строки), период — бакет месяца (day=1), мера `cost_rub` (18,2) с
#: NULL-семантикой «мера не объявлена для строки».
GRAIN_SALES = "sales"
GRAINS: tuple[str, ...] = (GRAIN_SUMMARY, GRAIN_DETAIL, GRAIN_BALANCES, GRAIN_SALES)

#: Единственный статус, попадающий в регистр ПРИ ПУБЛИКАЦИИ: неуспешная публикация записи
#: не создаёт (критерий приёмки «после отказа — ноль записей» понимается буквально).
STATUS_ACCEPTED = "accepted"

#: Жизненный цикл версии, появившийся в F8.2:
#:
#:   accepted ──▶ purging ──▶ purged                (ретенция)
#:   accepted ──▶ purging ──▶ версии больше нет     (явное удаление)
#:
#: `purging` выставляется ДО удаления первой порции строк, а не после последней. Это не
#: перестраховка: удаление идёт порциями с фиксацией каждой, и если признак ставить в
#: конце, прерванный прогон оставит версию с частью строк — а чтение отдаст неполный
#: набор МОЛЧА, при объявленном `row_count` 150 000. Пометив версию заранее и скрывая
#: строки очищаемой версии на чтении, неполный набор становится ненаблюдаемым при любом
#: исходе прогона.
#:
#: Обратных переходов нет: восстановить удалённые строки нечем, и «разочистить» версию
#: означало бы соврать о её содержимом.
STATUS_PURGING = "purging"
STATUS_PURGED = "purged"

#: Состояния, при которых строки версии НЕ отдаются потребителю. Именно множество, а не
#: сравнение с `purged`: у версии в `purging` строки физически ещё есть (частично), и
#: отдавать их нельзя ровно поэтому.
STATUSES_WITHOUT_ROWS: frozenset[str] = frozenset({STATUS_PURGING, STATUS_PURGED})

#: Перечень значений `status` в схеме НЕ закреплён `CHECK`-ограничением (миграция 0004),
#: поэтому расширение жизненного цикла — изменение кода, а не DDL.

#: Операции удаления — то, что попадает в `capture_purge_run.operation`.
OPERATION_RETENTION = "retention"
OPERATION_DELETE_VERSION = "delete_version"

#: Режим прогона. `dry` — сухой: кандидаты посчитаны, ничего не удалено.
MODE_DRY = "dry"
MODE_REAL = "real"

#: Что случилось с версией в рамках прогона — `capture_purge_item.action`.
ACTION_CANDIDATE = "candidate"
ACTION_ROWS_PURGED = "rows_purged"
ACTION_VERSION_DELETED = "version_deleted"
ACTION_SKIPPED = "skipped"

#: Единственная сегодня причина пропуска: на версию ссылается загрузка плана
#: (`load_batch`) либо строка регистра объявленных входов (`declared_input_row`, Р-6).
SKIP_REASON_PINNED = "pinned"

#: Предел параметров прогона (лимиты и размер порции). Это максимум `INT` целевой СУБД:
#: применённые значения хранятся в журнале прогона колонками `INT`, и большее там не
#: поместится. Без этой границы «щедрый лимит» вида 3 000 000 000 давал бы 500 на вставке
#: записи прогона вместо внятного 422.
PURGE_PARAM_MAX = 2**31 - 1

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
    #: Масса в чистоте (F8.4). `None` — `meta.checksums` не несёт ключ `mass_fine_g` вовсе
    #: (payload до расширения контракта); иначе — заявленная сумма (см. `_parse_optional_
    #: checksum`, ADR-0006).
    checksum_mass_fine_g: Decimal | None
    #: Сумма рублей (F20). `None` — ключ `cost_rub` в `meta.checksums` не заявлен; для зерна
    #: `sales` заявленная сумма ОБЯЗАТЕЛЬНА (сверка в `writer._verify_structure` ловит
    #: отсутствие как `checksum_mismatch`), у прочих зерн ключа быть не должно.
    checksum_cost_rub: Decimal | None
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
    checksum_mass_fine_g: Decimal | None
    #: Сумма рублей версии (F20): заполнена только у `sales` (`cost_rub` объявлена
    #: только на этом зерне); у прочих зерн — NULL, как «мера не объявлена».
    checksum_cost_rub: Decimal | None
    status: str
    loaded_at: datetime
    loaded_by: str
    unknown_analytic_group_codes: tuple[str, ...] = ()


#: Источники ссылки-закрепителя (ОКНО 024, бэклог 021): различение введено из-за
#: числового совпадения id — id загрузки плана и id партии входов из РАЗНЫХ таблиц
#: могут совпасть, и кортеж без источника не различал закрепители (дубль значения
#: завышал `len()` в HTTP-отчёте на единицу). Значения — часть HTTP-контракта 409.
PIN_SOURCE_LOAD_BATCH = "load_batch"
PIN_SOURCE_DECLARED_INPUT = "declared_input"

#: Человекочитаемые имена источников для текстов 409 (HTTP-отчёт оператору).
PIN_SOURCE_LABELS: dict[str, str] = {
    PIN_SOURCE_LOAD_BATCH: "загрузка плана",
    PIN_SOURCE_DECLARED_INPUT: "партия входов",
}


@dataclass(frozen=True, slots=True)
class PinnedRef:
    """Ссылка-закрепитель версии с источником: id загрузки плана или id партии
    регистра входов. Пара `(source, id)` различает закрепители при числовом
    совпадении id из разных таблиц.
    """

    source: str
    id: int


@dataclass(eq=False)
class CapturePinnedError(Exception):
    """Версия закреплена: на неё ссылается загрузка плана или строка регистра
    объявленных входов (HTTP 409).

    409, а не 403: это конфликт с действующим состоянием регистра, а не вопрос прав —
    модели прав в сервисе нет. Тот же код и та же логика, что у конфликта публикации на
    занятый момент.

    `pinned_refs` — закрепители с источником (`PinnedRef`): id загрузок плана и id партий
    регистра входов различены (окно 024, бэклог 021). Прежнее поле `load_batch_ids`
    (смешанный кортеж id без источника) переименовано: имя лгало о содержимом, а с
    введением источника честная структура важнее прежнего имени. Потребитель —
    оператор, автоматических клиентов у 409 нет.
    """

    message: str
    capture_id: int
    pinned_refs: tuple[PinnedRef, ...] = ()

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

    def as_detail(self) -> dict[str, Any]:
        return {
            "error": "capture_pinned",
            "message": self.message,
            "capture_id": self.capture_id,
            "pinned_refs": [
                {"source": ref.source, "id": ref.id} for ref in self.pinned_refs
            ],
        }


@dataclass(frozen=True, slots=True)
class CaptureVersionSnapshot:
    """Состояние одной версии, достаточное для решения об удалении. Без строк захвата.

    Читается ограниченным набором колонок, а НЕ сущностью целиком: у версии есть
    `source_diagnostics` — документ `NVARCHAR(max)`, и тянуть его для каждой из сотен
    версий только чтобы посчитать лимит, значит гонять мегабайты впустую.

    `rows_present` — сколько строк версии лежит в регистре СЕЙЧАС (не то же, что
    `row_count`: у очищенной версии `row_count` остаётся прежним, а строк нет).
    `pinned_refs` — ссылки-закрепители с источником (`PinnedRef`: id загрузок плана
    и id партий регистра входов); пусто = не закреплена.
    """

    capture_id: int
    as_of: datetime
    grain: str
    fingerprint: str
    row_count: int
    checksum_qty_pcs: Decimal
    checksum_mass_g: Decimal
    checksum_mass_fine_g: Decimal | None
    status: str
    rows_purged_at: datetime | None
    rows_present: int
    pinned_refs: tuple[PinnedRef, ...] = ()

    @property
    def pinned(self) -> bool:
        return bool(self.pinned_refs)


@dataclass(frozen=True, slots=True)
class PurgeCandidate:
    """Версия, попавшая в план прогона, и что с ней предполагается сделать.

    `skip_reason` заполнен ⇒ версия НЕ будет затронута; она в плане, чтобы оператор видел,
    что удерживает историю, а не догадывался.

    `resumed` ⇒ версия уже была в состоянии очистки: её взяли на дочистку, а не по лимиту.
    """

    version: CaptureVersionSnapshot
    rows_planned: int
    skip_reason: str | None = None
    resumed: bool = False

    @property
    def capture_id(self) -> int:
        return self.version.capture_id

    @property
    def skipped(self) -> bool:
        return self.skip_reason is not None


@dataclass(frozen=True, slots=True)
class PurgePlan:
    """Что прогон СОБИРАЕТСЯ сделать. Один и тот же план у сухого и реального прогона.

    Именно поэтому план — отдельная сущность, а не переменные внутри цикла удаления:
    расхождение «предпросмотр показал одно, удалило другое» становится невозможным по
    построению, а не проверяется тестом.
    """

    operation: str
    candidates: tuple[PurgeCandidate, ...]
    chunk_rows: int
    summary_limit: int | None = None
    detail_limit: int | None = None
    balances_limit: int | None = None
    sales_limit: int | None = None

    @property
    def actionable(self) -> tuple[PurgeCandidate, ...]:
        return tuple(item for item in self.candidates if not item.skipped)

    @property
    def skipped(self) -> tuple[PurgeCandidate, ...]:
        return tuple(item for item in self.candidates if item.skipped)

    @property
    def rows_planned(self) -> int:
        return sum(item.rows_planned for item in self.actionable)


@dataclass(frozen=True, slots=True)
class PurgeItemResult:
    """Что с версией случилось ФАКТИЧЕСКИ."""

    candidate: PurgeCandidate
    action: str
    rows_deleted: int

    @property
    def capture_id(self) -> int:
        return self.candidate.capture_id


@dataclass(frozen=True, slots=True)
class PurgeOutcome:
    """Итог прогона — вход для ответа эндпоинта и содержимое записи журнала."""

    run_id: int
    operation: str
    mode: str
    chunk_rows: int
    started_at: datetime
    #: `None`, если прогон не был закрыт (прерван) — то же значение, что в журнале.
    finished_at: datetime | None
    items: tuple[PurgeItemResult, ...]
    summary_limit: int | None = None
    detail_limit: int | None = None
    balances_limit: int | None = None
    sales_limit: int | None = None

    @property
    def versions_purged(self) -> int:
        """Сколько версий ФАКТИЧЕСКИ затронуто. У сухого прогона — ноль.

        Считаются только состоявшиеся действия, а не «`action` не равен `skipped`»:
        у сухого прогона позиции несут `candidate`, и записать их как «очищено» значило бы
        соврать в журнале удалений — то есть ровно в том документе, который существует ради
        доказуемости. Сколько версий было бы затронуто, видно по составу `items`.
        """
        return sum(
            1 for item in self.items if item.action in (ACTION_ROWS_PURGED, ACTION_VERSION_DELETED)
        )

    @property
    def versions_skipped(self) -> int:
        return sum(1 for item in self.items if item.action == ACTION_SKIPPED)

    @property
    def rows_deleted(self) -> int:
        return sum(item.rows_deleted for item in self.items)


def validate_purge_params(
    *,
    chunk_rows: int,
    summary_limit: int | None = None,
    detail_limit: int | None = None,
    balances_limit: int | None = None,
    sales_limit: int | None = None,
) -> None:
    """Проверить параметры прогона. Лимит меньше единицы — дефект запроса, а не «удалить всё».

    Правило, оставляющее ноль версий, ретенцией не является: оно уничтожает всю историю,
    и трактовать так забытый или обнулённый параметр недопустимо.

    Верхняя граница — предел `INT` целевой СУБД: применённые значения записываются в журнал
    прогона, и без проверки «щедрый лимит» вида 3 000 000 000 давал бы отказ уже на вставке
    записи, то есть 500 вместо внятного 422. Направление отказа при этом было бы
    безопасным (падение до первого удаления), но спецификация обещает, что заведомо большой
    лимит ДОПУСКАЕТСЯ — а фактически он ломался. Найдено гейтом `/speckit-verify`.

    Raises:
        CaptureRejectedError: параметр не целое число, меньше единицы либо больше предела
            хранения (HTTP 422).
    """
    for name, value in (
        ("chunk_rows", chunk_rows),
        ("summary_limit", summary_limit),
        ("detail_limit", detail_limit),
        ("balances_limit", balances_limit),
        ("sales_limit", sales_limit),
    ):
        if value is None:
            continue
        # `bool` — подкласс `int`, и `True` прошёл бы проверку как единица.
        if not isinstance(value, int) or isinstance(value, bool):
            raise CaptureRejectedError(
                f"{name} должен быть целым числом", code="purge_params_invalid"
            )
        if value < 1:
            raise CaptureRejectedError(
                f"{name} должен быть не меньше 1, получено {value}: правило, оставляющее "
                "ноль версий, ретенцией не является",
                code="purge_params_invalid",
            )
        if value > PURGE_PARAM_MAX:
            raise CaptureRejectedError(
                f"{name} не должен превышать {PURGE_PARAM_MAX}, получено {value}: "
                "применённое значение записывается в журнал прогона, и большее там не "
                "поместится",
                code="purge_params_invalid",
            )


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
        checksum_mass_fine_g=_parse_optional_checksum(checksums, "mass_fine_g"),
        checksum_cost_rub=_parse_optional_checksum(checksums, "cost_rub"),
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


def _parse_optional_checksum(checksums: dict[str, Any], key: str) -> Decimal | None:
    """Контрольная сумма меры, которая может отсутствовать вовсе (F8.4).

    Ключа нет → `None` (payload до расширения контракта — легаси-заголовок `rows`, см.
    `csv_reader.HEADER_VARIANTS_BY_GRAIN`). Ключ есть → та же форматная проверка, что у
    обязательных контрольных сумм (переиспользование `_parse_checksum`, не дублирование).
    Рассинхрон «ключ есть, а заголовок `rows` легаси» (и наоборот) здесь не ловится — это
    структурная сверка `writer._verify_structure`, а не разбор `meta`.
    """
    if key not in checksums:
        return None
    return _parse_checksum(checksums, key)
