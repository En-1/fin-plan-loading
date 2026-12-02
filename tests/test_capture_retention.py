"""Ретенция регистра выборки (F8.2): лимиты, раздельность, пиннинг, идемпотентность.

Главная проверка файла — **раздельность лимитов** (SC-002). §9 контракта владельца прямо
предостерегает от ошибки «60 суточных версий съели историю недельных», и её недостаточно
объявить невозможной: она проверяется на состоянии, где одна гранулярность переполнена, а
вторая заведомо в пределах лимита.

Вторая по важности — **пиннинг при ретенции** (SC-003). Тут существенно, что внешний ключ
`fk_load_batch_capture` эту защиту НЕ обеспечивает: он запрещает удалить запись версии, а
ретенция удаляет строки — ссылки на них нет. То есть проверка в коде здесь единственная
защита, и ассерция «FK на месте» её не заменяет.

Версии создаются прямо в БД (`seed_versions`), а не публикацией через HTTP: для лимита 60
понадобилось бы 63 полных приёма. Приём закрыт своим набором.
"""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import func, select

from app.capture.models import (
    ACTION_CANDIDATE,
    ACTION_ROWS_PURGED,
    ACTION_SKIPPED,
    GRAIN_BALANCES,
    GRAIN_DETAIL,
    GRAIN_SUMMARY,
    MODE_REAL,
    SKIP_REASON_PINNED,
    STATUS_ACCEPTED,
    STATUS_PURGED,
)
from db.models import CaptureBatch, CaptureRow
from tests.fixtures_capture import (
    pin_by_declared_input,
    pin_version,
    registry_snapshot,
    seed_versions,
)

RETENTION_URL = "/api/v1/fin-plan/capture/retention"


