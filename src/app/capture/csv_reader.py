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
    GRAIN_BALANCES,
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

#: Колонки зерна `balances` (F17, контракт владельца §4.6) — состав и порядок фиксированы
#: образцом соседей (`columns_for('balances')`): 13 колонок, включая `mass_fine_g` — колонка
#: в формате остаётся ВСЕГДА, но мера на зерне не объявлена (см. `MASS_FINE_DECLARED_BY_GRAIN`).
#: `channel`/`analytic_*` в проводе ОТСУТСТВУЮТ: измерений нет на гранулярности (§4.4).
COLUMNS_BALANCES: tuple[str, ...] = (
    "period",
    "source_code",
    "series_ref",
    "nomenclature_ref",
    "warehouse_ref",
    "warehouse_rest_ref",
    "wh_type",
    "wh_type_rest",
    "contract_type_d",
    "use_flag",
    "qty_pcs",
    "mass_g",
    "mass_fine_g",
)

COLUMNS_BY_GRAIN: dict[str, tuple[str, ...]] = {
    GRAIN_SUMMARY: COLUMNS_SUMMARY,
    GRAIN_DETAIL: COLUMNS_DETAIL,
    GRAIN_BALANCES: COLUMNS_BALANCES,
}

#: Расширенный заголовок (F8.4, контракт v1.1.0) — необязательная мера `mass_fine_g`, вставленная
#: сразу после `mass_g`, то есть ДО колонок, специфичных для `detail`. Оба варианта — этот и
#: прежний (`COLUMNS_SUMMARY`/`COLUMNS_DETAIL`) — допустимы на приёме ОДНОВРЕМЕННО и бессрочно:
#: см. `research.md` §1 фичи 016. `COLUMNS_SUMMARY_EXTENDED` также используется на ЧТЕНИИ
#: (`queries.row_to_jsonable`) как полный список колонок ответа — независимо от того, каким из
#: двух заголовков была принята версия (research.md §8).
COLUMNS_SUMMARY_EXTENDED: tuple[str, ...] = COLUMNS_SUMMARY + ("mass_fine_g",)
COLUMNS_DETAIL_EXTENDED: tuple[str, ...] = COLUMNS_SUMMARY_EXTENDED + COLUMNS_DETAIL_EXTRA

#: Колонки detail, которых у `balances` нет на гранулярности — все, КРОМЕ
#: `nomenclature_ref`: у balances это собственная обязательная ссылка зерна (контракт
#: владельца §4.6, «колонка регистра»), приходящая из провода. Список нужен, чтобы заполнять
#: отсутствующие поля явными NULL, единообразно с суточной гранулярностью, НЕ затирая
#: распарсенное значение.
COLUMNS_DETAIL_ABSENT_IN_BALANCES: tuple[str, ...] = tuple(
    column for column in COLUMNS_DETAIL_EXTRA if column != "nomenclature_ref"
)

#: Оба допустимых заголовка на гранулярность: `(легаси, расширенный)`. У `balances` (F17)
#: легаси-вариантов нет — оба элемента пары одинаковые, то есть зерно принимает РОВНО ОДИН
#: фиксированный заголовок; вариативность — историческое свойство перехода F8.4 у
#: `summary`/`detail`, не контракта нового зерна.
HEADER_VARIANTS_BY_GRAIN: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    GRAIN_SUMMARY: (COLUMNS_SUMMARY, COLUMNS_SUMMARY_EXTENDED),
    GRAIN_DETAIL: (COLUMNS_DETAIL, COLUMNS_DETAIL_EXTENDED),
    GRAIN_BALANCES: (COLUMNS_BALANCES, COLUMNS_BALANCES),
}

#: Объявлена ли мера `mass_fine_g` контрактом зерна (F17, REQ-5). У `summary`/`detail` — да
#: (с F8.4, расширенным заголовком версии); у `balances` — НЕТ (контракт владельца §4.6:
#: `mass_fine_declared = False`): колонка в заголовке есть, ячейки пустые, ключа в checksums
#: нет → аккумулятор не стартует и контрольная сумма версии — NULL («мера не объявлена»), а НЕ-пустая
#: ячейка — дефект источника (§6.2 ТЗ), а не молчаливо принятое значение.
MASS_FINE_DECLARED_BY_GRAIN: dict[str, bool] = {
    GRAIN_SUMMARY: True,
    GRAIN_DETAIL: True,
    GRAIN_BALANCES: False,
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
    "wh_type": 30,
    "wh_type_rest": 30,
}

#: Поля, которые обязаны быть непустыми. `*_name` недельной гранулярности могут быть
#: пустыми: у ссылки-пустышки наименования нет, и это законное состояние источника.
#: `wh_type` убран из обязательных (F17.1): у `balances` он в NULL-политике — см. ниже.
REQUIRED_TEXT: frozenset[str] = frozenset(
    {"channel", "analytic_group_code", "analytic_group_name", "source_code"}
)

