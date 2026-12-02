"""Построители публикуемых версий захвата для тестов.

Реальные выгрузки ФинПлана в репозиторий не кладутся, поэтому наборы синтетические и
ДЕТЕРМИНИРОВАННЫЕ: значения выводятся из номера строки, без случайности. Иначе нагрузочный
тест давал бы разные контрольные суммы от прогона к прогону и перестал бы быть проверкой.

Метаданные строятся ПО набору строк, поэтому по умолчанию согласованы с ним: тест,
проверяющий расхождение, ломает согласие явно и в одном месте.
"""
from __future__ import annotations

import gzip
import io
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.capture.csv_reader import COLUMNS_BALANCES, COLUMNS_BY_GRAIN, COLUMNS_SALES
from app.capture.models import (
    GRAIN_BALANCES,
    GRAIN_DETAIL,
    GRAIN_SALES,
    GRAIN_SUMMARY,
    STATUS_ACCEPTED,
)

EMPTY_REF = "0" * 32

CHANNELS = (
    "Розница",
    "Е-ком",
    "Казахстан",
    "Клиенты ВЭД",
    "Клиенты Сетевики",
    "Клиенты ОСП",
    "Остатки ОСП",
    "Остатки Выст",
)

#: Семь источников контракта владельца (§4.3). Сервис этот перечень НЕ проверяет —
#: он нужен фикстуре лишь для правдоподобия и для проверки фильтра по источнику.
SOURCE_CODES = (
    "ФактПлан",
    "ФактБрак",
    "ЗаяУтв",
    "ЗаяНеСогл",
    "Остатки",
    "ОстаткиНепр",
    "ОстатокПланов",
)

#: Коды зеркала `dict_analytic_group` (seed миграции 0002).
KNOWN_GROUP_CODES = tuple(f"{i:05d}" for i in range(1, 11))

#: Три источника и две классификации зерна `balances` (контракт владельца §4.6, F17).
BALANCES_SOURCE_CODES = ("Ост", "Пути", "Резерв")
WH_TYPES = ("Оптовое подразделение", "Розничное подразделение", "Резервный склад")

#: Источник №9 «Продажи» (F20, зерно `sales`): перечнем значений не валидируется —
#: проходит общим правилом «непустой ≤ 20» (§3.3 контракта), запись документарная (§7).
SALES_SOURCE_CODE = "Продажи"

DEFAULT_AS_OF = datetime(2026, 8, 14, 9, 0, 42, 123456)
DEFAULT_FINGERPRINT = "3f8a" + "0" * 60