async def _run(client, headers, **payload) -> dict:
    response = await client.post(RETENTION_URL, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


async def _rows_by_version(session) -> dict[int, int]:
    result = await session.execute(
        select(CaptureRow.capture_id, func.count()).group_by(CaptureRow.capture_id)
    )
    return dict(result.all())


async def _statuses(session) -> dict[int, str]:
    result = await session.execute(select(CaptureBatch.capture_id, CaptureBatch.status))
    return dict(result.all())


@pytest.fixture
async def session(planning_sessionmaker):
    async with planning_sessionmaker() as db_session:
        yield db_session


async def test_expired_versions_lose_rows_but_keep_metadata(
    planning_client, auth_headers, session
) -> None:
    """SC-001: строки у 60 свежих остаются, число ВЕРСИЙ не меняется, метаданные целы."""
    daily = await seed_versions(session, 63, GRAIN_SUMMARY, rows_each=4)
    weekly = await seed_versions(
        session, 8, GRAIN_DETAIL, rows_each=5, first_as_of=datetime(2026, 3, 1, 3, 0)
    )
    before = await registry_snapshot(session)
    versions_before = len(before["versions"])

    report = await _run(planning_client, auth_headers, confirm=True)

    assert report["mode"] == MODE_REAL
    assert report["versions_purged"] == 5, report
    # Число версий не изменилось: исчезают строки, а не свидетельство загрузки.
    assert await session.scalar(select(func.count()).select_from(CaptureBatch)) == versions_before

    rows = await _rows_by_version(session)
    assert set(rows) == set(daily[3:]) | set(weekly[2:]), "строки у последних 60 и 6"
    assert sum(rows.values()) == 60 * 4 + 6 * 5

    # Метаданные и контрольные суммы очищенных версий совпадают со снимком «до» поле в поле.
    after = (await registry_snapshot(session))["versions"]
    unchanged = (
        "grain",
        "as_of",
        "row_count",
        "checksum_qty_pcs",
        "checksum_mass_g",
        "checksum_mass_fine_g",
        "fingerprint",
    )
    for capture_id, was in before["versions"].items():
        purged = capture_id in set(daily[:3]) | set(weekly[:2])
        now = after[capture_id]
        for field in unchanged:
            assert now[field] == was[field], f"{field} версии {capture_id} изменился"
        assert now["status"] == (STATUS_PURGED if purged else STATUS_ACCEPTED)
        assert (now["rows_purged_at"] is not None) is purged, "признак только у очищенных"


async def test_limits_are_counted_per_grain_independently(
    planning_client, auth_headers, session
) -> None:
    """SC-002: переполнение суточной истории НЕ трогает недельную.

    Ровно та ошибка, от которой предостерегает §9 контракта: считать лимит по регистру
    целиком вместо каждой гранулярности отдельно.
    """
    await seed_versions(session, 63, GRAIN_SUMMARY, rows_each=4)
    weekly = await seed_versions(
        session, 2, GRAIN_DETAIL, rows_each=7, first_as_of=datetime(2026, 3, 1, 3, 0)
    )
    weekly_rows_before = {
        capture_id: count
        for capture_id, count in (await _rows_by_version(session)).items()
        if capture_id in weekly
    }

    report = await _run(planning_client, auth_headers, confirm=True)

    rows_after = await _rows_by_version(session)
    assert {cid: rows_after[cid] for cid in weekly} == weekly_rows_before
    assert {item["grain"] for item in report["items"]} == {GRAIN_SUMMARY}


async def test_overflowing_weekly_does_not_touch_daily(
    planning_client, auth_headers, session
) -> None:
    """Обратный случай: недельных больше лимита, суточных мало — суточные целы."""
    daily = await seed_versions(session, 3, GRAIN_SUMMARY, rows_each=4)
    await seed_versions(
        session, 9, GRAIN_DETAIL, rows_each=6, first_as_of=datetime(2026, 3, 1, 3, 0)
    )
    daily_rows_before = {
        cid: count for cid, count in (await _rows_by_version(session)).items() if cid in daily
    }

    report = await _run(planning_client, auth_headers, confirm=True)

    rows_after = await _rows_by_version(session)
    assert {cid: rows_after[cid] for cid in daily} == daily_rows_before
    assert {item["grain"] for item in report["items"]} == {GRAIN_DETAIL}
    assert report["versions_purged"] == 3


async def test_pinned_version_survives_retention(planning_client, auth_headers, session) -> None:
    """SC-003 (первая половина): запиненная версия сохраняет строки и попадает в отчёт.

    Версия ставится ЗА лимит намеренно: без ссылки она была бы очищена, поэтому тест
    проверяет именно защиту, а не то, что версия и так вне выборки.
    """
    daily = await seed_versions(session, 63, GRAIN_SUMMARY, rows_each=4)
    pinned_id = daily[1]  # 62-я по свежести — заведомо за лимитом 60
    load_batch_ids = await pin_version(session, pinned_id, count=2)

    report = await _run(planning_client, auth_headers, confirm=True)

    rows = await _rows_by_version(session)
    assert rows[pinned_id] == 4, "строки закреплённой версии не удаляются"
    assert (await _statuses(session))[pinned_id] == STATUS_ACCEPTED

    skipped = [item for item in report["items"] if item["action"] == ACTION_SKIPPED]
    assert [item["capture_id"] for item in skipped] == [pinned_id]
    assert skipped[0]["skip_reason"] == SKIP_REASON_PINNED
    assert skipped[0]["pinned_refs"] == len(load_batch_ids) == 2
    assert report["versions_skipped"] == 1
    assert report["versions_purged"] == 2, "две остальные истёкшие всё равно очищены"


async def test_declared_input_pins_version_beyond_limit(
    planning_client, auth_headers, session
) -> None:
    """Р-6 (Ш6.2/REQ-1): слепок, на который ссылается строка регистра входов, переживает ретенцию.

    Та же защита, что у загрузок плана (SC-003), но источник ДРУГОЙ — строка правки
    несёт ссылку Р-3 на слепок. Мотив Р-6: детальный слой живёт ~неделю, и без пиннинга
    согласованная корректировка старше недели теряла бы слепок, на котором
    согласовывалась.
    """
    daily = await seed_versions(session, 63, GRAIN_SUMMARY, rows_each=4)
    pinned_id = daily[1]  # 62-я по свежести — заведомо за лимитом 60
    batch_ids = await pin_by_declared_input(session, pinned_id)

    report = await _run(planning_client, auth_headers, confirm=True)

    rows = await _rows_by_version(session)
    assert rows[pinned_id] == 4, "строки слепка согласованной правки не удаляются"
    assert (await _statuses(session))[pinned_id] == STATUS_ACCEPTED

    skipped = [item for item in report["items"] if item["action"] == ACTION_SKIPPED]
    assert [item["capture_id"] for item in skipped] == [pinned_id]
    assert skipped[0]["skip_reason"] == SKIP_REASON_PINNED
    assert skipped[0]["pinned_refs"] == len(batch_ids) == 1, "закрепитель назван в отчёте"
    assert report["versions_skipped"] == 1
    assert report["versions_purged"] == 2, "две прочие истёкшие всё равно очищены"


async def test_superseded_declared_input_still_pins_its_snapshot(
    planning_client, auth_headers, session
) -> None:
    """REQ-2: пиннится и историческая (superseded) строка регистра, не только действующая.

    Две правки одного полного ключа согласованы от РАЗНЫХ слепков; действующая —
    вторая. Фильтр «только current» оставил бы первую без слепка-основания: слепок
    удалился бы, а строка регистра продолжала ссылаться на него (Р-3). Строки
    регистра не удаляются никогда — значит, и слепки не должны (договорённость Ш6.2 №2).
    """
    daily = await seed_versions(session, 64, GRAIN_SUMMARY, rows_each=4)
    old_snapshot, new_snapshot = daily[1], daily[2]  # обе за лимитом 60
    await pin_by_declared_input(session, old_snapshot)  # историческая правка
    await pin_by_declared_input(session, new_snapshot)  # действующая правка того же ключа

    report = await _run(planning_client, auth_headers, confirm=True)

    rows = await _rows_by_version(session)
    assert rows[old_snapshot] == 4 and rows[new_snapshot] == 4, "закреплены ОБА слепка"
    skipped = sorted(
        item["capture_id"] for item in report["items"] if item["action"] == ACTION_SKIPPED
    )
    assert skipped == sorted([old_snapshot, new_snapshot])
    assert report["versions_skipped"] == 2
    assert report["versions_purged"] == 2, "незакреплённые истёкшие очищены как обычно"


async def test_second_run_deletes_nothing_more(planning_client, auth_headers, session) -> None:
    """FR-008: идемпотентность по результату. Уже очищенные кандидатами не становятся."""
    await seed_versions(session, 62, GRAIN_SUMMARY, rows_each=4)
    first = await _run(planning_client, auth_headers, confirm=True)
    snapshot = await registry_snapshot(session)

    second = await _run(planning_client, auth_headers, confirm=True)

    assert first["rows_deleted"] == 8
    assert second["rows_deleted"] == 0
    assert second["items"] == []
    assert await registry_snapshot(session) == snapshot
    # Но запись прогона всё равно появилась: журнал фиксирует прогоны, а не изменения.
    assert second["run_id"] != first["run_id"]


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"summary_limit": 0}, "summary_limit"),
        ({"summary_limit": -1}, "summary_limit"),
        ({"detail_limit": 0}, "detail_limit"),
        ({"chunk_rows": 0}, "chunk_rows"),
    ],
)
async def test_limit_below_one_is_rejected(
    planning_client, auth_headers, session, payload, field
) -> None:
    """FR-009: правило, оставляющее ноль версий, ретенцией не является — 422, не «удалить всё».

    Это самый опасный ввод во всей фиче: трактовка нуля как «удалить историю целиком»
    превратила бы обнулённый параметр в уничтожение регистра.
    """
    await seed_versions(session, 5, GRAIN_SUMMARY, rows_each=4)
    snapshot = await registry_snapshot(session)

    response = await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={**payload, "confirm": True}
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["error"] == "purge_params_invalid"
    assert field in response.json()["detail"]["message"]
    assert await registry_snapshot(session) == snapshot