#: Текстовые поля, где ПУСТАЯ ячейка — законный NULL, а не пустая строка (F17): у
#: `wh_type_rest` значение отсутствует ПО ПОСТРОЕНИЮ ИСТОЧНИКА («Пути» без получателя,
#: ветка «ИНАЧЕ NULL» запроса владельца) — контракт требует NULL, а не `''`, иначе чтение
#: и сверка соседей не отличали бы «нет значения» от «значение — пустое». `wh_type` — тот
#: же класс отсутствия (F17.1, ТЗ соседей §12/§13): 2 999 строк из 326 197 несут пустой
#: ТипСклад по построению источника; обязательность назначила наша рецензия §6.1, снята
#: согласованно, симметрично `wh_type_rest`. Оба поля существуют только в проводе balances.
NULLABLE_TEXT: frozenset[str] = frozenset({"wh_type", "wh_type_rest"})

REF_COLUMNS: frozenset[str] = frozenset(
    {
        "request_ref",
        "plan_ref",
        "cw_ref",
        "nomenclature_ref",
        "series_ref",
        "warehouse_ref",
        "warehouse_rest_ref",
    }
)

BOOL_COLUMNS: frozenset[str] = frozenset({"contract_type_d", "use_flag"})

MEASURE_COLUMNS: tuple[str, ...] = ("qty_pcs", "mass_g")

#: Мера, которая МОЖЕТ быть пустой (F8.4) — в отличие от `MEASURE_COLUMNS`, обязательных на
#: каждой строке. Пустая ячейка означает «чистота этой строки неизвестна на момент публикации»,
#: а не ноль (ADR-0006).
MEASURE_COLUMNS_OPTIONAL: tuple[str, ...] = ("mass_fine_g",)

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
#: Ноль в ШКАЛЕ меры (F8.4) — `Decimal(0)` сериализовался бы `"0"`, а не `"0.000"`, если
#: НИ ОДНА строка не прибавила ненулевое слагаемое к аккумулятору (edge case: расширенный
#: заголовок, но все ячейки пусты — сумма-ноль, а не «меры нет вовсе», см. research.md §3).
_ZERO_MASS_FINE = _ZERO.quantize(_MEASURE_QUANT)


