"""Шаблон загрузки, построенный из справочников (F7.2) — GET /plan-output/template.

specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md: структура из активных справочников,
round-trip через парсер — главная гарантия этапа (SC-001 спеки).
"""
from __future__ import annotations

from io import BytesIO

from openpyxl import load_workbook

from app.planning.parser import parse_plan_output
from tests.fixtures_planning import DICT_ANALYTIC_GROUPS, DICT_DIRECTIONS

BASE = "/api/v1/fin-plan/plan-output"
TEMPLATE_URL = f"{BASE}/template"

GROUP_NAMES = {name for _, name in DICT_ANALYTIC_GROUPS}
DIRECTION_NAMES = {name for code, name in DICT_DIRECTIONS if code != "Итого"}


async def test_template_annual_structure_matches_active_dictionaries(planning_client, auth_headers):
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Годовой", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert ".xlsx" in r.headers["content-disposition"]

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    first_col = [row[0].value for row in sheet.iter_rows()]
    direction_headers = [v for v in first_col if v in DIRECTION_NAMES]
    assert set(direction_headers) == DIRECTION_NAMES
    # Сентинел «Итого» — не блок годового шаблона (только для оперативного).
    assert "Итого" not in first_col
    # Каждая группа встречается ровно один раз в каждом блоке направления.
    group_occurrences = [v for v in first_col if v in GROUP_NAMES]
    assert len(group_occurrences) == len(DIRECTION_NAMES) * len(GROUP_NAMES)


async def test_template_operational_structure_matches_active_dictionaries(
    planning_client, auth_headers
):
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Оперативный", headers=auth_headers)
    assert r.status_code == 200

    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    header_row = [c.value for c in sheet[1]]
    assert header_row[0] is None  # столбец A шапки пуст — без направления
    assert "Январь" in header_row and "Декабрь" in header_row

    group_rows = [row[0].value for row in sheet.iter_rows(min_row=2) if row[0].value is not None]
    assert set(group_rows) == GROUP_NAMES
    assert len(group_rows) == len(GROUP_NAMES)


async def test_template_annual_round_trips_through_parser(planning_client, auth_headers):
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Годовой", headers=auth_headers)
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active

    filled = 0
    for row in sheet.iter_rows():
        if row[0].value in GROUP_NAMES:
            row[1].value = 10.5  # Январь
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
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Оперативный", headers=auth_headers)
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active

    filled = 0
    for row in sheet.iter_rows(min_row=2):
        if row[0].value in GROUP_NAMES:
            row[1].value = 5  # Январь
            filled += 1

    buffer = BytesIO()
    workbook.save(buffer)

    rows, meta = parse_plan_output(
        buffer.getvalue(), plan_kind="Оперативный", year=2026, source_file="shablon.xlsx"
    )
    assert len(rows) == filled == len(GROUP_NAMES)
    assert {row.analytic_group_code for row in rows} == GROUP_NAMES
    # Без файла-баннера/строки «На ДД.ММ» — сентинел «Итого» и as_of=None (research.md R2).
    assert {row.direction_code for row in rows} == {"Итого"}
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


async def test_template_requires_auth(planning_client):
    r = await planning_client.get(f"{TEMPLATE_URL}?plan_kind=Годовой")
    assert r.status_code == 401


async def test_template_empty_dictionaries_returns_200_without_data_rows(client, auth_headers):
    """БД без засеянных справочников (фикстура `client`) — шапка есть, строк данных нет."""
    r = await client.get(f"{TEMPLATE_URL}?plan_kind=Оперативный", headers=auth_headers)
    assert r.status_code == 200
    workbook = load_workbook(BytesIO(r.content))
    sheet = workbook.active
    assert sheet.max_row == 1  # только строка шапки месяцев