async def test_freshness_is_measured_by_as_of_not_load_time(
    planning_client, auth_headers, session
) -> None:
    """FR-004: версия, опубликованная задним числом, занимает лимит как СТАРАЯ.

    Момент захвата у неё самый ранний, а время загрузки — самое позднее. Отбор по
    `loaded_at` сохранил бы её и удалил бы более свежий по существу захват.
    """
    recent = await seed_versions(
        session, 2, GRAIN_SUMMARY, rows_each=4, first_as_of=datetime(2026, 6, 1, 9, 0)
    )
    backdated = await seed_versions(
        session, 1, GRAIN_SUMMARY, rows_each=4, first_as_of=datetime(2026, 1, 1, 9, 0)
    )

    report = await _run(planning_client, auth_headers, summary_limit=2, confirm=True)

    assert [item["capture_id"] for item in report["items"]] == backdated
    assert set(await _rows_by_version(session)) == set(recent)


async def test_dry_run_is_the_default_and_changes_nothing(
    planning_client, auth_headers, session
) -> None:
    """SC-005: прогон БЕЗ `confirm` — сухой. Забытый параметр не удаляет данные."""
    await seed_versions(session, 63, GRAIN_SUMMARY, rows_each=4)
    snapshot = await registry_snapshot(session)

    report = await _run(planning_client, auth_headers)

    assert report["mode"] == "dry"
    assert report["rows_deleted"] == 0
    assert [item["action"] for item in report["items"]] == [ACTION_CANDIDATE] * 3
    assert all(item["rows_planned"] == 4 for item in report["items"])
    assert await registry_snapshot(session) == snapshot