class CaptureRowReader:
    """Разбор набора строк порциями с попутным накоплением того, что нужно для сверки.

    После того как порции исчерпаны, доступны `row_count`, `checksum_qty_pcs`,
    `checksum_mass_g`, `checksum_mass_fine_g` и `unknown_analytic_group_codes`. Считать их вторым проходом было бы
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
        #: Заполняется в `_read_header` — какой из двух допустимых заголовков (легаси/расширенный,
        #: `HEADER_VARIANTS_BY_GRAIN`) фактически прислал клиент. До чтения заголовка неизвестен.
        self._columns: tuple[str, ...] | None = None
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
        #: `None` — заголовок легаси (мера отсутствует в этой версии вовсе); аккумулятор
        #: `Decimal`, если заголовок расширенный — единственная точка, где это меняется,
        #: `_read_header` (F8.4, research.md §3).
        self.checksum_mass_fine_g: Decimal | None = None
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
        legacy, extended = HEADER_VARIANTS_BY_GRAIN[self._grain]
        if actual == legacy:
            self._columns = legacy
        elif actual == extended:
            self._columns = extended
            # Единственное место, где `checksum_mass_fine_g` перестаёт быть `None`: заголовок
            # ЗАЯВЛЯЕТ меру, поэтому дальше это сумма (возможно, нулевая), а не «неизвестно»
            # (research.md §3 фичи 016). F17: заявление действительно только там, где мера
            # ОБЪЯВЛЕНА контрактом зерна (`MASS_FINE_DECLARED_BY_GRAIN`): у `balances` колонка
            # `mass_fine_g` есть в фиксированном заголовке, но мера не объявлена — иначе
            # первый publish соседей ловил бы `checksum_mismatch` на пустых ячейках
            # (находка §7.3 ТЗ, REQ-5 фичи 017).
            if MASS_FINE_DECLARED_BY_GRAIN[self._grain]:
                self.checksum_mass_fine_g = _ZERO_MASS_FINE
        else:
            distinct = {legacy, extended}
            if len(distinct) == 1:
                # N1 (бэклог 017): у зерна ОДИН вариант заголовка (balances: легаси-пар
                # нет, оба элемента одинаковые) — подсказка «один из вариантов … ИЛИ»
                # предлагала бы клиенту несуществующую вариативность.
                expected = f"Ожидается заголовок: {', '.join(legacy)}."
            else:
                expected = (
                    f"Ожидается один из вариантов: {', '.join(legacy)}"
                    f" ИЛИ (с mass_fine_g) {', '.join(extended)}."
                )
            raise CaptureRejectedError(
                f"Заголовок не соответствует гранулярности «{self._grain}». {expected} "
                f"Получено: {', '.join(actual)}",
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

        # Трекинг неизвестных кодов — только у зерн, где колонка приходит из провода: у
        # `balances` аналитической группы нет вовсе (§4.4 контракта владельца), счётчик
        # версии остаётся незаполненным, а NULL не попадает в множество «неизвестных».
        if "analytic_group_code" in self._columns:
            group_code = row["analytic_group_code"]
            if group_code not in self._known_group_codes:
                self._unknown_group_codes.add(group_code)

        self.checksum_qty_pcs += row["qty_pcs"]
        self.checksum_mass_g += row["mass_g"]

        if "mass_fine_g" not in row:
            # Легаси-заголовок: колонки не было вовсе — значение «неизвестно» для ЭТОЙ строки
            # (единообразно с тем, как ниже заполняются отсутствующие поля `detail` у `summary`).
            row["mass_fine_g"] = None
        if row["mass_fine_g"] is not None:
            # При легаси-заголовке этот `if` никогда не сработает: `row["mass_fine_g"]` всегда
            # `None` (см. выше), а `self.checksum_mass_fine_g` в этом случае тоже `None` —
            # приплюсовывать было бы не к чему (research.md §3).
            self.checksum_mass_fine_g += row["mass_fine_g"]

        if self._grain == GRAIN_SUMMARY:
            # Поля недельной гранулярности у суточной строки ОТСУТСТВУЮТ. Явные None
            # нужны, чтобы состав ключей всех строк был одинаков: разнородные словари
            # ломают пакетную вставку — SQLAlchemy собирает INSERT по первой строке.
            row.update(dict.fromkeys(COLUMNS_DETAIL_EXTRA))
        if self._grain == GRAIN_BALANCES:
            # То же правило равномерности для balances: колонки измерений и detail в проводе
            # зерна отсутствуют (их нет на гранулярности), в строке — явные NULL. Кроме
            # `nomenclature_ref` — это собственная ссылка зерна, распарсенная из провода.
            row.update(
                dict.fromkeys(("channel", "analytic_group_code", "analytic_group_name"))
            )
            row.update(dict.fromkeys(COLUMNS_DETAIL_ABSENT_IN_BALANCES))
        return row

    def _parse_value(self, column: str, raw: str, row_no: int) -> Any:
        value = raw.strip()
        if column == "period":
            return _parse_date(value, row_no, column)
        if column in BOOL_COLUMNS:
            return _parse_flag(value, row_no, column)
        if column in MEASURE_COLUMNS_OPTIONAL:
            # Мера не объявлена контрактом зерна (F17: только `balances`) — колонка в формате
            # есть, ячейки обязаны быть пустыми: НЕ-пустое значение битое у источника (§6.2
            # ТЗ), и оно же роняло бы аккумулятор (`None + Decimal`) либо CHECK на вставке —
            # детерминированный отказ здесь, до любых аккумуляторов и БД.
            if not MASS_FINE_DECLARED_BY_GRAIN[self._grain] and value:
                raise _reject(
                    f"мера «{column}» не объявлена для зерна «{self._grain}» — ячейка "
                    "обязана быть пустой",
                    row_no,
                    column,
                )
            return _parse_optional_measure(value, row_no, column)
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


def _parse_optional_measure(value: str, row_no: int, column: str) -> Decimal | None:
    """Мера, которая может быть пустой (F8.4) — единственное отличие от `_parse_measure`.

    Пустая строка (после уже выполненного `strip()` в `_parse_value`) → `None`: «чистота этой
    строки неизвестна на момент публикации», а не ноль. Непустое значение проверяется теми же
    правилами, что `qty_pcs`/`mass_g` — переиспользование, не дублирование.
    """
    if not value:
        return None
    return _parse_measure(value, row_no, column)


def _parse_ref(value: str, row_no: int, column: str) -> bytes:
    if len(value) != REF_HEX_LENGTH or not set(value) <= HEX_DIGITS:
        raise _reject(
            f"ссылка должна быть {REF_HEX_LENGTH} шестнадцатеричными символами "
            f"(пустая ссылка — {REF_HEX_LENGTH} нулей), получено «{shortened(value)}»",
            row_no,
            column,
        )
    return bytes.fromhex(value)


def _parse_text(value: str, column: str, row_no: int) -> str | None:
    """Текстовое поле. Пустое допустимо только у `NULLABLE_TEXT` (F17/F17.1) и имён detail.

    `NULLABLE_TEXT` — поля, где пустая ячейка означает NULL по построению источника
    (`wh_type_rest` у «Пути» без получателя; `wh_type` у получателей без типа склада,
    F17.1), а не пустую строку: контракт владельца различает «значения нет» и «значение —
    пустое», и чтение обязано это различать тоже.
    """
    if column in REQUIRED_TEXT and not value:
        raise _reject("значение обязательно и не может быть пустым", row_no, column)
    if column in NULLABLE_TEXT and not value:
        return None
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
