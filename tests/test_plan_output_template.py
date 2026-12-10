"""Шаблон загрузки, построенный из справочников (F7.2) — GET /plan-output/template.

specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md: структура из активных справочников,
round-trip через парсер — главная гарантия этапа (SC-001 спеки).
"""
from __future__ import annotations

from datetime import date
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import text

from app.planning.parser import parse_plan_output
from tests.fixtures_planning import DICT_ANALYTIC_GROUPS, DICT_DIRECTIONS

BASE = "/api/v1/fin-plan/plan-output"
TEMPLATE_URL = f"{BASE}/template"

GROUP_NAMES = {name for _, name in DICT_ANALYTIC_GROUPS}
DIRECTION_NAMES = {name for code, name in DICT_DIRECTIONS if code != "Итого"}


async def test_template_annual_structure_matches_active_dictionaries(planning_client, auth_headers):
    """F11.1: годовой шаблон «Плана выпуска» — плоский, предзаполняет декартово произведение
    направление × группа × месяц (действующее заключение F11, раздел 10.4); заменяет прежнюю
    проверку блочной структуры (research.md R9 — принятая односторонняя дверь)."""
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Годовой&year=2026", headers=auth_headers
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert ".xlsx" in r.headers["content-disposition"]

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    headers = [c.value for c in sheet[1]]
    assert headers == [
        "Период", "Направление", "Вид договора", "Аналитическая группа", "Масса",
        "Масса в чистоте",
    ]
    directions_col = {row[1].value for row in sheet.iter_rows(min_row=2)}
    groups_col = {row[3].value for row in sheet.iter_rows(min_row=2)}
    assert directions_col == DIRECTION_NAMES
    assert groups_col == GROUP_NAMES
    assert sheet.max_row - 1 == len(DIRECTION_NAMES) * len(GROUP_NAMES) * 12


async def test_template_operational_structure_matches_active_dictionaries(
    planning_client, auth_headers
):
    """F11.1 + П.6/REQ-6 (окно 026, ФД v7 §2): оперативный шаблон «Плана выпуска» — плоский,
    5 колонок; «Направление» предзаполняется активными кодами справочника (сентинел «Итого»
    исключён фильтром роутера — «без разбивки» оператор вносит вручную)."""
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Оперативный&year=2026", headers=auth_headers
    )
    assert r.status_code == 200

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    headers = [c.value for c in sheet[1]]
    assert headers == ["Период", "Направление", "Аналитическая группа", "Масса", "Масса в чистоте"]

    direction_col = {row[1].value for row in sheet.iter_rows(min_row=2)}
    assert direction_col == DIRECTION_NAMES
    groups_col = {row[2].value for row in sheet.iter_rows(min_row=2)}
    assert groups_col == GROUP_NAMES
    assert sheet.max_row - 1 == len(DIRECTION_NAMES) * len(GROUP_NAMES) * 12


async def test_template_annual_round_trips_through_parser(planning_client, auth_headers):
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Годовой&year=2026", headers=auth_headers
    )
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active

    filled = 0
    for row in sheet.iter_rows(min_row=2):
        if row[1].value in DIRECTION_NAMES and row[0].value.month == 1:  # январь
            row[4].value = 10.5  # Масса
            filled += 1

    buffer = BytesIO()
    workbook.save(buffer)

    rows, meta = parse_plan_output(
        buffer.getvalue(), plan_kind="Годовой", year=2026, source_file="shablon.xlsx"
    )
    assert len(rows) == filled == len(DIRECTION_NAMES) * len(GROUP_NAMES)
    assert {row.analytic_group_code for row in rows} == GROUP_NAMES
    assert {row.direction_code for row in rows} == DIRECTION_NAMES
    assert meta.row_count == filled


async def test_template_operational_round_trips_through_parser(planning_client, auth_headers):
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Оперативный&year=2026", headers=auth_headers
    )
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active

    filled = 0
    for row in sheet.iter_rows(min_row=2):
        if row[0].value.month == 1:  # январь — одна строка на (направление, группу)
            row[3].value = 5  # Масса (столбец D)
            filled += 1

    buffer = BytesIO()
    workbook.save(buffer)

    rows, meta = parse_plan_output(
        buffer.getvalue(), plan_kind="Оперативный", year=2026, source_file="shablon.xlsx"
    )
    assert len(rows) == filled == len(DIRECTION_NAMES) * len(GROUP_NAMES)
    assert {row.analytic_group_code for row in rows} == GROUP_NAMES
    # П.6/REQ-6: направление — реальные коды справочника из файла (образец плоской годовой);
    # строка «На ДД.ММ» в шаблоне не предзаполняется, поэтому as_of=None.
    assert {row.direction_code for row in rows} == DIRECTION_NAMES
    assert meta.as_of is None


async def test_template_invalid_plan_kind_returns_422(planning_client, auth_headers):
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Квартальный", headers=auth_headers)
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# F9.2 (specs/011-raskladki-po-pokazatelyu): показатель — параметр шаблона.
# ---------------------------------------------------------------------------


async def test_template_default_indicator_filename_unchanged(planning_client, auth_headers):
    """Regression guard (найдено /speckit-verify, F6): имя файла шаблона «Плана выпуска» — уже
    задокументированный контракт v1 (specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md);
    добавление параметра `indicator` не должно молча его менять."""
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Годовой", headers=auth_headers)
    assert r.status_code == 200
    assert 'filename="shablon-godovoy.xlsx"' in r.headers["content-disposition"]

    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Оперативный", headers=auth_headers
    )
    assert r.status_code == 200
    assert 'filename="shablon-operativny.xlsx"' in r.headers["content-disposition"]