def make_row(
    row_no: int, grain: str = GRAIN_SUMMARY, *, mass_fine: bool = False, **overrides: Any
) -> dict[str, str]:
    """Одна строка набора в СТРОКОВОМ представлении CSV (а не в разобранном).

    `mass_fine=True` (F8.4) добавляет `mass_fine_g` — ДЕТЕРМИНИРОВАННО пустую у части строк
    (`row_no % 4 == 0`, «чистота неизвестна») и заполненную у остальных, тем же стилем, что
    `mass_g`. Строка ничего не знает про заголовок, которым её будут собирать (`rows_to_csv`) —
    это выбор вызывающего теста.
    """
    month = (row_no % 12) + 1
    if grain == GRAIN_BALANCES:
        # Зерно balances (F17): 13 колонок провода; `mass_fine_g` ПУСТАЯ всегда — мера на
        # зерне не объявлена. «Пути» (row_no % 3 == 1) идут без получателя: `warehouse_
        # rest_ref` — сентинел, `wh_type_rest` — пустая ячейка (NULL). Прочие пустые ссылки —
        # сентинел у каждой второй строки.
        values: dict[str, str] = {
            "period": f"2026-{month:02d}-01",
            "source_code": BALANCES_SOURCE_CODES[row_no % 3],
            "series_ref": EMPTY_REF if row_no % 2 == 0 else f"{row_no:032x}",
            "nomenclature_ref": f"{row_no + 3:032x}",
            "warehouse_ref": f"{row_no + 5:032x}",
            "warehouse_rest_ref": EMPTY_REF if row_no % 3 == 1 else f"{row_no + 7:032x}",
            "wh_type": WH_TYPES[row_no % 3],
            "wh_type_rest": "" if row_no % 3 == 1 else WH_TYPES[(row_no + 1) % 3],
            "contract_type_d": "1" if row_no % 5 == 0 else "0",
            "use_flag": "1",
            "qty_pcs": f"{row_no % 97 + 1}.000",
            "mass_g": "0.000" if row_no % 4 == 0 else f"{(row_no % 89 + 1)}.{row_no % 1000:03d}",
            "mass_fine_g": "",
        }
        values.update(overrides)
        return values
    if grain == GRAIN_SALES:
        # Зерно sales (F20): 15 колонок провода; `mass_fine_g` ПУСТАЯ всегда — wire-None
        # «мера не объявлена» (вариант (а) 01.12), ровно как у balances. Нетто-семантика:
        # каждая 11-я строка — возврат/корректировка с ОТРИЦАТЕЛЬНЫМИ мерами (K1);
        # каждая 3-я — ветки 2–4 с NULL `channel`/`dept_group` (K3–K5); каждая 4-я —
        # NULL `cost_rub` «мера не объявлена для строки» (K2); каждая 7-я — сентинел
        # контрагента 32 нуля (K5, розница с анонимным покупателем).
        returns = row_no % 11 == 0
        sign = "-" if returns else ""
        branch = row_no % 3 == 0
        values: dict[str, str] = {
            "period": f"2026-{month:02d}-01",
            "source_code": SALES_SOURCE_CODE,
            "contractor_ref": EMPTY_REF if row_no % 7 == 0 else f"{row_no + 9:032x}",
            "contract_type_d": "1" if row_no % 5 == 0 else "0",
            "channel": "" if branch else "ОСП",
            "analytic_group_code": KNOWN_GROUP_CODES[row_no % len(KNOWN_GROUP_CODES)],
            "analytic_group_name": f"Группа {row_no % len(KNOWN_GROUP_CODES) + 1}",
            "dept_group": "" if branch else "СУ",
            "nomenclature_ref": f"{row_no + 3:032x}",
            "series_ref": f"{row_no:032x}",
            "use_flag": "0" if row_no % 17 == 0 else "1",
            "qty_pcs": f"{sign}{row_no % 97 + 1}.000",
            "mass_g": f"{sign}{(row_no % 89 + 1)}.{row_no % 1000:03d}",
            "mass_fine_g": "",
            "cost_rub": "" if row_no % 4 == 0 else f"{sign}{row_no % 900 + 100}.{row_no % 100:02d}",
        }
        values.update(overrides)
        return values
    values: dict[str, str] = {
        "period": f"2026-{month:02d}-01",
        "channel": CHANNELS[row_no % len(CHANNELS)],
        "analytic_group_code": KNOWN_GROUP_CODES[row_no % len(KNOWN_GROUP_CODES)],
        "analytic_group_name": f"Группа {row_no % len(KNOWN_GROUP_CODES) + 1}",
        "source_code": SOURCE_CODES[row_no % len(SOURCE_CODES)],
        "contract_type_d": "1" if row_no % 5 == 0 else "0",
        "use_flag": "0" if row_no % 17 == 0 else "1",
        "qty_pcs": f"{row_no % 97 + 1}.000",
        "mass_g": f"{(row_no % 89 + 1)}.{row_no % 1000:03d}",
    }
    if mass_fine:
        values["mass_fine_g"] = "" if row_no % 4 == 0 else f"{(row_no % 50 + 1)}.{row_no % 1000:03d}"
    if grain == GRAIN_DETAIL:
        values.update(
            {
                "request_ref": f"{row_no:032x}",
                "request_name": f"Заявка {row_no}",
                "plan_ref": EMPTY_REF if row_no % 3 == 0 else f"{row_no + 1:032x}",
                "plan_name": "" if row_no % 3 == 0 else f"План {row_no}",
                "cw_ref": f"{row_no + 2:032x}",
                "cw_name": f"Склад {row_no % 7}",
                "nomenclature_ref": f"{row_no + 3:032x}",
                "plan_type_name": "Ручной запуск" if row_no % 11 == 0 else "Плановый запуск",
            }
        )
    values.update(overrides)
    return values


