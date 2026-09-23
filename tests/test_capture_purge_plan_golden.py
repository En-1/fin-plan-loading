"""Golden-master плана удаления (F8.2).

Конституция требует прикрывать `[Δ]`-изменения write-пути эталоном на write-payload.
Удаление — это запись, и «payload» здесь — **план**: какие версии будут затронуты, что с
каждой предполагается сделать и сколько строк это стоит.

Предмет эталона — ЧИСТАЯ `plan_for_grain`: правило лимитов, дочистки, пиннинга и уже
очищенных версий, выраженное без БД. Это самая опасная логика фичи, и она обязана быть
доказуемой без базы: тест на БД показал бы, что «удалилось три версии», но не то, ПОЧЕМУ
именно эти три.

Состояние подобрано так, чтобы одним снимком закрыть все ветки правила: за лимитом и в
пределах, закреплённая, уже очищенная, в состоянии очистки внутри лимита (дочистка), и
закреплённая одновременно с очищаемой.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.capture.models import (
    GRAIN_SUMMARY,
    STATUS_ACCEPTED,
    STATUS_PURGED,
    STATUS_PURGING,
    CaptureVersionSnapshot,
)
from app.capture.retention import plan_for_grain

GOLDEN = Path(__file__).parent / "golden" / "capture_purge_plan.json"

BASE = datetime(2026, 6, 1, 9, 0, 0)


def _version(
    capture_id: int,
    *,
    day: int,
    status: str = STATUS_ACCEPTED,
    rows_present: int = 10,
    pinned_refs: tuple[int, ...] = (),
    rows_purged_at: datetime | None = None,
) -> CaptureVersionSnapshot:
    return CaptureVersionSnapshot(
        capture_id=capture_id,
        as_of=BASE + timedelta(days=day),
        grain=GRAIN_SUMMARY,
        fingerprint=f"{capture_id:064x}",
        row_count=10,
        checksum_qty_pcs=Decimal("10.000"),
        checksum_mass_g=Decimal("25.500"),
        checksum_mass_fine_g=None,
        status=status,
        rows_purged_at=rows_purged_at,
        rows_present=rows_present,
        pinned_refs=pinned_refs,
    )


#: Версии ОТ СВЕЖЕЙ К СТАРЫМ — в том порядке, в каком их отдаёт читающий запрос.
#:
#: Лимит считается по версиям со строками НА МЕСТЕ (`accepted`), поэтому 89 и 84 слот не
#: занимают. Слоты при лимите 3 достаются 90, 88 и 87 — они сохраняются.
STATE = (
    _version(90, day=9),                                         # 1-й слот
    _version(89, day=8, status=STATUS_PURGING, rows_present=4),   # дочистка; слот НЕ занимает
    _version(88, day=7, pinned_refs=(41,)),                       # 2-й слот, закреплена
    _version(87, day=6),                                          # 3-й слот — граница
    _version(86, day=5),                                          # за лимитом → очистить
    _version(85, day=4, pinned_refs=(58, 77)),                    # за лимитом, но закреплена
    _version(
        84, day=3, status=STATUS_PURGED, rows_present=0, rows_purged_at=BASE
    ),                                                            # уже очищена → не кандидат
    _version(83, day=2, status=STATUS_PURGING, rows_present=7),    # дочистка ЗА лимитом
    _version(82, day=1, pinned_refs=(91,)),                        # за лимитом, закреплена
    # Дочистка + закреплённость одновременно — ЕДИНСТВЕННОЕ исключение из защиты
    # закреплённой версии (FR-006a). Без этой строки эталон не фиксировал бы самое спорное
    # место правила; добавлена по находке гейта `/speckit-verify`.
    _version(81, day=0, status=STATUS_PURGING, rows_present=2, pinned_refs=(64,)),
)

LIMIT = 3


def _plan_to_jsonable(candidates) -> list[dict]:
    """Каноническое представление плана. Порядок сохраняется: он же порядок обработки."""
    return [
        {
            "capture_id": item.capture_id,
            "as_of": item.version.as_of.isoformat(),
            "grain": item.version.grain,
            "fingerprint": item.version.fingerprint,
            "row_count": item.version.row_count,
            "checksums": {
                "qty_pcs": str(item.version.checksum_qty_pcs),
                "mass_g": str(item.version.checksum_mass_g),
            },
            "status_before": item.version.status,
            "rows_planned": item.rows_planned,
            "skip_reason": item.skip_reason,
            "pinned_refs": list(item.version.pinned_refs),
            "resumed": item.resumed,
        }
        for item in candidates
    ]


def test_plan_matches_the_golden_master() -> None:
    """Эталон плана. Расхождение означает изменение ПРАВИЛА удаления — оно требует решения.

    Правило опубликовано в контракте, поэтому его молчаливое изменение — это ломающее
    изменение контракта, а не рефакторинг.
    """
    produced = _plan_to_jsonable(plan_for_grain(STATE, LIMIT))
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert produced == expected


def test_golden_state_covers_every_branch_of_the_rule() -> None:
    """Эталон бесполезен, если состояние не задевает все ветки. Фиксируем покрытие.

    Без этой проверки эталон мог бы «зафиксировать» правило, ни разу не показав, например,
    что закреплённая версия за лимитом пропускается, — и остаться зелёным после поломки.
    """
    plan = plan_for_grain(STATE, LIMIT)
    by_id = {item.capture_id: item for item in plan}

    # Дочистка: обе версии в `purging`, независимо от того, где они относительно лимита.
    assert by_id[89].resumed and by_id[89].rows_planned == 4, "дочистка ВНУТРИ лимита"
    assert by_id[83].resumed and by_id[83].rows_planned == 7, "дочистка ЗА лимитом"
    # Истёкшая незакреплённая — к очистке.
    assert 86 in by_id and by_id[86].skip_reason is None and not by_id[86].resumed
    # Истёкшие закреплённые — в плане, но с причиной пропуска.
    assert by_id[85].skip_reason == "pinned" and by_id[85].version.pinned_refs == (58, 77)
    assert by_id[82].skip_reason == "pinned"
    # В пределах лимита — не в плане вовсе, включая закреплённую.
    assert 90 not in by_id and 88 not in by_id
    # 87 сохранена, и это не случайность: слот лимита занимают только версии со строками
    # на месте, поэтому очищаемая 89 его не съедает. Считай мы её за занятый слот — 87
    # была бы очищена, то есть прерванный прогон стоил бы ЛИШНЕЙ живой версии.
    assert 87 not in by_id, "лимит считается по версиям со строками на месте"
    # Уже очищенная — не кандидат: удалять нечего.
    assert 84 not in by_id

    # Дочистка сильнее пиннинга — единственное исключение (FR-006a): часть строк уже
    # удалена, полным свидетельством входов версия быть перестала, и вернуть её нечем.
    assert by_id[81].resumed and by_id[81].skip_reason is None
    assert by_id[81].version.pinned_refs == (64,), "но ссылки сохранены — они идут в журнал"

    # Порядок: сначала дочистка, потом истёкшие. Прерванное доводится до конца первым.
    assert [item.capture_id for item in plan][:3] == [89, 83, 81]


def test_limit_larger_than_history_yields_only_resumptions() -> None:
    """Щедрый лимит не отменяет дочистки: решение об удалении уже принято и зафиксировано."""
    plan = plan_for_grain(STATE, 999)
    assert [item.capture_id for item in plan] == [89, 83, 81]
    assert all(item.resumed for item in plan)