async def test_template_new_indicator_filename_gets_slug(planning_client, auth_headers):
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Годовой&indicator=План остатков", headers=auth_headers
    )
    assert r.status_code == 200
    assert 'filename="shablon-godovoy-ostatki.xlsx"' in r.headers["content-disposition"]


async def test_template_operational_with_new_indicator_rejected(planning_client, auth_headers):
    """FR-020 применяется и к шаблону: «Оперативный» объявлен только для «Плана выпуска» — иначе
    шаблон отдал бы раскладку плана выпуска под именем файла другого показателя (найдено
    /speckit-verify, F-NEW-3)."""
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Оперативный&indicator=План остатков", headers=auth_headers
    )
    assert r.status_code == 400


# ------------------------------------------- F18: метка батча-основы (PR-BASIS) --------


async def test_template_with_capture_id_carries_label_row(planning_client, auth_headers):
    """REQ-1: параметр capture_id -> служебная строка «Батч-основа: N» первой строкой листа;
    шапка смещается, round-trip через парсер возвращает метку."""
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Годовой&year=2026&capture_id=42", headers=auth_headers
    )
    assert r.status_code == 200
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    assert sheet["A1"].value == "Батч-основа: 42"
    assert sheet["A2"].value == "Период"

    filled = 0
    for row in sheet.iter_rows(min_row=3):
        if row[1].value in DIRECTION_NAMES and row[0].value.month == 1:
            row[4].value = 10.5
            filled += 1
    buffer = BytesIO()
    workbook.save(buffer)
    rows, meta = parse_plan_output(
        buffer.getvalue(), plan_kind="Годовой", year=2026, source_file="shablon-basis.xlsx"
    )
    assert len(rows) == filled
    assert meta.capture_id == 42


async def test_template_without_capture_id_has_no_label_row(planning_client, auth_headers):
    """Регресс: без параметра первой строкой — шапка (живой поток и старые вызовы)."""
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Годовой&year=2026", headers=auth_headers)
    assert r.status_code == 200
    sheet = load_workbook(BytesIO(r.content)).active
    assert sheet["A1"].value == "Период"


async def test_template_operational_with_capture_carries_as_of_row(
    planning_client, planning_sessionmaker, auth_headers
):
    """028/П.9(б) (REQ-9): шаблон с базисом несёт строку даты версии «На ДД.ММ.ГГГГ»
    от as_of слепка-основы (до 028 владелец вписывал её руками). Полный год — год
    параметра загрузки не подменяет дату переходящего плана (инцидент 07.12, батч 19);
    round-trip возвращает as_of слепка даже при year=2027 (год из строки приоритетнее)."""
    async with planning_sessionmaker() as session:
        await session.execute(
            text(
                "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint, row_count,"
                " checksum_qty_pcs, checksum_mass_g, status, loaded_at, loaded_by) VALUES"
                " (54, '2026-12-08 06:00:00.000000', 'summary', :fingerprint, 1, '1.000',"
                " '2.000', 'accepted', '2026-12-08 06:00:01.000000', 'finplan-job@karatov.co')"
            ),
            {"fingerprint": "ab" * 32},
        )
        await session.commit()

    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Оперативный&year=2027&capture_id=54", headers=auth_headers
    )
    assert r.status_code == 200

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    assert sheet["A1"].value == "Батч-основа: 54"
    assert sheet["A2"].value == "На 08.12.2026"
    assert sheet["A3"].value == "Период"

    filled = 0
    for row in sheet.iter_rows(min_row=4):
        if row[0].value.month == 1:  # январь — одна строка на (направление, группу)
            row[3].value = 5  # Масса (столбец D)
            filled += 1
    buffer = BytesIO()
    workbook.save(buffer)
    rows, meta = parse_plan_output(
        buffer.getvalue(), plan_kind="Оперативный", year=2027, source_file="shablon-basis.xlsx"
    )
    assert len(rows) == filled
    assert meta.capture_id == 54
    # Год из строки (2026) приоритетнее year=2027 — инцидентная пара П.9.
    assert meta.as_of == date(2026, 12, 8)


async def test_template_operational_without_capture_record_has_no_as_of_row(
    planning_client, auth_headers
):
    """028/П.9(б): слепок не найден — строки даты версии НЕТ (канон F18: шаблон
    существование слепка не проверяет; NULL as_of — та же ветка), шапка сразу
    за «Батч-основа»."""
    r = await planning_client.get(
        f"{TEMPLATE_URL}?plan_kind=Оперативный&year=2026&capture_id=42", headers=auth_headers
    )
    assert r.status_code == 200
    sheet = load_workbook(BytesIO(r.content)).active
    assert sheet["A1"].value == "Батч-основа: 42"
    assert sheet["A2"].value == "Период"


async def test_template_requires_auth(planning_client):
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Годовой")
    assert r.status_code == 401


async def test_template_empty_dictionaries_returns_200_without_data_rows(client, auth_headers):
    """БД без засеянных справочников (фикстура `client`) — шапка есть, строк данных нет."""
    r = await client.get(f"{TEMPLATE_URL}?plan_kind=Оперативный", headers=auth_headers)
    assert r.status_code == 200
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    assert sheet.max_row == 1  # только строка шапки (F11.1: плоская, без строк-групп)