def make_rows(
    count: int, grain: str = GRAIN_SUMMARY, *, mass_fine: bool = False
) -> list[dict[str, str]]:
    return [make_row(i, grain, mass_fine=mass_fine) for i in range(1, count + 1)]


def rows_to_csv(rows: list[dict[str, str]], grain: str, *, header: list[str] | None = None) -> str:
    """Собрать CSV вручную, а не через `csv.writer`.

    Нарочно: тесты обязаны уметь подсовывать заголовок с переставленными и лишними
    колонками, а также значения, которые корректный писатель никогда бы не породил.
    """
    columns = list(COLUMNS_BY_GRAIN[grain]) if header is None else header
    lines = [",".join(columns)]
    lines.extend(",".join(_quote(row.get(column, "")) for column in columns) for row in rows)
    return "\n".join(lines) + "\n"


def _quote(value: str) -> str:
    if any(ch in value for ch in (',', '"', "\n")):
        return '"' + value.replace('"', '""') + '"'
    return value


def gzip_bytes(payload: str, encoding: str = "utf-8") -> bytes:
    buffer = io.BytesIO()
    # mtime=0 — воспроизводимость: иначе одинаковый набор давал бы разные байты.
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as archive:
        archive.write(payload.encode(encoding))
    return buffer.getvalue()


def checksums(rows: list[dict[str, str]]) -> tuple[Decimal, Decimal]:
    qty = sum((Decimal(row["qty_pcs"]) for row in rows), Decimal(0))
    mass = sum((Decimal(row["mass_g"]) for row in rows), Decimal(0))
    return qty, mass


def mass_fine_checksum(rows: list[dict[str, str]]) -> Decimal:
    """Сумма непустых `mass_fine_g` (F8.4) — пустая ячейка/отсутствие ключа не участвует.

    Квантуется до 3 знаков ЯВНО (`Decimal("0.000")`, не `Decimal(0)`): если ни одна строка не
    заполнена, `sum(...)` без слагаемых вернул бы «голый» ноль со scale 0 — а тест на этот
    самый edge case (spec.md: расширенный заголовок, но все ячейки пусты) обязан отличать его
    от `NULL`, для чего важна не только величина, но и форма «0.000», которую прислал бы
    настоящий клиент."""
    return sum(
        (Decimal(row["mass_fine_g"]) for row in rows if row.get("mass_fine_g")),
        Decimal("0.000"),
    )


def cost_rub_checksum(rows: list[dict[str, str]]) -> Decimal:
    """Σ`cost_rub` (F20) — сумма непустых ячеек, квантованная к 2 знакам.

    NULL-строки рубля (K2: «мера не объявлена для строки») в сумму НЕ входят — зеркалит
    аккумулятор приёмника. Квантование явное (`Decimal("0.00")`, не `Decimal(0)`): у зерна
    `sales` мера заявлена всегда, и «все ячейки пустые» обязано давать заявленный ноль
    `0.00`, а не голый scale-0, — сверка `_verify_structure` числовая и форму пропустила бы,
    но эталон должен совпадать с тем, что присылал бы настоящий клиент.
    """
    return sum(
        (Decimal(row["cost_rub"]) for row in rows if row.get("cost_rub")),
        Decimal("0.00"),
    )


