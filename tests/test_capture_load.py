"""Публикация версии захвата через эндпоинт (F8.1) — позитив и негатив.

Главное правило этого файла: **после каждого отказа регистр обязан остаться нетронутым**.
Проверяется не «пришёл нужный код», а «код нужный И число версий и строк не изменилось» —
именно так закрывались тринадцать негативных сценариев `plan-output/load`, и именно этого
требует критерий приёмки SC-004.

Помощник `_registry_state` снимает состояние регистра целиком; каждый негативный тест
сравнивает снимок до и после.
"""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.capture.models import GRAIN_BALANCES, GRAIN_DETAIL, GRAIN_SALES, GRAIN_SUMMARY
from db.models import CaptureBatch, CaptureRow
from tests.conftest import make_token
from tests.fixtures_capture import (
    DEFAULT_AS_OF,
    DEFAULT_FINGERPRINT,
    cost_rub_checksum,
    gzip_bytes,
    make_capture,
    make_meta,
    make_rows,
    rows_to_csv,
    upload_files,
)

LOAD_URL = "/api/v1/fin-plan/capture/load"
BATCHES_URL = "/api/v1/fin-plan/capture/batches"
ROWS_URL = "/api/v1/fin-plan/capture/batches/rows"


async def _registry_state(sessionmaker) -> tuple[int, int]:
    """(число версий, число строк) — снимок регистра для сверки «до/после отказа»."""
    async with sessionmaker() as session:
        batches = await session.scalar(select(func.count()).select_from(CaptureBatch))
        rows = await session.scalar(select(func.count()).select_from(CaptureRow))
    return int(batches or 0), int(rows or 0)


async def _publish(client, headers, meta_json: str, rows_gz: bytes):
    return await client.post(LOAD_URL, headers=headers, files=upload_files(meta_json, rows_gz))


# --- позитив ----------------------------------------------------------------


async def test_daily_capture_is_published(planning_client, auth_headers) -> None:
    """SC-001: живой суточный захват публикуется, ответ несёт идентификатор версии."""
    meta_json, rows_gz, rows = make_capture(898, GRAIN_SUMMARY)

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    body = response.json()
    assert body["capture_id"] > 0
    assert body["created"] is True
    assert body["row_count"] == 898
    assert body["grain"] == GRAIN_SUMMARY
    assert body["as_of"] == DEFAULT_AS_OF.isoformat()
    assert body["status"] == "accepted"
    assert body["unknown_analytic_group_codes"] == []
    assert Decimal(body["checksums"]["mass_g"]) == sum(Decimal(r["mass_g"]) for r in rows)


async def test_author_comes_from_the_token_not_from_the_client(
    planning_client, auth_headers
) -> None:
    """Принцип III: аудит не должен зависеть от того, что о себе сообщил клиент."""
    meta_json, rows_gz, _ = make_capture(3)
    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    assert response.json()["loaded_by"] == "user@karatov.co"


async def test_weekly_capture_is_published(planning_client, auth_headers) -> None:
    meta_json, rows_gz, _ = make_capture(40, GRAIN_DETAIL)

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    assert response.json()["grain"] == GRAIN_DETAIL


async def test_both_grains_may_share_one_moment(planning_client, auth_headers) -> None:
    """Суточная и недельная версии одного момента — законное состояние, не конфликт."""
    for grain in (GRAIN_SUMMARY, GRAIN_DETAIL):
        meta_json, rows_gz, _ = make_capture(5, grain)
        assert (await _publish(planning_client, auth_headers, meta_json, rows_gz)).status_code == 201


async def test_diagnostics_are_stored_and_returned_verbatim(
    planning_client, auth_headers
) -> None:
    """Состав диагностики принадлежит владельцу: наша схема не связана с его метриками."""
    diagnostics = {
        "sources": [{"code": "ФактПлан", "vintage": "2026-08-14T08:41:03", "gap_seconds": 1179}],
        "completeness_checks": {"stability_probe": "passed"},
    }
    meta_json, rows_gz, _ = make_capture(3, source_diagnostics=diagnostics)
    await _publish(planning_client, auth_headers, meta_json, rows_gz)

    listed = await planning_client.get(BATCHES_URL, headers=auth_headers)
    assert listed.json()["items"][0]["source_diagnostics"] == diagnostics


async def test_repeat_returns_the_same_version(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """SC-002: повтор после таймаута безопасен — второй версии не появляется."""
    meta_json, rows_gz, _ = make_capture(50)
    first = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    assert first.status_code == 201
    state_after_first = await _registry_state(planning_sessionmaker)

    second = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert second.status_code == 200
    assert second.json()["capture_id"] == first.json()["capture_id"]
    assert second.json()["created"] is False
    assert await _registry_state(planning_sessionmaker) == state_after_first


async def test_unknown_analytic_group_is_accepted_and_disclosed(
    planning_client, auth_headers
) -> None:
    """SC-006: отказ означал бы «наше зеркало устарело» — наказание корректных данных."""
    rows = make_rows(5)
    rows[1]["analytic_group_code"] = "99999"
    rows[3]["analytic_group_code"] = "88888"
    meta_json = json.dumps(make_meta(rows))
    rows_gz = gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY))

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    assert response.json()["unknown_analytic_group_codes"] == ["88888", "99999"]
    assert response.json()["row_count"] == 5

    listed = await planning_client.get(BATCHES_URL, headers=auth_headers)
    assert listed.json()["items"][0]["unknown_analytic_group_codes"] == ["88888", "99999"]


async def test_unknown_source_code_is_accepted(planning_client, auth_headers) -> None:
    """Перечень источников — контракт владельца; второй справочник у нас устарел бы так же."""
    rows = make_rows(3)
    rows[0]["source_code"] = "НовыйИсточник"
    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(make_meta(rows)),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )
    assert response.status_code == 201