async def test_dry_run_and_real_run_select_the_same_versions(
    planning_client, auth_headers, session
) -> None:
    """FR-017: предпросмотр и удаление отбирают одно и то же — иначе предпросмотр бесполезен."""
    await seed_versions(session, 65, GRAIN_SUMMARY, rows_each=4)
    await seed_versions(
        session, 8, GRAIN_DETAIL, rows_each=3, first_as_of=datetime(2026, 3, 1, 3, 0)
    )

    preview = await _run(planning_client, auth_headers)
    real = await _run(planning_client, auth_headers, confirm=True)

    assert [(i["capture_id"], i["rows_planned"]) for i in preview["items"]] == [
        (i["capture_id"], i["rows_planned"]) for i in real["items"]
    ]
    assert [i["action"] for i in real["items"]] == [ACTION_ROWS_PURGED] * 7
    assert real["rows_deleted"] == preview["items"][0]["rows_planned"] * 5 + 3 * 2


async def test_resumed_version_is_purged_even_when_pinned(
    planning_client, auth_headers, session
) -> None:
    """FR-006a — ЕДИНСТВЕННОЕ исключение из защиты закреплённой версии, и оно осознанное.

    Версия уже в состоянии очистки: часть строк удалена, полным свидетельством входов она
    быть перестала. Остановка дочистки не спасла бы план — чтение очищаемой версии и так
    отдаёт пусто, — но оставила бы версию незавершённой навсегда. Поэтому дочистка идёт до
    конца, а факт пишется в журнал числом ссылок.

    Найдено гейтом `/speckit-verify`: контракт обещал защиту БЕЗУСЛОВНО, а код (правильно)
    дочищал. Исправлен контракт и добавлена эта проверка.
    """
    from sqlalchemy import update

    from app.capture.models import STATUS_PURGING
    from db.models import CapturePurgeItem

    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=6)
    victim = ids[1]  # самая свежая — лимитом не задета
    await pin_version(session, victim, count=2)
    await session.execute(
        update(CaptureBatch).where(CaptureBatch.capture_id == victim).values(status=STATUS_PURGING)
    )
    await session.commit()

    report = await _run(planning_client, auth_headers, confirm=True)

    assert [item["capture_id"] for item in report["items"]] == [victim]
    assert report["items"][0]["resumed"] is True
    assert (await _rows_by_version(session)).get(victim, 0) == 0, "дочистка доведена до конца"

    # Пострадавший план обязан быть виден в журнале, а не обнаружиться при разборе.
    item = (
        await session.execute(
            select(CapturePurgeItem).where(CapturePurgeItem.capture_id == victim)
        )
    ).scalar_one()
    assert item.pinned_refs == 2, "число ссылающихся загрузок фиксируется и при дочистке"


@pytest.mark.parametrize("value", [True, False, "1", 1.0, None])
async def test_limits_reject_anything_that_is_not_a_plain_integer(
    planning_client, auth_headers, session, value
) -> None:
    """Строгая типизация лимита. `true` — самый опасный из этих значений.

    Найдено гейтом `/speckit-verify`: pydantic без `strict` приводил `true` к `1`, то есть
    `{"summary_limit": true, "confirm": true}` означало «хранить одну версию» и уничтожало
    почти всю историю гранулярности. Доменная проверка `bool` до этого не доходила —
    приведение случалось раньше неё.

    `None` в этом списке — законное значение (взять лимит из настроек), поэтому для него
    ожидается успех; остальные обязаны отклоняться.
    """
    await seed_versions(session, 5, GRAIN_SUMMARY, rows_each=3)
    snapshot = await registry_snapshot(session)

    response = await planning_client.post(
        RETENTION_URL,
        headers=auth_headers,
        json={"summary_limit": value, "confirm": True},
    )

    if value is None:
        assert response.status_code == 200
        assert response.json()["limits"]["summary"] == 60
    else:
        assert response.status_code == 422, f"{value!r} принято как лимит: {response.text}"
    assert await registry_snapshot(session) == snapshot, "ни при одном из значений не удалено"