def make_meta(
    rows: list[dict[str, str]],
    grain: str = GRAIN_SUMMARY,
    *,
    as_of: datetime | None = None,
    fingerprint: str = DEFAULT_FINGERPRINT,
    source_diagnostics: dict[str, Any] | None = None,
    mass_fine: bool = False,
    **overrides: Any,
) -> dict[str, Any]:
    """Метаданные, СОГЛАСОВАННЫЕ с набором строк; `overrides` ломают согласие намеренно.

    `mass_fine=True` (F8.4) добавляет `checksums.mass_fine_g` — сумму непустых значений строк
    (см. `mass_fine_checksum`). Согласованность с ЗАГОЛОВКОМ `rows` (легаси/расширенный) —
    ответственность вызывающего теста, не этой функции: она лишь строит `meta`, а не `rows`.
    """
    qty, mass = checksums(rows)
    meta: dict[str, Any] = {
        "as_of": (as_of or DEFAULT_AS_OF).isoformat(),
        "grain": grain,
        "fingerprint": fingerprint,
        "row_count": len(rows),
        "checksums": {"qty_pcs": str(qty), "mass_g": str(mass)},
    }
    if mass_fine:
        meta["checksums"]["mass_fine_g"] = str(mass_fine_checksum(rows))
    if grain == GRAIN_SALES:
        # F20: мера заявлена только зерном `sales` — ключ `cost_rub` в checksums
        # ОБЯЗАТЕЛЕН (REQ-5); тесты «мутация/отсутствие ключа» ломают это явно через
        # meta_overrides, не флагом.
        meta["checksums"]["cost_rub"] = str(cost_rub_checksum(rows))
    if source_diagnostics is not None:
        meta["source_diagnostics"] = source_diagnostics
    meta.update(overrides)
    return meta


def make_capture(
    count: int = 3,
    grain: str = GRAIN_SUMMARY,
    *,
    as_of: datetime | None = None,
    fingerprint: str = DEFAULT_FINGERPRINT,
    source_diagnostics: dict[str, Any] | None = None,
    mass_fine: bool = False,
    meta_overrides: dict[str, Any] | None = None,
) -> tuple[str, bytes, list[dict[str, str]]]:
    """Готовая публикация: `(meta в виде JSON, сжатый набор строк, исходные строки)`.

    `mass_fine=True` (F8.4) переключает и строки, и заголовок `rows`, и `meta.checksums` разом
    на расширенный вариант — согласованная публикация «одной кнопкой» для тестов, которым
    важно не рассогласование, а поведение приёма при заявленной мере.
    """
    from app.capture.csv_reader import COLUMNS_DETAIL_EXTENDED, COLUMNS_SUMMARY_EXTENDED

    rows = make_rows(count, grain, mass_fine=mass_fine)
    # У balances (F17) мера не объявлена вовсе: meta не несёт ключа, заголовок всегда
    # фиксированный 13-колоночный — аргумент `mass_fine` для этого зерна не действует.
    # У sales (F20) — то же wire-None: заголовок фиксированный 15-колоночный, `mass_fine`
    # не действует, но meta несёт ОБЯЗАТЕЛЬНЫЙ ключ `cost_rub` (заявленная мера зерна).
    effective_mass_fine = mass_fine and grain not in (GRAIN_BALANCES, GRAIN_SALES)
    meta = make_meta(
        rows,
        grain,
        as_of=as_of,
        fingerprint=fingerprint,
        source_diagnostics=source_diagnostics,
        mass_fine=effective_mass_fine,
        **(meta_overrides or {}),
    )
    header = None
    if grain == GRAIN_BALANCES:
        header = list(COLUMNS_BALANCES)
    elif grain == GRAIN_SALES:
        header = list(COLUMNS_SALES)
    elif mass_fine:
        header = list(
            COLUMNS_SUMMARY_EXTENDED if grain == GRAIN_SUMMARY else COLUMNS_DETAIL_EXTENDED
        )
    return (
        json.dumps(meta, ensure_ascii=False),
        gzip_bytes(rows_to_csv(rows, grain, header=header)),
        rows,
    )