# --- негатив: после каждого отказа регистр нетронут (SC-004) -----------------


async def test_conflicting_content_on_the_same_moment(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """SC-003: два разных содержимого претендуют на один момент — это конфликт."""
    meta_json, rows_gz, _ = make_capture(10)
    first = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    before = await _registry_state(planning_sessionmaker)

    other_meta, other_rows, _ = make_capture(12, fingerprint="b" * 64)
    response = await _publish(planning_client, auth_headers, other_meta, other_rows)

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["error"] == "fingerprint_conflict"
    assert detail["capture_id"] == first.json()["capture_id"]
    assert detail["submitted_fingerprint"] == "b" * 64
    assert await _registry_state(planning_sessionmaker) == before


async def test_same_fingerprint_with_other_characteristics_is_a_conflict(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Клиент утверждает «то же содержимое», предъявляя другое — 409, а не тихий 200.

    Именно эту дыру закрывает структурная сверка: отпечаток мы не пересчитываем.
    """
    meta_json, rows_gz, _ = make_capture(10)
    await _publish(planning_client, auth_headers, meta_json, rows_gz)
    before = await _registry_state(planning_sessionmaker)

    # Тот же отпечаток и момент, но другое содержимое (и согласованная с ним meta).
    other_meta, other_rows, _ = make_capture(11)
    response = await _publish(planning_client, auth_headers, other_meta, other_rows)

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "checksum_conflict"
    assert await _registry_state(planning_sessionmaker) == before


async def test_declared_row_count_mismatch_is_a_request_defect_not_a_conflict(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Первичная публикация с расхождением — 422. Разведение 422 и 409 (заключение)."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(10)
    meta = make_meta(rows)
    meta["row_count"] = 11

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "row_count_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_declared_checksum_mismatch_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(10)
    meta = make_meta(rows)
    meta["checksums"]["mass_g"] = "0.001"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_broken_gzip_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    before = await _registry_state(planning_sessionmaker)
    meta_json, _, _ = make_capture(3)

    response = await _publish(planning_client, auth_headers, meta_json, b"not a gzip at all")

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "gzip_invalid"
    assert await _registry_state(planning_sessionmaker) == before


@pytest.mark.parametrize("mutation", ["missing", "extra", "reordered"])
async def test_bad_header_is_rejected(
    planning_client, planning_sessionmaker, auth_headers, mutation: str
) -> None:
    """Порядок колонок — часть контракта: перестановка молча испортила бы данные."""
    from app.capture.csv_reader import COLUMNS_SUMMARY

    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(4)
    header = list(COLUMNS_SUMMARY)
    if mutation == "missing":
        header = header[:-1]
    elif mutation == "extra":
        header = [*header, "direction_code"]
    else:
        header[0], header[1] = header[1], header[0]

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(make_meta(rows)),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY, header=header)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "header_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_unknown_grain_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3)
    meta = make_meta(rows)
    meta["grain"] = "hourly"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "meta_invalid"
    assert await _registry_state(planning_sessionmaker) == before


@pytest.mark.parametrize(
    ("column", "value"), [("mass_g", "не число"), ("qty_pcs", "-5.000"), ("period", "31.12.2026")]
)
async def test_bad_cell_is_rejected_with_coordinates(
    planning_client, planning_sessionmaker, auth_headers, column: str, value: str
) -> None:
    """FR-014: без координат источник чинят наугад, по одной попытке за дефект."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(6)
    # Метаданные считаются по ИСПРАВНОМУ набору, и только потом ячейка портится: иначе
    # тест падал бы в фикстуре, а не проверял поведение сервиса.
    meta_json = json.dumps(make_meta(rows))
    rows[4][column] = value

    response = await _publish(
        planning_client,
        auth_headers,
        meta_json,
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "row_invalid"
    assert detail["row"] == 5
    assert detail["column"] == column
    assert await _registry_state(planning_sessionmaker) == before


async def test_rejection_in_the_middle_leaves_no_partial_version(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Отказ на строке, которая заведомо попала уже во ВТОРУЮ порцию вставки.

    Это и есть проверка атомарности на практике: первая порция к этому моменту уже
    отправлена в БД, и только откат транзакции не даёт ей остаться.
    """
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(12_000)
    meta_json = json.dumps(make_meta(rows))
    rows[11_000]["mass_g"] = "битое значение"

    response = await _publish(
        planning_client,
        auth_headers,
        meta_json,
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["row"] == 11_001
    assert await _registry_state(planning_sessionmaker) == before


async def test_truncated_upload_leaves_no_version(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Обрыв соединения на середине: клиент прислал начало архива, продолжения нет.

    После отказа повторная публикация ПОЛНОГО набора обязана пройти штатно — предыдущая
    попытка не должна была занять момент.
    """
    before = await _registry_state(planning_sessionmaker)
    meta_json, rows_gz, _ = make_capture(3_000)

    broken = await _publish(planning_client, auth_headers, meta_json, rows_gz[: len(rows_gz) // 2])

    assert broken.status_code == 422
    assert await _registry_state(planning_sessionmaker) == before

    retry = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    assert retry.status_code == 201


# --- F8.4: масса в чистоте ----------------------------------------------------


async def test_legacy_payload_without_mass_fine_is_accepted_unchanged(
    planning_client, auth_headers
) -> None:
    """FR-007: payload без mass_fine_g (форма контракта до этого шага) — как раньше."""
    meta_json, rows_gz, _ = make_capture(10)

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    assert response.json()["checksums"]["mass_fine_g"] is None


async def test_capture_with_mass_fine_is_published_and_checksum_matches(
    planning_client, auth_headers
) -> None:
    """FR-005/FR-006: расширенный заголовок — мера сохраняется, чексумма считается по строкам."""
    meta_json, rows_gz, rows = make_capture(10, mass_fine=True)

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    expected = sum(
        (Decimal(r["mass_fine_g"]) for r in rows if r.get("mass_fine_g")), Decimal(0)
    )
    assert Decimal(response.json()["checksums"]["mass_fine_g"]) == expected
    assert any(r.get("mass_fine_g") == "" for r in rows), (
        "фикстура обязана содержать хотя бы одну пустую ячейку — иначе тест не отличает "
        "«частично заполнена» от «заполнена полностью»"
    )


async def test_extended_header_without_declared_checksum_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Расширенный заголовок обязан сопровождаться `checksums.mass_fine_g` — иначе рассинхрон."""
    before = await _registry_state(planning_sessionmaker)
    _, rows_gz, rows = make_capture(6, mass_fine=True)
    # meta строится БЕЗ mass_fine (заголовок rows при этом остаётся расширенным).
    meta = make_meta(rows, mass_fine=False)

    response = await _publish(planning_client, auth_headers, json.dumps(meta), rows_gz)

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_legacy_header_with_declared_checksum_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Заявленная `checksums.mass_fine_g` без расширенного заголовка — тот же рассинхрон."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(6)  # легаси-заголовок, mass_fine_g в rows нет вовсе
    meta = make_meta(rows, mass_fine=False)
    meta["checksums"]["mass_fine_g"] = "12.345"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_idempotent_repeat_with_mismatched_mass_fine_is_a_conflict(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Clarifications (spec.md): расхождение по новой мере при совпавшем отпечатке — конфликт,
    симметрично уже существующей защите `qty_pcs`/`mass_g`."""
    meta_json, rows_gz, _ = make_capture(10)  # версия БЕЗ меры
    await _publish(planning_client, auth_headers, meta_json, rows_gz)
    before = await _registry_state(planning_sessionmaker)

    # Тот же (as_of, grain, fingerprint) — идентичность повтора, но теперь С мерой.
    other_meta_json, other_rows_gz, _ = make_capture(10, mass_fine=True)

    response = await _publish(planning_client, auth_headers, other_meta_json, other_rows_gz)

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["error"] == "checksum_conflict"
    assert "mass_fine_g" in detail["mismatched"]
    assert await _registry_state(planning_sessionmaker) == before


async def test_idempotent_repeat_with_matching_absent_mass_fine_is_not_a_conflict(
    planning_client, auth_headers
) -> None:
    """Оба «неизвестно» (`None`) — совпадение, а не расхождение (spec.md, US1, сценарий 5)."""
    meta_json, rows_gz, _ = make_capture(10)
    first = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    repeat = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert repeat.status_code == 200
    assert repeat.json()["created"] is False
    assert repeat.json()["capture_id"] == first.json()["capture_id"]
    assert repeat.json()["checksums"]["mass_fine_g"] is None


@pytest.mark.parametrize(
    "value", ["-1.500", "1.5001", "1e2"], ids=["negative", "too-precise", "exponent"]
)
async def test_bad_mass_fine_cell_is_rejected_like_other_measures(
    planning_client, planning_sessionmaker, auth_headers, value: str
) -> None:
    """`_parse_optional_measure` переиспользует `_parse_measure` — та же форматная проверка."""
    from app.capture.csv_reader import COLUMNS_SUMMARY_EXTENDED

    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(6, mass_fine=True)
    rows[3]["mass_fine_g"] = value
    meta_json = json.dumps(make_meta(rows, mass_fine=True))

    response = await _publish(
        planning_client,
        auth_headers,
        meta_json,
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY, header=list(COLUMNS_SUMMARY_EXTENDED))),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "row_invalid"
    assert detail["row"] == 4
    assert detail["column"] == "mass_fine_g"
    assert await _registry_state(planning_sessionmaker) == before


async def test_zero_row_version_is_not_published(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    before = await _registry_state(planning_sessionmaker)
    meta = make_meta([])
    meta["row_count"] = 0

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv([], GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert await _registry_state(planning_sessionmaker) == before


async def test_missing_rows_part_is_a_request_form_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Дефект ФОРМЫ запроса — тот же 422, но со стандартной структурой FastAPI."""
    before = await _registry_state(planning_sessionmaker)
    meta_json, _, _ = make_capture(3)

    response = await planning_client.post(
        LOAD_URL, headers=auth_headers, data={"meta": meta_json}
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list), "форма запроса — структура FastAPI"
    assert await _registry_state(planning_sessionmaker) == before


async def test_oversized_meta_part_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """`meta` читается в память целиком, поэтому предел обязателен.

    Реалистичный сценарий — клиент перепутал части местами и прислал недельный набор в
    `meta`. Без предела это десятки МБ в память на каждый такой запрос.
    """
    before = await _registry_state(planning_sessionmaker)
    _, rows_gz, _ = make_capture(3)
    huge = "x" * (1024 * 1024 + 1)

    response = await _publish(planning_client, auth_headers, huge, rows_gz)

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert await _registry_state(planning_sessionmaker) == before


# --- доступ (FR-022) --------------------------------------------------------


@pytest.mark.parametrize("url", [LOAD_URL, BATCHES_URL, ROWS_URL])
async def test_capture_endpoints_require_a_token(
    planning_client, planning_sessionmaker, url: str
) -> None:
    before = await _registry_state(planning_sessionmaker)
    method = planning_client.post if url == LOAD_URL else planning_client.get
    assert (await method(url)).status_code == 401
    assert await _registry_state(planning_sessionmaker) == before


@pytest.mark.parametrize("url", [LOAD_URL, BATCHES_URL, ROWS_URL])
async def test_capture_endpoints_reject_token_without_service_code(
    planning_client, planning_sessionmaker, url: str
) -> None:
    """403 означает ровно одно: в claim `services` нет `fin_plan`. Модели прав нет."""
    before = await _registry_state(planning_sessionmaker)
    headers = {"Authorization": f"Bearer {make_token(services=['other_service'])}"}
    method = planning_client.post if url == LOAD_URL else planning_client.get
    assert (await method(url, headers=headers)).status_code == 403
    assert await _registry_state(planning_sessionmaker) == before


async def test_expired_token_is_rejected(planning_client, auth_headers) -> None:
    from datetime import timedelta

    headers = {"Authorization": f"Bearer {make_token(expires_in=timedelta(seconds=-10))}"}
    meta_json, rows_gz, _ = make_capture(2)
    assert (await _publish(planning_client, headers, meta_json, rows_gz)).status_code == 401


# --- моменты и гранулярности -----------------------------------------------


async def test_microseconds_of_the_moment_are_preserved(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """`as_of` — идентичность версии; двух прогонов одних суток без микросекунд не различить."""
    moment = datetime(2026, 8, 14, 9, 0, 42, 123456)
    meta_json, rows_gz, _ = make_capture(3, as_of=moment)
    await _publish(planning_client, auth_headers, meta_json, rows_gz)

    async with planning_sessionmaker() as session:
        stored = await session.scalar(select(CaptureBatch.as_of))
    assert stored == moment


async def test_captures_of_neighbouring_moments_are_separate_versions(
    planning_client, auth_headers
) -> None:
    """Отпечаток не уникален глобально: BI могла не измениться за сутки."""
    for day in (14, 15):
        meta_json, rows_gz, _ = make_capture(
            3, as_of=datetime(2026, 8, day, 9, 0, 42, 123456), fingerprint=DEFAULT_FINGERPRINT
        )
        assert (await _publish(planning_client, auth_headers, meta_json, rows_gz)).status_code == 201


async def test_more_rows_than_declared_is_rejected_without_running_the_whole_set(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Обратный случай к `row_count_mismatch`: строк БОЛЬШЕ, чем объявлено.

    Отказ тот же (422), но принципиально важно, что он наступает на первой лишней строке.
    Иначе набор, заведомо обречённый на 422, целиком проехал бы через БД в одной
    транзакции и только потом откатился.
    """
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(2_000)
    meta = make_meta(rows)
    meta["row_count"] = 10
    meta["checksums"] = {"qty_pcs": "1.000", "mass_g": "1.000"}

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "row_count_mismatch"
    assert detail["row"] == 11, "разбор обязан встать на первой лишней строке"
    assert await _registry_state(planning_sessionmaker) == before


async def test_declared_row_count_above_the_ceiling_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Потолок срабатывает по `meta`, то есть до открытия транзакции и до чтения строк."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3)
    meta = make_meta(rows)
    meta["row_count"] = 10_000_001

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "meta_invalid"
    assert await _registry_state(planning_sessionmaker) == before


async def test_measures_with_trailing_zeros_are_published(
    planning_client, auth_headers
) -> None:
    """«1.5000» — это ровно 1.500; выгрузки 1С пишут фиксированное число знаков.

    Отказ здесь ронял бы всю ночную публикацию из-за формы записи, а не из-за данных.
    """
    rows = make_rows(3)
    rows[0]["mass_g"] = "12.5000"
    rows[1]["qty_pcs"] = "7"
    meta = make_meta(rows)

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 201, response.text
    page = (
        await planning_client.get(
            f"{ROWS_URL}?capture_id={response.json()['capture_id']}", headers=auth_headers
        )
    ).json()
    assert Decimal(page["items"][0]["mass_g"]) == Decimal("12.5")
    assert Decimal(page["items"][1]["qty_pcs"]) == Decimal("7")


async def test_meta_in_wrong_encoding_names_the_real_cause(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Причина называется точно, а не «meta не является корректным JSON».

    Роутер отдаёт байты домену неиспорченными: декодирование с заменой битых байтов
    сделало бы эту диагностику недостижимой, а испорченный текст доехал бы до регистра.
    """
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3)
    meta = make_meta(rows, source_diagnostics={"источник": "ФактПлан"})
    broken = json.dumps(meta, ensure_ascii=False).encode("cp1251")

    response = await planning_client.post(
        LOAD_URL,
        headers=auth_headers,
        files={
            "meta": ("meta.json", broken, "application/json"),
            "rows": ("rows.csv.gz", gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)), "application/gzip"),
        },
    )

    assert response.status_code == 422
    assert "UTF-8" in response.json()["detail"]["message"]
    assert await _registry_state(planning_sessionmaker) == before


# --- зерно balances (F17) ------------------------------------------------------------------


async def test_balances_capture_is_published(planning_client, auth_headers) -> None:
    """SC-001: полный путь публикации balances — та же механика, что у существующих зерн;
    контрольная сумма не-объявленной меры — NULL, а не ноль (§8.2 ТЗ)."""
    meta_json, rows_gz, rows = make_capture(7, GRAIN_BALANCES)

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["grain"] == GRAIN_BALANCES
    assert body["status"] == "accepted"
    assert body["row_count"] == 7
    assert body["checksums"]["mass_fine_g"] is None
    assert Decimal(body["checksums"]["qty_pcs"]) == sum(Decimal(r["qty_pcs"]) for r in rows)
    assert Decimal(body["checksums"]["mass_g"]) == sum(Decimal(r["mass_g"]) for r in rows)
    assert body["unknown_analytic_group_codes"] == []


async def test_balances_rows_with_empty_wh_type_are_published_as_null(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """F17.1 (ТЗ §12/§13): пустая ячейка `wh_type` — NULL по построению источника,
    симметрично `wh_type_rest`: 201/accepted, NULL в `capture_row`, чтение отдаёт `null`.
    Прежний негатив «пустой `wh_type` → 422» (рецензия §6.1) переквалифицирован в приём."""
    rows = make_rows(6, GRAIN_BALANCES)
    empty = (0, 3)  # профиль живого отказа: «Пути»-получатели без типа склада
    for index in empty:
        rows[index]["wh_type"] = ""
    meta = make_meta(rows, GRAIN_BALANCES)

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_BALANCES)),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "accepted"
    assert body["row_count"] == 6
    capture_id = body["capture_id"]

    async with planning_sessionmaker() as session:
        stored = (
            await session.execute(
                select(CaptureRow.wh_type)
                .where(CaptureRow.capture_id == capture_id)
                .order_by(CaptureRow.row_no)
            )
        ).scalars().all()
    for index, wh_type in enumerate(stored):
        if index in empty:
            assert wh_type is None
        else:
            assert wh_type == rows[index]["wh_type"]

    read = await planning_client.get(
        f"{ROWS_URL}?capture_id={capture_id}", headers=auth_headers
    )
    assert read.status_code == 200
    for index, item in enumerate(read.json()["items"]):
        if index in empty:
            assert item["wh_type"] is None
        else:
            assert item["wh_type"] == rows[index]["wh_type"]


async def test_balances_repeat_is_idempotent(planning_client, auth_headers) -> None:
    meta_json, rows_gz, _ = make_capture(5, GRAIN_BALANCES)
    first = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    assert first.status_code == 201

    repeat = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert repeat.status_code == 200
    body = repeat.json()
    assert body["created"] is False
    assert body["capture_id"] == first.json()["capture_id"]


async def test_balances_other_fingerprint_on_same_moment_is_a_conflict(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    meta_json, rows_gz, _ = make_capture(4, GRAIN_BALANCES)
    await _publish(planning_client, auth_headers, meta_json, rows_gz)
    before = await _registry_state(planning_sessionmaker)

    other = make_capture(4, GRAIN_BALANCES, fingerprint="b" * 64)
    response = await _publish(planning_client, auth_headers, *other[:2])

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "fingerprint_conflict"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_same_fingerprint_other_characteristics_is_a_conflict(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    meta_json, rows_gz, _ = make_capture(4, GRAIN_BALANCES)
    await _publish(planning_client, auth_headers, meta_json, rows_gz)
    before = await _registry_state(planning_sessionmaker)

    other_meta, other_rows, _ = make_capture(5, GRAIN_BALANCES)
    response = await _publish(planning_client, auth_headers, other_meta, other_rows)

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "checksum_conflict"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_rejects_header_with_extra_channel(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Измерения balances отсутствуют в проводе: попытка прислать их — чужой заголовок."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_BALANCES)
    meta = make_meta(rows, GRAIN_BALANCES)
    header = ["period", "source_code", "channel"] + [
        c for c in rows_to_csv(rows, GRAIN_BALANCES).splitlines()[0].split(",")
        if c not in ("period", "source_code")
    ]

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_BALANCES, header=header)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "header_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_non_empty_measure_cell_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Провод соседей ДО их правки (`0.000`): 422 с координатами, регистр нетронут."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_BALANCES)
    rows[2]["mass_fine_g"] = "0.000"
    meta = make_meta(rows, GRAIN_BALANCES)

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_BALANCES)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "row_invalid"
    assert detail["row"] == 3
    assert detail["column"] == "mass_fine_g"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_row_removed_keeps_declared_count_is_a_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Мутация эталона (T015): строка убрана, meta не тронута — 422 row_count_mismatch."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(6, GRAIN_BALANCES)
    meta = make_meta(rows, GRAIN_BALANCES)

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows[:-1], GRAIN_BALANCES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "row_count_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_measure_mutation_is_a_checksum_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Мутация эталона (T015): одна ячейка массы изменена на 1 — суммы расходятся."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(6, GRAIN_BALANCES)
    meta = make_meta(rows, GRAIN_BALANCES)
    rows[0]["mass_g"] = str(Decimal(rows[0]["mass_g"]) + Decimal(1))

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_BALANCES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_declared_measure_key_is_a_checksum_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Мутация эталона (T015): ключ массы в чистости ЗАЯВЛЕН при не-объявленной мере —
    структурная сверка обязана поймать (None против заявленного числа)."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_BALANCES)
    meta = make_meta(rows, GRAIN_BALANCES)
    meta["checksums"]["mass_fine_g"] = "0.000"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_BALANCES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_balances_grain_literal_is_case_sensitive(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_BALANCES)
    meta = make_meta(rows, GRAIN_BALANCES)
    meta["grain"] = "Balances"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_BALANCES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "meta_invalid"
    assert await _registry_state(planning_sessionmaker) == before


# --- источник №8 «ЗаяФакт» (F19, grain summary) -------------------------------------------


def _zayafakt_rows() -> list[dict[str, str]]:
    """Строки витрины Э2-А соседей: 8-й источник в grain `summary` (ТЗ соседей 19.11).

    Меры — срез реалистичных объёмов по их замерам (месяц: 65 726 строк ТЧ / 2 689 заявок /
    166 173 шт; после свёртки summary ≈ +200–300 строк/день к текущим ~980): десятки штук на
    строку, масса — граммы. Сентинел их данных — безгрупповая аналитика (NULL, 2 строки,
    0,003 %): в `summary` колонка `analytic_group_code` непустая по контракту §3.3, поэтому
    витрина публикует такие строки с кодом-заполнителем вне справочника — приёмник группу
    по значениям не валидирует (§5), код лишь раскрывается в ответе.
    """
    rows = make_rows(7, GRAIN_SUMMARY)
    measures = (
        ("24.000", "71.500"),
        ("6.000", "18.240"),
        ("312.000", "940.000"),
        ("2.000", "6.700"),
        ("87.000", "260.100"),
        ("1.000", "3.200"),
        ("45.000", "142.860"),
    )
    for row, (qty_pcs, mass_g) in zip(rows, measures, strict=True):
        row["source_code"] = "ЗаяФакт"
        row["qty_pcs"] = qty_pcs
        row["mass_g"] = mass_g
    for index in (3, 5):  # сентинел: безгрупповая аналитика (2 строки их замеров)
        rows[index]["analytic_group_code"] = "99999"
        rows[index]["analytic_group_name"] = "Безгрупповая аналитика"
    return rows


async def test_zayafakt_summary_capture_is_published(
    planning_client, auth_headers
) -> None:
    """F19: источник №8 «ЗаяФакт» (summary-only) принимается общими правилами и читается
    тем же путём; безгрупповой сентинел не блокирует приём, а раскрывается в ответе."""
    rows = _zayafakt_rows()
    meta_json = json.dumps(make_meta(rows))
    rows_gz = gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY))

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["grain"] == GRAIN_SUMMARY
    assert body["status"] == "accepted"
    assert body["row_count"] == len(rows)
    assert body["unknown_analytic_group_codes"] == ["99999"]
    assert Decimal(body["checksums"]["qty_pcs"]) == sum(Decimal(r["qty_pcs"]) for r in rows)
    assert Decimal(body["checksums"]["mass_g"]) == sum(Decimal(r["mass_g"]) for r in rows)

    read = await planning_client.get(
        f"{ROWS_URL}?capture_id={body['capture_id']}", headers=auth_headers
    )
    assert read.status_code == 200
    items = read.json()["items"]
    assert len(items) == len(rows)
    assert {item["source_code"] for item in items} == {"ЗаяФакт"}
    for row, item in zip(rows, items, strict=True):
        assert item["analytic_group_code"] == row["analytic_group_code"]
        assert Decimal(item["qty_pcs"]) == Decimal(row["qty_pcs"])
        assert Decimal(item["mass_g"]) == Decimal(row["mass_g"])


async def test_zayafakt_repeat_is_idempotent(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """F19: повторная публикация того же батча «ЗаяФакт» — та же версия (200), регистр
    не растёт: ежедневный поезд витрины ходит одним и тем же составом."""
    rows = _zayafakt_rows()
    meta_json = json.dumps(make_meta(rows))
    rows_gz = gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY))

    first = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    assert first.status_code == 201
    state_after_first = await _registry_state(planning_sessionmaker)

    repeat = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert repeat.status_code == 200
    body = repeat.json()
    assert body["created"] is False
    assert body["capture_id"] == first.json()["capture_id"]
    assert body["row_count"] == len(rows)
    assert await _registry_state(planning_sessionmaker) == state_after_first


# --- зерно sales (F20) --------------------------------------------------------------------


#: Заголовок провода соседей (кейс-файл 01.12, фактический, разделитель запятая, UTF-8):
#: 15 колонок — `mass_fine_g` присутствует и всегда пустая (wire-None, вариант (а) 01.12).
SALES_HEADER = (
    "period,source_code,contractor_ref,contract_type_d,channel,analytic_group_code,"
    "analytic_group_name,dept_group,nomenclature_ref,series_ref,use_flag,qty_pcs,mass_g,"
    "mass_fine_g,cost_rub"
)

#: Кейс-строки K1–K6 из кейс-файла соседей (`docs/task-specs/sales-capture-edge-cases.md`,
#: живой прогон 1.12 18:39) — ДОСЛОВНО, включая вторую строку K1 и строку K2 с пустой
#: `cost_rub`: приёмник тестируется на правилах соседей, не на нашей интерпретации.
SALES_CASE_LINES = (
    # K1 — отрицательная строка-возврат (нетто-семантика; живых строк класса 445)
    "2026-11-01,Продажи,83e900155d04190f11ebd570f86c5a0b,0,ОСП,00001,Бриллианты,"
    "Остатки ОСП,b8c73cecef5d465311ef8fa6350e7332,b8b83cecef5d465311efb1573559c9b5,"
    "1,-1.000,-3.810,,-54155.980",
    "2026-11-01,Продажи,86e90015176c443711e0e83daabaed5d,0,ОСП,00005,Цепи,"
    "СУ,b1320015176c470511de6a0a07411ce0,b8cb3cecef5d465311efe947309c901a,"
    "1,-1.000,-4.810,,-38677.070",
    # K2 — NULL `cost_rub` («мера не объявлена для строки»; живой слепок 10:07 имел 92)
    "2026-11-01,Продажи,83e900155d04190f11ebd570f86c5a0b,0,ОСП,00001,Бриллианты,"
    "Остатки ОСП,b8c73cecef5d465311ef8fa6350e7332,b8b83cecef5d465311efb1573559c9b5,"
    "1,-1.000,-3.810,,",
    # K3 — ветка 2/3 (Е-ком / Розница) с реальным контрагентом
    "2026-11-01,Продажи,a2d90cc47a4d832911ea52fe3ad54853,0,,00001,Бриллианты,"
    ",94290025904c71d711e4e82cf290cd55,b2eeb83fd21b9ded11f17c4c7f685444,"
    "1,1.000,0.290,,14758.000",
    # K4 — ветка 4: контрагент = ref группы «Интернет покупатели» (230 строк)
    "2026-11-01,Продажи,a3c247a0d6b3b79e40993d6ba56a9e69,0,,00001,Бриллианты,"
    ",83f000155d04191711ec86491263c27e,b8b43cecef5d465311ee7f9febcab2fb,"
    "1,1.000,2.780,,78749.000",
    # K5 — сентинел `contractor_ref` (32 нуля) + сентинел-группа '00000' (10 795 строк)
    "2026-11-01,Продажи,00000000000000000000000000000000,0,,00000,00000,"
    ",83ca0015176c470511ded37ce21e8106,83ed00155d04191011ec415eac8a849a,"
    "1,1.000,1.000,,2200.000",
    # K6 — `mass_g` ≠ `qty_pcs` × Вес серии: мера документа как есть (1 108 строк)
    "2026-11-01,Продажи,00000000000000000000000000000000,0,,00000,00000,"
    ",b8cc3cecef5d465311eff9c837b05c1a,b8cd3cecef5d465311f02feefc3a1c8e,"
    "1,1.000,1.000,,4850.000",
)

#: Мета-счётчики соседей (ТЗ, «Мета хранится как прислана»): `null_rub_rows` — их
#: диагностика, сервис не интерпретирует и не валидирует.
SALES_DIAGNOSTICS = {
    "sources": [{"code": "Продажи", "vintage": "2026-12-01T18:39:11", "class": "snapshot"}],
    "null_rub_rows": 1,
}


def _sales_case_rows() -> list[dict[str, str]]:
    """Кейс-строки в строковых словарях — по заголовку провода соседей, без мутаций."""
    columns = SALES_HEADER.split(",")
    return [dict(zip(columns, line.split(","), strict=True)) for line in SALES_CASE_LINES]


def _sales_case_publication() -> tuple[str, bytes, list[dict[str, str]]]:
    """Публикация из кейс-строк: мета строится ПО строкам (согласована по построению).

    Счётчик `null_rub_rows` едет в `source_diagnostics` — как у соседей: произвольный
    JSON, хранимый как есть.
    """
    from tests.fixtures_capture import checksums

    rows = _sales_case_rows()
    qty, mass = checksums(rows)
    meta = {
        "as_of": "2026-12-01T18:39:11.000000",
        "grain": GRAIN_SALES,
        "fingerprint": "5a20" + "0" * 60,
        "row_count": len(rows),
        "checksums": {
            "qty_pcs": str(qty),
            "mass_g": str(mass),
            "cost_rub": str(cost_rub_checksum(rows)),
        },
        "source_diagnostics": SALES_DIAGNOSTICS,
    }
    csv_text = SALES_HEADER + "\n" + "\n".join(SALES_CASE_LINES) + "\n"
    return json.dumps(meta, ensure_ascii=False), gzip_bytes(csv_text), rows


async def test_sales_capture_is_published(planning_client, auth_headers) -> None:
    """SC-001: полный путь публикации sales; Σ`cost_rub` обязательна числом, Σ`mass_fine_g`
    — NULL (wire-None, ровно как balances)."""
    meta_json, rows_gz, rows = make_capture(7, GRAIN_SALES)

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["grain"] == GRAIN_SALES
    assert body["status"] == "accepted"
    assert body["row_count"] == 7
    assert Decimal(body["checksums"]["qty_pcs"]) == sum(Decimal(r["qty_pcs"]) for r in rows)
    assert Decimal(body["checksums"]["mass_g"]) == sum(Decimal(r["mass_g"]) for r in rows)
    assert Decimal(body["checksums"]["cost_rub"]) == cost_rub_checksum(rows)
    assert body["checksums"]["mass_fine_g"] is None
    assert body["unknown_analytic_group_codes"] == []


async def test_sales_case_lines_are_published_verbatim(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """REQ-9: кейс-строки K1–K6 соседей — дословно (raw-провода, включая вторую строку K1
    и строку K2 с пустой `cost_rub`): 201/accepted, строки в БД с их семантикой, чтение API
    несёт новые колонки (критерий соседей №3 «чтение их средствами без отдельной ветки»)."""
    meta_json, rows_gz, rows = _sales_case_publication()

    response = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "accepted"
    assert body["row_count"] == len(rows) == 7
    assert Decimal(body["checksums"]["qty_pcs"]) == sum(Decimal(r["qty_pcs"]) for r in rows)
    assert Decimal(body["checksums"]["mass_g"]) == sum(Decimal(r["mass_g"]) for r in rows)
    assert Decimal(body["checksums"]["cost_rub"]) == cost_rub_checksum(rows)
    # Сентинел-группа K5/K6 — код вне зеркала: принят и раскрыт, не блокирует приём
    assert body["unknown_analytic_group_codes"] == ["00000"]
    capture_id = body["capture_id"]

    # Мета соседей хранится как прислана: счётчик NULL-руб не валидируется (K2) —
    # проверяется чтением (сводка версии отдаёт диагностику в исходном виде)
    summary = await planning_client.get(
        f"{BATCHES_URL}?grain={GRAIN_SALES}&limit=1", headers=auth_headers
    )
    assert summary.status_code == 200
    assert summary.json()["items"][0]["source_diagnostics"] == SALES_DIAGNOSTICS

    async with planning_sessionmaker() as session:
        stored = (
            await session.execute(
                select(
                    CaptureRow.qty_pcs,
                    CaptureRow.mass_g,
                    CaptureRow.cost_rub,
                    CaptureRow.contractor_ref,
                    CaptureRow.channel,
                    CaptureRow.dept_group,
                )
                .where(CaptureRow.capture_id == capture_id)
                .order_by(CaptureRow.row_no)
            )
        ).all()
    assert len(stored) == 7
    # K1/K1-2 — отрицательные меры приняты (нетто), в Σ входят со знаком
    assert Decimal(stored[0][0]) == Decimal("-1.000")
    assert Decimal(stored[0][1]) == Decimal("-3.810")
    assert Decimal(stored[1][2]) == Decimal("-38677.07")
    # K2 — NULL руб (мера не объявлена для строки), НЕ ноль
    assert stored[2][2] is None
    # K3/K4 — channel/dept_group NULL по построению источника (ветки 2–4)
    assert stored[3][4] is None and stored[3][5] is None
    # K5/K6 — сентинел контрагента: 16 нулевых байт (значение, не отсутствие)
    assert stored[5][3] == bytes(16)
    assert stored[6][3] == bytes(16)
    # K1 — контрагент распарсен в 16 байт
    assert stored[0][3] == bytes.fromhex("83e900155d04190f11ebd570f86c5a0b")

    read = await planning_client.get(
        f"{ROWS_URL}?capture_id={capture_id}", headers=auth_headers
    )
    assert read.status_code == 200
    items = read.json()["items"]
    assert len(items) == 7
    # Новые колонки в чтении API — единый кодовый путь, без отдельной sales-ветки
    for row, item in zip(rows, items, strict=True):
        assert item["contractor_ref"] == row["contractor_ref"].lower()
        assert Decimal(item["qty_pcs"]) == Decimal(row["qty_pcs"])
        assert Decimal(item["mass_g"]) == Decimal(row["mass_g"])
        assert item["dept_group"] == (row["dept_group"] or None)
        assert item["channel"] == (row["channel"] or None)
        assert item["mass_fine_g"] is None
        if row["cost_rub"]:
            assert Decimal(item["cost_rub"]) == Decimal(row["cost_rub"])
        else:
            assert item["cost_rub"] is None


async def test_sales_repeat_is_idempotent(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Ежедневный поезд соседей ходит одним составом: повтор — та же версия, регистр не растёт."""
    meta_json, rows_gz, _ = _sales_case_publication()
    first = await _publish(planning_client, auth_headers, meta_json, rows_gz)
    assert first.status_code == 201
    state_after_first = await _registry_state(planning_sessionmaker)

    repeat = await _publish(planning_client, auth_headers, meta_json, rows_gz)

    assert repeat.status_code == 200
    body = repeat.json()
    assert body["created"] is False
    assert body["capture_id"] == first.json()["capture_id"]
    assert await _registry_state(planning_sessionmaker) == state_after_first


async def test_sales_negative_measures_stay_rejected_for_other_grains(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """REQ-2 (регресс): знак расшарен ТОЛЬКО sales — отрицательная мера у summary — 422,
    регистр нетронут (K1 у НЕ-sales)."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_SUMMARY)
    rows[0]["mass_g"] = "-3.810"
    meta = make_meta(rows, GRAIN_SUMMARY)

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "row_invalid"
    assert detail["column"] == "mass_g"
    assert await _registry_state(planning_sessionmaker) == before


async def test_sales_rejects_header_with_extra_column(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Лишняя колонка заголовка — чужой заголовок, ровно как у balances."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_SALES)
    meta = make_meta(rows, GRAIN_SALES)
    header = ["period", "source_code", "channel"] + [
        c for c in SALES_HEADER.split(",") if c not in ("period", "source_code")
    ]

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SALES, header=header)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "header_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_sales_cost_rub_mutation_is_a_checksum_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Мутация эталона (T015): ячейка рубля изменена — Σ`cost_rub` расходится, 422."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(6, GRAIN_SALES)
    meta = make_meta(rows, GRAIN_SALES)
    rows[0]["cost_rub"] = str(Decimal(rows[0]["cost_rub"]) + Decimal("1.00"))

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SALES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_sales_missing_cost_rub_key_is_a_checksum_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """REQ-5: мера зерном ЗАЯВЛЕНА — ключ `cost_rub` в checksums обязателен; его отсутствие
    (None против фактического нуля-в-шкале) — структурный дефект, не «легаси-заголовок»."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_SALES)
    meta = make_meta(rows, GRAIN_SALES)
    del meta["checksums"]["cost_rub"]

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SALES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_sales_declared_cost_rub_key_at_other_grains_is_a_checksum_defect(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """REQ-5 (зеркало balances): у НЕ-sales мера не заявлена — присланный ключ `cost_rub`
    ловится сверкой (заявлено число против фактического None)."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_SUMMARY)
    meta = make_meta(rows, GRAIN_SUMMARY)
    meta["checksums"]["cost_rub"] = "0.00"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SUMMARY)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "checksum_mismatch"
    assert await _registry_state(planning_sessionmaker) == before


async def test_sales_non_empty_mass_fine_cell_is_rejected(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    """Wire-None (вариант (а) 01.12): НЕ-пустая `mass_fine_g` у sales — бито у источника,
    422 с координатами; регистр нетронут."""
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_SALES)
    rows[2]["mass_fine_g"] = "0.000"
    meta = make_meta(rows, GRAIN_SALES)

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SALES)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "row_invalid"
    assert detail["row"] == 3
    assert detail["column"] == "mass_fine_g"
    assert await _registry_state(planning_sessionmaker) == before


async def test_sales_grain_literal_is_case_sensitive(
    planning_client, planning_sessionmaker, auth_headers
) -> None:
    before = await _registry_state(planning_sessionmaker)
    rows = make_rows(3, GRAIN_SALES)
    meta = make_meta(rows, GRAIN_SALES)
    meta["grain"] = "Sales"

    response = await _publish(
        planning_client,
        auth_headers,
        json.dumps(meta),
        gzip_bytes(rows_to_csv(rows, GRAIN_SALES)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "meta_invalid"
    assert await _registry_state(planning_sessionmaker) == before