async def test_dry_run_reports_zero_versions_purged(
    planning_client, auth_headers, session
) -> None:
    """Сухой прогон не «очистил» ни одной версии — журнал удалений не должен врать.

    Найдено гейтом `/speckit-verify`: итог считался как «действие не равно skipped», и у
    сухого прогона кандидаты попадали в `versions_purged`.
    """
    from db.models import CapturePurgeRun

    await seed_versions(session, 63, GRAIN_SUMMARY, rows_each=3)

    report = await _run(planning_client, auth_headers)

    assert report["mode"] == "dry"
    assert len(report["items"]) == 3, "кандидаты видны в составе items"
    assert report["versions_purged"] == 0, "но очищено — ноль"
    assert report["rows_deleted"] == 0
    run = (
        await session.execute(select(CapturePurgeRun).order_by(CapturePurgeRun.run_id.desc()))
    ).scalars().first()
    assert (run.mode, run.versions_purged, run.rows_deleted) == ("dry", 0, 0)


@pytest.mark.parametrize("value", [2**31, 3_000_000_000, 2**63])
async def test_limit_above_storage_capacity_is_rejected_with_422(
    planning_client, auth_headers, session, value
) -> None:
    """Верхняя граница лимита. Найдено гейтом `/speckit-verify`.

    Применённые лимиты пишутся в журнал прогона колонками `INT`, поэтому значение больше
    2 147 483 647 не помещается. Без проверки «щедрый лимит» падал **500** на вставке записи
    прогона — притом что spec обещает: заведомо большой лимит ДОПУСКАЕТСЯ. Направление отказа
    было безопасным (падение до первого удаления), но 500 со стеком вместо 422 — это дефект
    контракта, а не «безопасное поведение».
    """
    await seed_versions(session, 3, GRAIN_SUMMARY, rows_each=3)
    snapshot = await registry_snapshot(session)

    response = await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={"summary_limit": value, "confirm": True}
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["error"] == "purge_params_invalid"
    assert await registry_snapshot(session) == snapshot


async def test_generous_limit_within_capacity_is_allowed(
    planning_client, auth_headers, session
) -> None:
    """А вот большой, но помещающийся лимит — допускается: это ослабление правила."""
    await seed_versions(session, 3, GRAIN_SUMMARY, rows_each=3)
    snapshot = await registry_snapshot(session)

    report = await _run(planning_client, auth_headers, summary_limit=2**31 - 1, confirm=True)

    assert report["items"] == []
    assert report["limits"]["summary"] == 2**31 - 1, "применённое значение записано как есть"
    assert await registry_snapshot(session) == snapshot


async def test_resumed_pinned_version_reports_references_in_the_response(
    planning_client, auth_headers, session
) -> None:
    """N-2 от гейта: дочистка закреплённой версии обязана назвать ссылки В ОТВЕТЕ.

    Точки чтения журнала у сервиса нет, поэтому ответ — единственная программная поверхность,
    на которой оператор узнает, что пострадала доказательная база записанного плана. Раньше
    `pinned_refs` отдавался только при пропуске, и самый неприятный случай приходил молча.
    """
    from sqlalchemy import update

    from app.capture.models import STATUS_PURGING

    ids = await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=6)
    victim = ids[1]
    await pin_version(session, victim, count=3)
    await session.execute(
        update(CaptureBatch).where(CaptureBatch.capture_id == victim).values(status=STATUS_PURGING)
    )
    await session.commit()

    report = await _run(planning_client, auth_headers, confirm=True)

    item = next(i for i in report["items"] if i["capture_id"] == victim)
    assert item["resumed"] is True
    assert item["pinned_refs"] == 3, "ссылки названы, хотя это не пропуск"
    assert "skip_reason" not in item, "это не пропуск — версия действительно дочищена"