def upload_files(meta_json: str, rows_gz: bytes) -> dict[str, Any]:
    """Части multipart-запроса в виде, который принимает httpx."""
    return {
        "meta": ("meta.json", meta_json.encode("utf-8"), "application/json"),
        "rows": ("rows.csv.gz", rows_gz, "application/gzip"),
    }


# --- построители состояния регистра для проверок удаления (F8.2) -----------------------
# Версии создаются ПРЯМО В БД, а не публикацией через HTTP: для лимита 60 понадобилось бы
# 63 полных приёма, то есть минуты на каждый тест. Проверка удаления не проверяет приём —
# он закрыт своим набором (test_capture_load.py).


async def seed_versions(
    session,
    count: int,
    grain: str = GRAIN_SUMMARY,
    *,
    rows_each: int = 3,
    first_as_of: datetime | None = None,
    status: str = STATUS_ACCEPTED,
    mass_fine_g_each: Decimal | None = None,
) -> list[int]:
    """Создать `count` версий одной гранулярности со строками. Вернуть их идентификаторы.

    Моменты идут ПО ВОЗРАСТАНИЮ с шагом в сутки, то есть последняя созданная — самая
    свежая. `rows_each` держится маленьким: лимиты и порядок от числа строк не зависят.

    `mass_fine_g_each` (F8.4) — по умолчанию `None`: обе новые колонки (`CaptureRow.
    mass_fine_g`, `CaptureBatch.checksum_mass_fine_g`) остаются `NULL`, как у существующих
    боевых версий (ADR-0006). Заданное значение заполняет ОБЕ построчно и версию суммой
    `rows_each * mass_fine_g_each` — тестам US2 нужна версия, где ЕСТЬ что переносить в аудит.
    """
    from db.models import CaptureBatch, CaptureRow

    checksum_mass_fine_g = (
        None if mass_fine_g_each is None else Decimal(rows_each) * mass_fine_g_each
    )
    # F20: у `sales` Σ`cost_rub` — заявленная мера зерна; посев без значений рубля даёт
    # версии с суммой-нулём (заявлена, ячеек нет — законный edge, не «мера не заявлена»).
    checksum_cost_rub = (
        None if grain != GRAIN_SALES else Decimal(rows_each) * Decimal("100.00")
    )

    base = first_as_of or datetime(2026, 1, 1, 9, 0, 0)
    created: list[int] = []
    for index in range(count):
        batch = CaptureBatch(
            as_of=base + timedelta(days=index),
            grain=grain,
            fingerprint=f"{index:064x}",
            row_count=rows_each,
            checksum_qty_pcs=Decimal(rows_each),
            checksum_mass_g=Decimal(rows_each) * Decimal("2.500"),
            checksum_mass_fine_g=checksum_mass_fine_g,
            checksum_cost_rub=checksum_cost_rub,
            status=status,
            loaded_at=base + timedelta(days=index, minutes=1),
            loaded_by="finplan-job@karatov.co",
        )
        session.add(batch)
        await session.flush()
        for row_no in range(1, rows_each + 1):
            session.add(
                CaptureRow(
                    capture_id=batch.capture_id,
                    row_no=row_no,
                    grain=grain,
                    period=date(2026, (row_no % 12) + 1, 1),
                    **_seeded_row_values(grain, row_no, mass_fine_g_each),
                )
            )
        created.append(batch.capture_id)
    await session.commit()
    return created


def _detail_row_values(grain: str) -> dict[str, Any]:
    """Поля недельной гранулярности. Пустая ссылка — 16 НУЛЕВЫХ БАЙТ, а не NULL."""
    if grain != GRAIN_DETAIL:
        return {}
    empty = bytes(16)
    return {
        "request_ref": empty,
        "request_name": "",
        "plan_ref": empty,
        "plan_name": "",
        "cw_ref": empty,
        "cw_name": "",
        "nomenclature_ref": empty,
        "plan_type_name": "",
    }


