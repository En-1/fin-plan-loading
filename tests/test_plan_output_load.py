"""Эндпоинт загрузки плана выпуска (F4) — запись, версии, отказы.

specs/003-zapis-plana-v-registr/spec.md: US1 (загрузка), US2 (версии и «текущий план»),
US3 (отказ без частичной записи). Инварианты INV-A…INV-F — data-model.md §6.

БД тестов — SQLite с включённым `PRAGMA foreign_keys` (фикстура `planning_sessionmaker`),
справочники засеяны как после миграций 0002 + 0003.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from unittest import mock

import pytest
from sqlalchemy import func, select, update

from app.capture.models import PIN_SOURCE_LOAD_BATCH, SKIP_REASON_PINNED, PinnedRef
from app.capture.retention import load_version_snapshots, pinned_references, plan_for_grain
from app.planning import writer
from app.planning.layouts import format_as_of_label, parse_as_of_label
from app.planning.models import BatchMeta, PlanOutputRow
from app.planning.parser import parse_plan_output
from app.planning.queries import current_plan_statement
from app.planning.writer import LoadRejectedError, load_dimension_index
from db.models import CaptureBatch, LoadBatch, PlanOutputFact
from tests.conftest import make_token
from tests.fixtures_planning import (
    annual_fixture_aggregates_only_cells,
    annual_fixture_astronomic_mass_cells,
    annual_fixture_canon_cells,
    annual_fixture_case_mismatch_group_cells,
    annual_fixture_duplicate_tuple_cells,
    annual_fixture_negative_mass_cells,
    annual_fixture_non_numeric_mass_cells,
    annual_fixture_unknown_direction_cells,
    annual_fixture_unknown_group_cells,
    annual_fixture_unrecognized_header_cells,
    block_fixture_no_preamble_cells,
    block_fixture_with_preamble_cells,
    flat_output_annual_fixture_cells,
    flat_output_annual_fixture_fineness_exceeds_mass_cells,
    operational_fixture_cells,
    operational_fixture_invalid_as_of_cells,
    sales_fixture_cells,
    with_basis_label,
    workbook_bytes,
)

URL = "/api/v1/fin-plan/plan-output/load"

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _upload(cells: dict[str, object], filename: str = "ФинПланГод26.xlsx") -> dict:
    return {"file": (filename, workbook_bytes(cells), XLSX_MIME)}


async def _counts(sessionmaker) -> tuple[int, int]:
    """(строк регистра, записей журнала) — обе величины нужны, чтобы доказать «нет следа»."""
    async with sessionmaker() as session:
        facts = (
            await session.execute(select(func.count()).select_from(PlanOutputFact))
        ).scalar_one()
        batches = (
            await session.execute(select(func.count()).select_from(LoadBatch))
        ).scalar_one()
    return facts, batches


# --- US1: загрузка утверждённого плана --------------------------------------


async def test_annual_load_writes_all_leaf_facts(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Годовой плоский файл «Плана выпуска» (F11.1): записаны все листовые факты, сводка верна."""
    response = await planning_client.post(
        URL,
        files=_upload(flat_output_annual_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["row_count"] == 9
    assert body["param_year"] == 2026
    assert body["param_plan_kind"] == "Годовой"
    assert body["as_of"] is None
    assert body["source_file"] == "ФинПланГод26.xlsx"
    assert body["loaded_by"] == "user@karatov.co"  # из JWT, не из формы
    assert body["loaded_at"]

    async with planning_sessionmaker() as session:
        rows = (await session.execute(select(PlanOutputFact))).scalars().all()
        batch = (await session.get(LoadBatch, body["load_batch_id"]))

    # INV-A: row_count журнала == фактическому числу строк версии.
    assert len(rows) == batch.row_count == body["row_count"]
    assert batch.status == "succeeded"
    assert {row.load_batch_id for row in rows} == {body["load_batch_id"]}
    # INV-F: в регистре КОД зеркала, а не метка из Excel (блокер F4 №1).
    assert {row.analytic_group_code for row in rows} == {"00001", "00003", "00005"}
    assert {row.direction_code for row in rows} == {"ВЭД", "ОПТ заявки", "ОПТ остатки"}
    assert Decimal("100.01") in {row.mass_g for row in rows}
    assert Decimal("95.00") in {row.mass_fine_g for row in rows}


# --- F9.2: показатель — явный параметр загрузки ------------------------------


async def test_load_without_indicator_defaults_to_plan_vypuska(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Вызов без `indicator` — по-прежнему «План выпуска» (SC-005 F9.2), но с F11.1 это плоская
    раскладка, не блочная (research.md R9)."""
    response = await planning_client.post(
        URL,
        files=_upload(flat_output_annual_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    async with planning_sessionmaker() as session:
        rows = (await session.execute(select(PlanOutputFact))).scalars().all()
    assert {row.indicator_code for row in rows} == {"План выпуска"}
    assert all(row.mass_g is not None for row in rows)


async def test_load_with_explicit_indicator_routes_value_to_declared_measure(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-005: показатель «План остатков» кладёт значения в массу, не в оборачиваемость."""
    response = await planning_client.post(
        URL,
        files=_upload(block_fixture_no_preamble_cells(), "ostatki.xlsx"),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": "План остатков"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    async with planning_sessionmaker() as session:
        rows = (await session.execute(select(PlanOutputFact))).scalars().all()
    assert {row.indicator_code for row in rows} == {"План остатков"}
    assert rows and all(row.mass_g is not None for row in rows)
    assert all(row.turnover_months is None for row in rows)


async def test_load_sales_file_with_partial_measures_succeeds(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """US2 сквозным путём: плоская раскладка продаж с частично пустыми мерами (одна строка без
    выручки, одна без маржи) и отрицательной маржой грузится целиком, не отклоняется по INV-5
    (F9.2 ослабила её для показателей с несколькими объявленными мерами — эскалация владельцу)."""
    response = await planning_client.post(
        URL,
        files=_upload(sales_fixture_cells(), "prodazhi.xlsx"),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": "План продаж"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["row_count"] == 30

    async with planning_sessionmaker() as session:
        rows = (await session.execute(select(PlanOutputFact))).scalars().all()
    assert len(rows) == 30
    assert {row.indicator_code for row in rows} == {"План продаж"}
    assert any(row.revenue is None for row in rows)
    assert any(row.margin is None for row in rows)
    assert any(row.margin is not None and row.margin < 0 for row in rows)


# --- F9.3/REQ-8: тело ответа несёт показатель, преамбулу, отрицательную маржу ------


async def test_load_response_reports_indicator_and_negative_margin_count(
    planning_client, auth_headers
) -> None:
    """`sales_fixture_cells()` несёт ровно одну строку с отрицательной маржой (строка 2)."""
    response = await planning_client.post(
        URL,
        files=_upload(sales_fixture_cells(), "prodazhi.xlsx"),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": "План продаж"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["indicator"] == "План продаж"
    assert body["skipped_preamble"] == []  # плоская раскладка преамбулы не знает
    assert body["negative_margin_rows"] == 1


async def test_load_response_reports_skipped_preamble(
    planning_client, auth_headers
) -> None:
    response = await planning_client.post(
        URL,
        files=_upload(block_fixture_with_preamble_cells("Остатки"), "ostatki.xlsx"),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": "План остатков"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["indicator"] == "План остатков"
    assert body["skipped_preamble"] == ["Остатки"]
    assert body["negative_margin_rows"] == 0  # мера показателя — масса, отрицательной не бывает


async def test_load_response_default_indicator_and_no_negative_margin(
    planning_client, auth_headers
) -> None:
    """Регрессия: загрузка без параметра `indicator` — дефолт «План выпуска», счётчики нулевые."""
    response = await planning_client.post(
        URL,
        files=_upload(flat_output_annual_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["indicator"] == "План выпуска"
    assert body["skipped_preamble"] == []
    assert body["negative_margin_rows"] == 0


async def test_load_rejects_title_indicator_mismatch(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-017/Clarifications Q2: титульная строка называет «Остатки», параметр — другой показатель."""
    response = await planning_client.post(
        URL,
        files=_upload(block_fixture_with_preamble_cells("Остатки"), "x.xlsx"),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": "План оборачиваемости"},
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert "показатель" in response.json()["detail"]

    facts, batches = await _counts(planning_sessionmaker)
    assert (facts, batches) == (0, 0)


async def test_operational_load_uses_sentinel_direction_and_file_as_of(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Оперативный файл: направление-сентинел «Итого», дата версии из метки «На 21.07»."""
    response = await planning_client.post(
        URL,
        files=_upload(operational_fixture_cells(), "ФинПланОпер_21.07.xlsx"),
        data={"year": "2026", "plan_kind": "Оперативный"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["as_of"] == "2026-07-21"

    async with planning_sessionmaker() as session:
        rows = (await session.execute(select(PlanOutputFact))).scalars().all()
    assert len(rows) == 3
    assert {row.direction_code for row in rows} == {"Итого"}


async def test_as_of_parameter_overrides_file(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Clarifications Q4: явный параметр перекрывает дату из файла."""
    response = await planning_client.post(
        URL,
        files=_upload(operational_fixture_cells(), "оп.xlsx"),
        data={"year": "2026", "plan_kind": "Оперативный", "as_of": "2026-07-25"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["as_of"] == "2026-07-25"

    async with planning_sessionmaker() as session:
        batch = (await session.execute(select(LoadBatch))).scalars().one()
    assert batch.as_of == date(2026, 7, 25)


    async with planning_sessionmaker() as session:
        batch = (await session.execute(select(LoadBatch))).scalars().one()
    assert batch.as_of == date(2026, 7, 25)


async def test_as_of_year_from_label_takes_precedence_over_year_param(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """028/П.9 (REQ-9): «На 01.12.2026» — ГОД ИЗ СТРОКИ приоритетнее параметра загрузки.

    Инцидент 07.12 (батч 19): переходящий план окт-26…янв-27 с year=2027 и краткой
    меткой «На 01.12» записал as_of=2027-12-01 — дата в будущем; краткая форма на
    экране маскировала. Полный год в строке обязан закрывать эту дыру: файл несёт
    собственную дату, параметр — только дефолт.
    """
    cells = operational_fixture_cells(year=2027)
    cells["A1"] = "На 01.12.2026"
    response = await planning_client.post(
        URL,
        files=_upload(cells, "ФинПланОпер_01.12.2026.xlsx"),
        data={"year": "2027", "plan_kind": "Оперативный"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["as_of"] == "2026-12-01"

    async with planning_sessionmaker() as session:
        batch = (await session.execute(select(LoadBatch))).scalars().one()
    assert batch.as_of == date(2026, 12, 1)


async def test_as_of_without_year_still_uses_year_param(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """028/П.9: «На 21.07» без года — год из параметра загрузки, как до 028 (обратная
    совместимость: краткая форма года НЕ несёт и подменять его не должна)."""
    response = await planning_client.post(
        URL,
        files=_upload(operational_fixture_cells(year=2027), "ФинПланОпер_21.07.xlsx"),
        data={"year": "2027", "plan_kind": "Оперативный"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["as_of"] == "2027-07-21"


def test_parse_as_of_label_two_digit_year_is_not_a_year() -> None:
    """028/П.9: «На 01.12.26» — НЕ «год из строки»: две цифры форму не образуют,
    читается как «На 01.12» (год = параметру). Иначе любая «Дд.ММ.Чч» подменяла бы
    дату плана случайной цифрой. Заодно — канон записи (028/П.9б): шаблон пишет
    полный год, round-trip форма та же."""
    assert parse_as_of_label("На 01.12.26") == (1, 12, None)
    assert parse_as_of_label("На 01.12.2026") == (1, 12, 2026)
    assert parse_as_of_label("На 01.12") == (1, 12, None)
    assert parse_as_of_label("нет метки") is None
    assert format_as_of_label(date(2026, 12, 1)) == "На 01.12.2026"


async def test_load_requires_authentication(planning_client, planning_sessionmaker) -> None:
    """Гард на роутере (принцип VI): без токена — 401 и ни одной записи."""
    response = await planning_client.post(
        URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
    )

    assert response.status_code == 401
    assert await _counts(planning_sessionmaker) == (0, 0)


async def test_client_cannot_set_loaded_by(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """FR-003: автор — из токена. Поля формы `loaded_by`/`status` не существует, попытка
    передать их не должна ни приниматься, ни ломать загрузку."""
    response = await planning_client.post(
        URL,
        files=_upload(annual_fixture_canon_cells()),
        data={
            "year": "2026",
            "plan_kind": "Годовой",
            "indicator": _OSTATKI,
            "loaded_by": "самозванец@example.com",
            "status": "failed",
        },
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["loaded_by"] == "user@karatov.co"

    async with planning_sessionmaker() as session:
        batch = (await session.execute(select(LoadBatch))).scalars().one()
    assert batch.loaded_by == "user@karatov.co"
    assert batch.status == "succeeded"


async def test_unknown_plan_kind_is_request_shape_error(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """422 остаётся за формой запроса — так клиент отличает её от «файл не принят» (400)."""
    response = await planning_client.post(
        URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"year": "2026", "plan_kind": "Квартальный", "indicator": _OSTATKI},
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert await _counts(planning_sessionmaker) == (0, 0)


# --- US2: версии и «текущий план» -------------------------------------------


async def _load_annual(client, auth_headers) -> dict:
    response = await client.post(
        URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": _OSTATKI},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_repeated_load_creates_new_version_keeping_previous(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """INV-C: append-only — прежняя версия цела, новая добавлена (принцип III)."""
    first = await _load_annual(planning_client, auth_headers)
    second = await _load_annual(planning_client, auth_headers)

    assert first["load_batch_id"] != second["load_batch_id"]

    async with planning_sessionmaker() as session:
        total = (
            await session.execute(select(func.count()).select_from(PlanOutputFact))
        ).scalar_one()
        first_version = (
            await session.execute(
                select(func.count())
                .select_from(PlanOutputFact)
                .where(PlanOutputFact.load_batch_id == first["load_batch_id"])
            )
        ).scalar_one()

    assert total == 18
    assert first_version == 9  # строки первой версии не тронуты


async def test_current_plan_returns_only_latest_version(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """INV-D: «текущий план» = max(loaded_at) по кортежу измерений (правило контракта)."""
    await _load_annual(planning_client, auth_headers)
    second = await _load_annual(planning_client, auth_headers)

    async with planning_sessionmaker() as session:
        current = (await session.execute(current_plan_statement())).all()

    assert len(current) == 9  # по одной строке на кортеж измерений
    assert {row.load_batch_id for row in current} == {second["load_batch_id"]}


async def test_current_plan_ordered_by_loaded_at_not_by_id(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Правило — именно `max(loaded_at)`, а не «последний по id».

    На SQLite `loaded_at` имеет секундную точность, поэтому обе версии обычно получают одно и
    то же время, и предыдущий тест доказывает лишь тай-брейк по `id`. Здесь время первой версии
    сдвигается ВПЕРЁД: если бы правило опиралось на `id`, текущей осталась бы вторая.
    """
    first = await _load_annual(planning_client, auth_headers)
    second = await _load_annual(planning_client, auth_headers)

    async with planning_sessionmaker() as session:
        await session.execute(
            update(LoadBatch)
            .where(LoadBatch.id == first["load_batch_id"])
            .values(loaded_at=datetime(2030, 1, 1, 12, 0, 0))
        )
        await session.commit()
        current = (await session.execute(current_plan_statement())).all()

    assert {row.load_batch_id for row in current} == {first["load_batch_id"]}
    assert second["load_batch_id"] > first["load_batch_id"]  # id больше, но версия не текущая


async def test_current_plan_keeps_rows_missing_from_the_newer_version(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """INV-I: правило работает на кортеж, а не на версию целиком.

    Строка, которой в новой версии нет, остаётся в «текущем плане» из прежней — прямое
    следствие append-only: загрузка не объявляет отсутствующие строки удалёнными. Семантика
    важна для F5 (сверка), поэтому пришпилена тестом до того, как на неё начнут опираться.
    """
    full = await _load_annual(planning_client, auth_headers)

    # Вторая версия — тот же файл без блока «ОПТ остатки» (Цепи за январь и февраль).
    partial_cells = {
        key: value
        for key, value in annual_fixture_canon_cells().items()
        if key not in {"A12", "D12", "E12", "P12", "A13", "D13", "E13", "P13"}
    }
    response = await planning_client.post(
        URL,
        files=_upload(partial_cells),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": _OSTATKI},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    partial = response.json()
    assert partial["row_count"] == 7  # 9 минус 2 строки «ОПТ остатки»

    async with planning_sessionmaker() as session:
        current = (await session.execute(current_plan_statement())).all()

    by_batch: dict[int, set[str]] = {}
    for row in current:
        by_batch.setdefault(row.load_batch_id, set()).add(row.direction_code)

    assert len(current) == 9  # все 9 кортежей по-прежнему в текущем плане
    assert by_batch[partial["load_batch_id"]] == {"ВЭД", "ОПТ заявки"}
    assert by_batch[full["load_batch_id"]] == {"ОПТ остатки"}  # уцелело из прежней версии


# --- US3: отказы без частичной записи ---------------------------------------

#: Блочные фикстуры этого набора проверяются через «План остатков» (F11.1, specs/014-mass-fine-
#: measure): «План выпуска» — дефолт эндпоинта — стал плоским, и блочные файлы под ним больше не
#: разбираются (research.md R9, принятая односторонняя дверь) — см. `test_old_block_annual_file_
#: rejected_by_default_indicator` отдельно, ниже.
_OSTATKI = "План остатков"

REJECTED_CASES = [
    pytest.param(
        b"not an xlsx at all",
        "Годовой",
        None,
        "не является корректным .xlsx",
        id="not-xlsx",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_unrecognized_header_cells()),
        "Годовой",
        _OSTATKI,
        "Нераспознанный заголовок столбца",
        id="unrecognized-header",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_unknown_group_cells()),
        "Годовой",
        _OSTATKI,
        "не найдены в справочнике",
        id="unknown-analytic-group",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_case_mismatch_group_cells()),
        "Годовой",
        _OSTATKI,
        "Серебро акция",
        id="analytic-group-case-mismatch",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_non_numeric_mass_cells()),
        "Годовой",
        _OSTATKI,
        "нечисловое значение",
        id="non-numeric-mass",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_duplicate_tuple_cells()),
        "Годовой",
        _OSTATKI,
        "Повторяющийся кортеж измерений",
        id="duplicate-tuple",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_aggregates_only_cells()),
        "Годовой",
        _OSTATKI,
        "ни одного планового значения",
        id="no-plan-values",
    ),
    pytest.param(
        workbook_bytes(operational_fixture_invalid_as_of_cells()),
        "Оперативный",
        None,
        "Некорректная дата версии",
        id="invalid-as-of",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_unknown_direction_cells()),
        "Годовой",
        _OSTATKI,
        "Направления не найдены в справочнике",
        id="unknown-direction",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_negative_mass_cells()),
        "Годовой",
        _OSTATKI,
        "Масса вне допустимого диапазона",
        id="negative-mass",
    ),
    pytest.param(
        workbook_bytes(annual_fixture_astronomic_mass_cells()),
        "Годовой",
        _OSTATKI,
        # F9.2: сообщение обобщено на «меру» — та же структурная проверка представимости
        # числа теперь используется всеми блочными мерами, не только массой (research.md R9).
        "Значение меры вне допустимого диапазона",
        id="astronomic-mass",
    ),
    pytest.param(
        workbook_bytes(flat_output_annual_fixture_fineness_exceeds_mass_cells()),
        "Годовой",
        None,
        # F11.1/REQ-5 (найдено /speckit-verify, Н3): этот класс отказа проверялся только на
        # уровне writer-юнит-теста — здесь тот же сценарий сквозным путём через HTTP, тем же
        # приёмом, что остальные REJECTED_CASES (0 строк/0 записей журнала).
        "больше массы",
        id="fineness-exceeds-mass",
    ),
]


@pytest.mark.parametrize(("content", "plan_kind", "indicator", "expected"), REJECTED_CASES)
async def test_defective_file_rejected_without_any_write(
    planning_client,
    planning_sessionmaker,
    auth_headers,
    content: bytes,
    plan_kind: str,
    indicator: str | None,
    expected: str,
) -> None:
    """SC-002 / INV-B: 400 с внятной причиной, и ни строк регистра, ни записей журнала."""
    before = await _counts(planning_sessionmaker)
    data = {"year": "2026", "plan_kind": plan_kind}
    if indicator is not None:
        data["indicator"] = indicator

    response = await planning_client.post(
        URL,
        files={"file": ("plan.xlsx", content, XLSX_MIME)},
        data=data,
        headers=auth_headers,
    )

    assert response.status_code == 400, response.text
    assert expected in response.json()["detail"]
    assert await _counts(planning_sessionmaker) == before == (0, 0)


async def test_old_block_annual_file_rejected_by_default_indicator(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """F11.1: старый блочный годовой файл «Плана выпуска» (дефолт эндпоинта) отклоняется
    детерминированно существующим классом ошибки — принятая односторонняя дверь (research.md
    R9), не новый код."""
    response = await planning_client.post(
        URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )
    assert response.status_code == 400, response.text
    assert "без обязательных столбцов" in response.json()["detail"]
    assert await _counts(planning_sessionmaker) == (0, 0)


async def test_integrity_error_branch_rolls_back_and_hides_db_internals(
    planning_sessionmaker,
) -> None:
    """Страховочная ветка отката: рассинхрон справочника между чтением индекса и вставкой.

    Прикладная проверка измерений (FR-010) сделала эту ветку недостижимой через HTTP — но
    сама ветка осталась единственной защитой от рассинхрона, и без теста путь отката
    (принцип III) не покрыт. Подсовываем индекс, который «разрешает» направление,
    отсутствующее в БД, и проверяем: отказ прикладной, детали БД наружу не ушли, следа нет.
    """
    rows, meta = parse_plan_output(
        workbook_bytes(annual_fixture_canon_cells()),
        plan_kind="Годовой",
        year=2026,
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    async with planning_sessionmaker() as session:
        real = await load_dimension_index(session)
        desynced = replace(real, directions=real.directions | {"Направления-призрак"})
        ghost_rows = [
            replace(row, direction_code="Направления-призрак") if index == 0 else row
            for index, row in enumerate(rows)
        ]

        with pytest.raises(LoadRejectedError) as exc:
            await _write_with_index(session, ghost_rows, meta, desynced)

        assert "целостности БД" in str(exc.value)
        # Ни имени базы/схемы/таблицы, ни имени констрейнта из драйвера — только в логе.
        assert "fk_plan_output_fact" not in str(exc.value)
        assert not session.in_transaction()

    assert await _counts(planning_sessionmaker) == (0, 0)


async def _write_with_index(session, rows, meta, dimensions):
    """`write_plan_version` с подменённым индексом справочников (иначе он читает БД сам)."""
    with mock.patch.object(writer, "load_dimension_index", return_value=dimensions):
        return await writer.write_plan_version(session, rows, meta, loaded_by="tester")


async def test_loaded_by_truncated_to_column_length(
    planning_client, planning_sessionmaker
) -> None:
    """`loaded_by` — NVARCHAR(255). Длинный e-mail в токене не должен ронять загрузку.

    На SQLite длина не проверяется, поэтому без явной обрезки дефект был бы виден только
    на боевом MS SQL.
    """
    long_email = "и" * 300 + "@karatov.co"
    headers = {"Authorization": f"Bearer {make_token(email=long_email)}"}

    response = await planning_client.post(
        URL,
        files=_upload(annual_fixture_canon_cells()),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": _OSTATKI},
        headers=headers,
    )

    assert response.status_code == 201, response.text
    async with planning_sessionmaker() as session:
        batch = (await session.execute(select(LoadBatch))).scalars().one()
    assert len(batch.loaded_by) == 255


async def test_rejection_after_successful_load_keeps_previous_version_intact(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Отказ второй загрузки не трогает уже записанную версию (частичной записи нет)."""
    first = await _load_annual(planning_client, auth_headers)
    before = await _counts(planning_sessionmaker)

    response = await planning_client.post(
        URL,
        files=_upload(annual_fixture_unknown_group_cells()),
        data={"year": "2026", "plan_kind": "Годовой", "indicator": _OSTATKI},
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert await _counts(planning_sessionmaker) == before == (9, 1)

    async with planning_sessionmaker() as session:
        batch = await session.get(LoadBatch, first["load_batch_id"])
    assert batch.row_count == 9


# ---------------------------------------------------------------------------
# F9.1 — шестое измерение на пути записи (specs/010-vid-dogovora-i-mery)
# ---------------------------------------------------------------------------


async def test_two_facts_differing_only_by_contract_type_are_both_written(
    planning_sessionmaker,
) -> None:
    """Гранула действительно шестимерная: разрез по виду договора не теряется и не даёт дубль.

    Проверяется через `write_plan_version` (а не через эндпоинт): разбор раскладки с видом
    договора — это F9.2, а гранула регистра должна работать уже сейчас.
    """
    rows = [
        PlanOutputRow(
            period=date(2026, 1, 1),
            indicator_code="План продаж",
            plan_kind_code="Годовой",
            direction_code="ВЭД",
            # Парсер кладёт в это поле МЕТКУ из Excel; в код зеркала её переводит writer.
            analytic_group_code="Бриллианты",
            contract_type_code=contract_type,
            mass_g=Decimal("10.00"),
            revenue=Decimal("100.00"),
            margin=Decimal("26.40"),
        )
        for contract_type in ("С давальцем", "С покупателем")
    ]
    meta = BatchMeta(
        param_year=2026,
        param_plan_kind="Годовой",
        source_file="ФинПланГод26_Продажи.xlsx",
        row_count=2,
    )

    async with planning_sessionmaker() as session:
        result = await writer.write_plan_version(session, rows, meta, loaded_by="tester")

    assert result.row_count == 2
    async with planning_sessionmaker() as session:
        stored = (
            await session.execute(
                select(PlanOutputFact.contract_type_code, PlanOutputFact.revenue).order_by(
                    PlanOutputFact.contract_type_code
                )
            )
        ).all()
    assert [row.contract_type_code for row in stored] == ["С давальцем", "С покупателем"]
    assert all(row.revenue == Decimal("100.00") for row in stored)


async def test_full_six_dimension_duplicate_is_rejected_without_partial_write(
    planning_sessionmaker,
) -> None:
    """Идемпотентность версии сохранена: повтор кортежа ШЕСТИ измерений — отказ, 0 строк."""
    row = PlanOutputRow(
        period=date(2026, 1, 1),
        indicator_code="План выпуска",
        plan_kind_code="Годовой",
        direction_code="ВЭД",
        analytic_group_code="Бриллианты",
        contract_type_code="С покупателем",
        mass_g=Decimal("10.00"),
    )
    meta = BatchMeta(
        param_year=2026, param_plan_kind="Годовой", source_file="dup.xlsx", row_count=2
    )

    async with planning_sessionmaker() as session:
        with pytest.raises(LoadRejectedError, match="целостности БД"):
            await writer.write_plan_version(
                session, [row, replace(row, mass_g=Decimal("20.00"))], meta, loaded_by="t"
            )

    assert await _counts(planning_sessionmaker) == (0, 0)


async def test_default_contract_type_is_recorded_in_the_audit_log(
    planning_sessionmaker, caplog
) -> None:
    """INV-6: факт подстановки дефолта попадает в журнал приложения, с числом строк.

    Без этой записи «вид договора потерялся при разборе» неотличимо от «в файле честно было
    „С покупателем“» — а это разные утверждения о данных.

    Проверяется на `write_plan_version`, а не через эндпоинт: логгер сервиса настраивается в
    `app.main` (`basicConfig`), и перехват записей через HTTP-клиент зависел бы от конфигурации
    логирования, а не от поведения записи.
    """
    rows = [
        PlanOutputRow(
            period=date(2026, 1, 1),
            indicator_code="План выпуска",
            plan_kind_code="Годовой",
            direction_code="ВЭД",
            analytic_group_code="Бриллианты",
            mass_g=Decimal("10.00"),
        )
    ]
    meta = BatchMeta(
        param_year=2026, param_plan_kind="Годовой", source_file="default.xlsx", row_count=1
    )

    with caplog.at_level("INFO", logger="fin_plan.planning.writer"):
        async with planning_sessionmaker() as session:
            await writer.write_plan_version(session, rows, meta, loaded_by="tester")

    messages = [record.getMessage() for record in caplog.records]
    assert any("значение по умолчанию" in message for message in messages), messages
    assert any("«С покупателем»" in message for message in messages), messages

    async with planning_sessionmaker() as session:
        types = (
            (await session.execute(select(PlanOutputFact.contract_type_code).distinct()))
            .scalars()
            .all()
        )
    assert set(types) == {"С покупателем"}


async def test_annual_load_leaves_new_measures_empty(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """У «Плана выпуска» объявлены масса и масса в чистоте (F11.1): выручка/маржа/
    оборачиваемость ОТСУТСТВУЮТ, а не равны нулю."""
    response = await planning_client.post(
        URL,
        files=_upload(flat_output_annual_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    async with planning_sessionmaker() as session:
        rows = (
            await session.execute(
                select(
                    PlanOutputFact.mass_g,
                    PlanOutputFact.revenue,
                    PlanOutputFact.margin,
                    PlanOutputFact.turnover_months,
                )
            )
        ).all()
    assert rows
    for row in rows:
        assert row.mass_g is not None
        assert (row.revenue, row.margin, row.turnover_months) == (None, None, None)


async def test_current_plan_keeps_both_contract_types(planning_sessionmaker) -> None:
    """Правило «текущая версия» учитывает шестое измерение.

    Без вида договора в окне `row_number()` одна из двух строк молча исчезла бы из ответа
    потребителю — дефект, который не падает (research R5).
    """
    base = PlanOutputRow(
        period=date(2026, 1, 1),
        indicator_code="План выпуска",
        plan_kind_code="Годовой",
        direction_code="ВЭД",
        analytic_group_code="Бриллианты",
        mass_g=Decimal("10.00"),
    )
    meta = BatchMeta(
        param_year=2026, param_plan_kind="Годовой", source_file="two.xlsx", row_count=2
    )
    rows = [
        replace(base, contract_type_code="С покупателем"),
        replace(base, contract_type_code="С давальцем", mass_g=Decimal("20.00")),
    ]

    async with planning_sessionmaker() as session:
        await writer.write_plan_version(session, rows, meta, loaded_by="tester")

    async with planning_sessionmaker() as session:
        current = (await session.execute(current_plan_statement())).all()
    assert len(current) == 2
    assert {row.contract_type_code for row in current} == {"С покупателем", "С давальцем"}


# --- F18: метка батча-основы — приём, валидация слепка, пиннинг (REQ-3/REQ-5) --

CAPTURE_ID = 77


async def _seed_capture(sessionmaker, capture_id: int = CAPTURE_ID) -> None:
    """Живой слепок детального зерна — цель метки. Поля как у `_seed_operands` 019."""
    async with sessionmaker() as session:
        session.add(
            CaptureBatch(
                capture_id=capture_id,
                as_of=datetime(2026, 11, 16, 6, 0, 0),
                grain="detail",
                fingerprint="cd" * 32,
                row_count=1,
                checksum_qty_pcs=Decimal("1.000"),
                checksum_mass_g=Decimal("1.000"),
                status="accepted",
                loaded_by="finplan-job@karatov.co",
            )
        )
        await session.commit()


async def test_load_with_basis_label_writes_capture_id(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Позитив: метка «Батч-основа: 77» проходит разбор -> `load_batch.capture_id` -> тело."""
    await _seed_capture(planning_sessionmaker)

    response = await planning_client.post(
        URL,
        files=_upload(with_basis_label(flat_output_annual_fixture_cells(), capture_id=CAPTURE_ID)),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["capture_id"] == CAPTURE_ID
    assert body["row_count"] == 9  # метка — над шапкой, данные не задеты

    async with planning_sessionmaker() as session:
        batch = await session.get(LoadBatch, body["load_batch_id"])
    assert batch.capture_id == CAPTURE_ID


async def test_load_without_label_writes_null_capture_id(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Регресс переходности: файл без метки (живой поток оператора) — NULL, не 0."""
    response = await planning_client.post(
        URL,
        files=_upload(flat_output_annual_fixture_cells()),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["capture_id"] is None

    async with planning_sessionmaker() as session:
        batch = (await session.execute(select(LoadBatch))).scalars().one()
    assert batch.capture_id is None


async def test_load_with_unknown_capture_label_rejected_and_register_untouched(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Метка ссылается на несуществующий слепок -> 422 ДО записи, регистр нетронут (SC-002
    спеки 017: отказ целиком, без частичной записи — «нет следа» доказано счётчиками)."""
    response = await planning_client.post(
        URL,
        files=_upload(with_basis_label(flat_output_annual_fixture_cells(), capture_id=999)),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert "999" in response.json()["detail"]
    assert await _counts(planning_sessionmaker) == (0, 0)


async def test_loaded_version_pins_capture_snapshot_for_retention(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """REQ-5: записанная версия с меткой закрепляет слепок — `pinned_references` видит
    ссылку, а `plan_for_grain` (правило ретенции) МОЛЧАНИЕМ её не удаляет: закреплённая
    версия попадает в план с причиной пропуска, не выбрасывается (FR-007).
    До загрузки плана слепок за лимитом удалялся бы — тест доказывает именно изменение."""
    await _seed_capture(planning_sessionmaker)

    async with planning_sessionmaker() as session:
        assert await pinned_references(session, [CAPTURE_ID]) == {}  # ещё не закреплён

    response = await planning_client.post(
        URL,
        files=_upload(with_basis_label(flat_output_annual_fixture_cells(), capture_id=CAPTURE_ID)),
        data={"year": "2026", "plan_kind": "Годовой"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    load_batch_id = response.json()["load_batch_id"]

    async with planning_sessionmaker() as session:
        references = await pinned_references(session, [CAPTURE_ID])
        assert references == {
            CAPTURE_ID: (PinnedRef(source=PIN_SOURCE_LOAD_BATCH, id=load_batch_id),)
        }

        # Правило ретенции: лимит 0 «не хранить ничего» — закреплённый слепок не кандидат
        # на удаление, а строка плана с skip_reason (snapshot через load_version_snapshots,
        # чтобы прошла ветка `_with_pinning`, как в реальном прогоне).
        snapshots = await load_version_snapshots(session, "detail")
        candidates = plan_for_grain(snapshots, limit=0)
        assert len(candidates) == 1
        assert candidates[0].version.capture_id == CAPTURE_ID
        assert candidates[0].skip_reason == SKIP_REASON_PINNED
        assert not candidates[0].resumed