@pytest.mark.parametrize("value", [1, "yes", "on", "TRUE", "maybe", 2])
async def test_confirm_must_be_a_strict_boolean(
    planning_client, auth_headers, session, value
) -> None:
    """Подтверждение в JSON-теле — строго логическое. Замечание ревью перед MR.

    Без `StrictBool` значения `1`, `"yes"`, `"on"` приводились бы к истине и УДАЛЯЛИ данные,
    тогда как лимиты в том же запросе уже отклоняли нестрогие значения.

    Строгость относится именно к JSON-телу `POST /capture/retention`, где у значения есть тип.
    У `DELETE /capture/batches/{id}` подтверждение приходит query-параметром, где значения
    ВСЕГДА строки, и та же строгость отвергла бы даже `?confirm=true` — то есть документированный
    вызов. Там принимается обычный набор литералов (`true/1/yes/on`), и это описано в контракте §0.
    """
    await seed_versions(session, 2, GRAIN_SUMMARY, rows_each=4)
    snapshot = await registry_snapshot(session)

    response = await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={"confirm": value}
    )

    assert response.status_code == 422, f"{value!r} принято как подтверждение: {response.text}"
    assert await registry_snapshot(session) == snapshot


async def test_retention_report_carries_mass_fine_checksum_in_items(
    planning_client, auth_headers, session
) -> None:
    """F8.4/T034: `POST /capture/retention` отдаёт `checksums.mass_fine_g` у каждой позиции —
    без правки `routers.capture._item_to_jsonable` поле молча отсутствовало бы в ответе."""
    from decimal import Decimal

    await seed_versions(
        session, 62, GRAIN_SUMMARY, rows_each=4, mass_fine_g_each=Decimal("0.750")
    )

    report = await _run(planning_client, auth_headers, confirm=True)

    assert report["items"], "фикстура обязана порождать хотя бы одну очищенную версию"
    for item in report["items"]:
        assert item["checksums"]["mass_fine_g"] == "3.000"  # 4 * 0.750

# --- зерно balances: третий пер-гранулярный лимит (F17) ------------------------------------


async def test_balances_limit_is_counted_independently(
    planning_client, auth_headers, session
) -> None:
    """SC-007: дефолтный лимит balances = 6 (конфиг, факт 346 516 строк); переполнение
    balances НЕ трогает другие гранулярности — изоляция по построению, третья пара."""
    daily = await seed_versions(session, 3, GRAIN_SUMMARY, rows_each=4)
    balances = await seed_versions(
        session, 8, GRAIN_BALANCES, rows_each=5, first_as_of=datetime(2026, 3, 1, 3, 0)
    )
    daily_rows_before = {
        cid: count for cid, count in (await _rows_by_version(session)).items() if cid in daily
    }

    report = await _run(planning_client, auth_headers, confirm=True)

    assert report["limits"] == {"summary": 60, "detail": 6, "balances": 6, "sales": 4}
    assert {item["grain"] for item in report["items"]} == {GRAIN_BALANCES}
    assert report["versions_purged"] == 2  # 8 версий − лимит 6
    rows_after = await _rows_by_version(session)
    assert {cid: rows_after[cid] for cid in daily} == daily_rows_before
    kept = [cid for cid in balances if rows_after.get(cid)]
    assert len(kept) == 6, "свежие 6 версий balances остаются со строками"


async def test_balances_limit_override_in_request(
    planning_client, auth_headers, session
) -> None:
    """Лимит balances перекрывается телом запроса; применённое значение — в отчёте."""
    await seed_versions(
        session, 8, GRAIN_BALANCES, rows_each=5, first_as_of=datetime(2026, 3, 1, 3, 0)
    )

    report = await _run(planning_client, auth_headers, confirm=True, balances_limit=7)

    assert report["limits"]["balances"] == 7
    assert report["versions_purged"] == 1


async def test_balances_limit_below_one_is_rejected(
    planning_client, auth_headers, session
) -> None:
    """Правило, оставляющее ноль версий, ретенцией не является — тот же отказ, что у
    существующих лимитов."""
    await seed_versions(session, 2, GRAIN_BALANCES, rows_each=3)

    response = await planning_client.post(
        RETENTION_URL, headers=auth_headers, json={"balances_limit": 0}
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "purge_params_invalid"


async def test_balances_deep_history_survives_when_within_limit(
    planning_client, auth_headers, session
) -> None:
    """6 версий balances при лимите 6 — прогон ничего не удаляет (идемпотентность покоя)."""
    await seed_versions(
        session, 6, GRAIN_BALANCES, rows_each=5, first_as_of=datetime(2026, 3, 1, 3, 0)
    )
    rows_before = await _rows_by_version(session)

    report = await _run(planning_client, auth_headers, confirm=True)

    assert report["versions_purged"] == 0
    assert report["items"] == []
    assert await _rows_by_version(session) == rows_before