def _seeded_row_values(grain: str, row_no: int, mass_fine_g: Decimal | None) -> dict[str, Any]:
    """Поля строки посева по зерну (F17: у balances — своя форма, мера не объявлена)."""
    if grain == GRAIN_BALANCES:
        return {
            "channel": None,
            "analytic_group_code": None,
            "analytic_group_name": None,
            "source_code": BALANCES_SOURCE_CODES[row_no % 3],
            "contract_type_d": False,
            "use_flag": True,
            "qty_pcs": Decimal("1.000"),
            "mass_g": Decimal("2.500"),
            "mass_fine_g": None,
            "series_ref": bytes(16),
            "nomenclature_ref": bytes.fromhex(f"{row_no + 3:032x}"),
            "warehouse_ref": bytes.fromhex(f"{row_no + 5:032x}"),
            "warehouse_rest_ref": bytes(16),
            "wh_type": WH_TYPES[row_no % 3],
            "wh_type_rest": None if row_no % 3 == 1 else WH_TYPES[(row_no + 1) % 3],
        }
    if grain == GRAIN_SALES:
        # F20: форма sales-строки — собственные ссылки зерна (`contractor_ref`/
        # `nomenclature_ref`/`series_ref`) заполнены, detail- и balances-поля NULL,
        # `mass_fine_g` NULL (wire-None); `channel`/`dept_group`/`cost_rub` — NULL-ветки
        # по построению источника. `contractor_ref` может быть сентинелом (значение,
        # а не отсутствие — K5), CHECK допускает.
        return {
            "channel": None if row_no % 3 == 0 else "ОСП",
            "analytic_group_code": KNOWN_GROUP_CODES[row_no % len(KNOWN_GROUP_CODES)],
            "analytic_group_name": "Группа",
            "source_code": SALES_SOURCE_CODE,
            "contract_type_d": False,
            "use_flag": True,
            "qty_pcs": Decimal("1.000"),
            "mass_g": Decimal("2.500"),
            "mass_fine_g": None,
            "nomenclature_ref": bytes.fromhex(f"{row_no + 3:032x}"),
            "series_ref": bytes.fromhex(f"{row_no:032x}"),
            "contractor_ref": bytes(16) if row_no % 7 == 0 else bytes.fromhex(f"{row_no + 9:032x}"),
            "dept_group": None if row_no % 3 == 0 else "СУ",
            "cost_rub": Decimal("100.00"),
        }
    return {
        "channel": CHANNELS[row_no % len(CHANNELS)],
        "analytic_group_code": KNOWN_GROUP_CODES[row_no % len(KNOWN_GROUP_CODES)],
        "analytic_group_name": "Группа",
        "source_code": SOURCE_CODES[row_no % len(SOURCE_CODES)],
        "contract_type_d": False,
        "use_flag": True,
        "qty_pcs": Decimal("1.000"),
        "mass_g": Decimal("2.500"),
        "mass_fine_g": mass_fine_g,
        **_detail_row_values(grain),
    }


async def pin_version(session, capture_id: int, *, count: int = 1) -> list[int]:
    """Закрепить версию: создать `count` загрузок плана, ссылающихся на неё.

    Закреплённость — производное свойство «существует ссылка», поэтому закрепить версию
    можно только созданием ссылки; отдельного флага нет и не будет.
    """
    from db.models import LoadBatch

    created: list[int] = []
    for index in range(count):
        load = LoadBatch(
            loaded_at=datetime(2026, 8, 1, 12, index),
            loaded_by="operator@karatov.co",
            source_file="ФинПланГод26.xlsx",
            param_year=2026,
            param_plan_kind="Годовой",
            row_count=420,
            status="succeeded",
            capture_id=capture_id,
            mapping_version="v1",
        )
        session.add(load)
        await session.flush()
        created.append(load.id)
    await session.commit()
    return created


async def pin_by_declared_input(
    session, capture_id: int, *, count: int = 1, direction_code: str = "Розница"
) -> list[int]:
    """Закрепить версию строкой регистра объявленных входов (Ш6.2, Р-6).

    Второй источник закреплённости после `pin_version`: партия правки
    (`declared_input_batch`) с одной строкой, чья ссылка Р-3 ведёт на `capture_id`.
    Каждая партия несёт и базисный `load_batch` (ссылка Р-3 вторая, NOT NULL) — с
    `capture_id=None`, чтобы базис сам не пиннил ничего: тест изолирует один источник.

    Полный ключ строки фиксирован; `count` порождает несколько НЕЗАВИСИМЫХ партий
    правок одного ключа — история корректировок, где каждая версия ссылается на свой
    слепок (сценарий Р-6: согласовывались в разное время на разных данных).
    """
    from datetime import date as _date
    from decimal import Decimal as _Decimal

    from db.models import DeclaredInputBatch, DeclaredInputRow, LoadBatch

    created: list[int] = []
    for index in range(count):
        basis = LoadBatch(
            loaded_at=datetime(2026, 9, 1, 8, index),
            loaded_by="operator@karatov.co",
            source_file="ФинПланОп26.xlsx",
            param_year=2026,
            param_plan_kind="Оперативный",
            row_count=10,
            status="succeeded",
            capture_id=None,
            mapping_version="v1",
        )
        session.add(basis)
        await session.flush()
        batch = DeclaredInputBatch(
            client_ref=f"retention-pin-{capture_id}-{index}",
            row_count=1,
            status="accepted",
            loaded_at=datetime(2026, 9, 1, 9, index),
            loaded_by="operator@karatov.co",
        )
        session.add(batch)
        await session.flush()
        session.add(
            DeclaredInputRow(
                batch_id=batch.id,
                row_no=1,
                period=_date(2026, 12, 1),
                request_period=_date(2026, 12, 1),
                direction_code=direction_code,
                analytic_group_code="00001",
                mass_g=_Decimal("1500.000"),
                origin="manual",
                capture_id=capture_id,
                load_batch_id=basis.id,
            )
        )
        created.append(batch.id)
    await session.commit()
    return created


async def registry_snapshot(session) -> dict[str, Any]:
    """Снимок состояния регистра для сверки «до/после».

    Именно то, чем проверяется «сухой прогон не меняет ничего»: число версий, число строк
    ПО КАЖДОЙ версии, состояния и признаки очистки. Одного общего числа строк было бы
    недостаточно — оно не поймало бы перенос строк между версиями.

    Версии отдаются словарями с ИМЕНОВАННЫМИ полями, а не кортежами: с кортежами добавление
    поля в снимок молча сдвигало бы индексы во всех сверках, и тест продолжал бы «проходить»,
    сравнивая не то, что заявлено. Замечание ревью перед MR (`as_of` в снимок как раз и
    добавлялся).
    """
    from sqlalchemy import func as _func
    from sqlalchemy import select as _select

    from db.models import CaptureBatch, CaptureRow

    fields = (
        "capture_id",
        "grain",
        "as_of",
        "status",
        "rows_purged_at",
        "row_count",
        "checksum_qty_pcs",
        "checksum_mass_g",
        "checksum_mass_fine_g",
        "fingerprint",
    )
    versions = (
        await session.execute(
            _select(*(getattr(CaptureBatch, name) for name in fields)).order_by(
                CaptureBatch.capture_id
            )
        )
    ).all()
    rows = (
        await session.execute(
            _select(CaptureRow.capture_id, _func.count())
            .group_by(CaptureRow.capture_id)
            .order_by(CaptureRow.capture_id)
        )
    ).all()
    return {
        "versions": {row[0]: dict(zip(fields, row, strict=True)) for row in versions},
        "rows": dict(rows),
    }
