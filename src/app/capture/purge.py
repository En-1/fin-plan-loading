"""Исполнение удаления в регистре выборки — единственный путь, которым строки исчезают.

Модуль знает про SQLAlchemy, но НЕ про FastAPI. Отбор кандидатов здесь НЕ выполняется: его
делает `app.capture.retention`, и оба режима — сухой и реальный — получают один и тот же
план (FR-017).

Гарантии, которые держит этот модуль:

  - **неполный набор строк не наблюдаем НИКОГДА.** Версия помечается `purging` ДО удаления
    первой порции, а чтение строк версии в этом состоянии возвращает пусто
    (`app.capture.queries`). Наблюдаемых состояний ровно три: строки на месте → пусто →
    (для явного удаления) версии нет;
  - **аудит существует ДО разрушения.** Характеристики версии пишутся в журнал в той же
    транзакции, что и перевод в `purging`, — смерть процесса на середине не должна оставить
    разрушенную версию без свидетельства о том, что в ней было;
  - **закреплённая версия не удаляется.** Проверка — в плане; здесь пропущенные кандидаты
    только протоколируются;
  - **сухой прогон не меняет ни строк, ни состояний, ни признаков.** Запись в журнал он
    создаёт — с `mode = dry`, чтобы факт «перед удалением смотрели предпросмотр» тоже был
    доказуем;
  - **число удалённых строк — фактическое.** При прерывании журнал показывает, сколько
    успели, а не сколько собирались.

**Отступление от принципа III, зафиксированное в plan.md → Complexity Tracking №1.**
Удаление строк идёт порциями с фиксацией каждой, а не одной транзакцией. Причина: удаление
~150 тыс. строк одной транзакцией на MS SQL поднимает эскалацию блокировок до уровня
таблицы `capture_row` (порог ~5000 блокировок на объект) и раздувает журнал транзакций
общей платформенной БД. Смысл, который принцип III защищает — «потребитель не видит
промежуточного состояния», — сохранён полностью, но обеспечен состоянием `purging`, а не
границей транзакции.
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.capture.models import (
    ACTION_CANDIDATE,
    ACTION_ROWS_PURGED,
    ACTION_SKIPPED,
    ACTION_VERSION_DELETED,
    MODE_DRY,
    MODE_REAL,
    OPERATION_DELETE_VERSION,
    PIN_SOURCE_LABELS,
    STATUS_PURGED,
    STATUS_PURGING,
    CapturePinnedError,
    PurgeCandidate,
    PurgeItemResult,
    PurgeOutcome,
    PurgePlan,
)
from db.models import CaptureBatch, CapturePurgeItem, CapturePurgeRun, CaptureRow, db_now

log = logging.getLogger("fin_plan.capture.purge")


async def delete_rows_in_chunks(
    session: AsyncSession, capture_id: int, *, chunk_rows: int
) -> int:
    """Удалить строки версии ПОРЦИЯМИ по диапазону кластерного ключа. Вернуть сколько удалено.

    Каждая порция фиксируется отдельно: транзакция на 150 тыс. удалений неприемлема (см.
    докстринг модуля).

    **Почему диапазоном `row_no`, а не `TOP`/`LIMIT`/`IN`** — три отвергнутых способа, и
    каждый отвергнут по своей причине:

      - `DELETE TOP (n)` — синтаксис только MS SQL, на SQLite тест бы не прошёл вовсе;
      - `DELETE … LIMIT n` — в SQLite доступно лишь при сборке с
        `SQLITE_ENABLE_UPDATE_DELETE_LIMIT`, которой в штатном `sqlite3` CPython нет;
      - `WHERE row_no IN (…n значений)` — при n = 5000 упирается в предел 2100 параметров
        MS SQL. Это та же грабля, что держит вставку на 110 строках за запрос
        (`floor(2099/19)`, см. «Грабли» в `CLAUDE.md`).

    Диапазон свободен от всех трёх: обычный `DELETE … WHERE`, три параметра на запрос
    независимо от размера порции, и при кластерном PK `(capture_id, row_no)` это отрезок
    физического порядка, то есть диапазонный поиск, а не скан.

    **Завершаемость** гарантирует граница, вычисленная ОДИН раз до цикла, а не наблюдение
    «строк больше нет»: последнее сделало бы число итераций зависящим от состояния данных.
    Корректность не опирается ни на непрерывность `row_no`, ни на то, что нумерация
    начинается с единицы: обе границы берутся ИЗ ДАННЫХ. При разрывах порция окажется
    меньше заявленной, но число запросов останется `ceil((bound − start + 1) / chunk_rows)`.

    Нижняя граница читается, а не берётся нулём: приёмный путь нумерует строки с 1
    (`csv_reader`), но в схеме этого не закреплено ни `CHECK`, ни чем-либо ещё, а от
    предположения зависела бы ПОЛНОТА — при `row_no = 0` цикл не выполнился бы ни разу, и
    строка осталась бы в регистре навсегда, скрытая от чтения, при выставленном
    `rows_purged_at`. То есть молча нарушился бы инвариант «признак выставлен ⇒ строк нет».
    Замечание ревью перед MR.
    """
    bounds = (
        await session.execute(
            select(func.min(CaptureRow.row_no), func.max(CaptureRow.row_no)).where(
                CaptureRow.capture_id == capture_id
            )
        )
    ).one()
    start, bound = bounds
    if bound is None:
        return 0

    deleted = 0
    upper = start - 1
    while upper < bound:
        upper = min(upper + chunk_rows, bound)
        result = await session.execute(
            delete(CaptureRow).where(
                CaptureRow.capture_id == capture_id, CaptureRow.row_no <= upper
            )
        )
        await session.commit()
        deleted += result.rowcount or 0
    return deleted


async def _open_run(
    session: AsyncSession, plan: PurgePlan, *, mode: str, requested_by: str
) -> CapturePurgeRun:
    """Открыть запись прогона. Создаётся ДО работы — чтобы прерывание было опознаваемо."""
    run = CapturePurgeRun(
        operation=plan.operation,
        mode=mode,
        requested_by=requested_by,
        summary_limit=plan.summary_limit,
        detail_limit=plan.detail_limit,
        balances_limit=plan.balances_limit,
        sales_limit=plan.sales_limit,
        chunk_rows=plan.chunk_rows,
    )
    session.add(run)
    await session.flush()
    await session.refresh(run)
    await session.commit()
    return run


def _item_values(
    run_id: int, candidate: PurgeCandidate, *, action: str, rows_deleted: int
) -> dict:
    """Позиция журнала, включая СОХРАНЁННЫЕ характеристики версии.

    Для явно удалённой версии это единственный оставшийся след того, что она существовала,
    поэтому характеристики копируются целиком, а не ссылкой.

    `pinned_refs` пишется ВСЕГДА, когда ссылки есть, а не только при пропуске. Причина —
    единственный случай, когда закреплённая версия всё же теряет строки: дочистка после
    прерванного прогона (см. `retention.plan_for_grain`, пункт 1). Такое удаление обязано
    быть видно в журнале, иначе оператор не узнает, что доказательная база записанного
    плана пострадала.
    """
    version = candidate.version
    return {
        "run_id": run_id,
        "capture_id": version.capture_id,
        "action": action,
        "skip_reason": candidate.skip_reason,
        "pinned_refs": len(version.pinned_refs) or None,
        "rows_planned": candidate.rows_planned,
        "rows_deleted": rows_deleted,
        "as_of": version.as_of,
        "grain": version.grain,
        "fingerprint": version.fingerprint,
        "row_count": version.row_count,
        "checksum_qty_pcs": version.checksum_qty_pcs,
        "checksum_mass_g": version.checksum_mass_g,
        "checksum_mass_fine_g": version.checksum_mass_fine_g,
    }


async def _record_item(
    session: AsyncSession,
    run_id: int,
    candidate: PurgeCandidate,
    *,
    action: str,
    rows_deleted: int,
) -> None:
    session.add(
        CapturePurgeItem(
            **_item_values(run_id, candidate, action=action, rows_deleted=rows_deleted)
        )
    )


async def _begin_version(
    session: AsyncSession, run_id: int, candidate: PurgeCandidate, *, action: str
) -> None:
    """Транзакция 1 обработки версии: пометить `purging` И записать позицию журнала.

    Обе операции в ОДНОЙ транзакции и именно в этом порядке относительно удаления: если
    процесс умрёт на первой же порции, в журнале уже будет сказано, какая версия
    разрушается и что в ней было. Обратный порядок оставил бы разрушенную версию без
    свидетельства — то есть нарушил бы принцип III в самом чувствительном месте.

    `rows_deleted` в позиции пока 0 и уточняется по факту (FR-036).
    """
    await session.execute(
        update(CaptureBatch)
        .where(CaptureBatch.capture_id == candidate.capture_id)
        .values(status=STATUS_PURGING)
    )
    await _record_item(session, run_id, candidate, action=action, rows_deleted=0)
    await session.commit()


async def _finish_rows_purged(
    session: AsyncSession, run_id: int, candidate: PurgeCandidate, rows_deleted: int
) -> None:
    """Последняя транзакция ретенции: `purged` + момент очистки + фактическое число строк."""
    await session.execute(
        update(CaptureBatch)
        .where(CaptureBatch.capture_id == candidate.capture_id)
        .values(status=STATUS_PURGED, rows_purged_at=db_now())
    )
    await session.execute(
        update(CapturePurgeItem)
        .where(
            CapturePurgeItem.run_id == run_id,
            CapturePurgeItem.capture_id == candidate.capture_id,
        )
        .values(rows_deleted=rows_deleted)
    )
    await session.commit()


async def _finish_version_deleted(
    session: AsyncSession, run_id: int, candidate: PurgeCandidate, rows_deleted: int
) -> None:
    """Последняя транзакция явного удаления: запись версии исчезает.

    Позиция журнала при этом остаётся — на `capture_id` в ней нет внешнего ключа именно
    поэтому (см. `db.models.CapturePurgeItem`).
    """
    await session.execute(
        update(CapturePurgeItem)
        .where(
            CapturePurgeItem.run_id == run_id,
            CapturePurgeItem.capture_id == candidate.capture_id,
        )
        .values(rows_deleted=rows_deleted)
    )
    await session.execute(
        delete(CaptureBatch).where(CaptureBatch.capture_id == candidate.capture_id)
    )
    await session.commit()


async def _close_run(
    session: AsyncSession, run: CapturePurgeRun, items: tuple[PurgeItemResult, ...]
) -> datetime:
    """Финализировать прогон. Незакрытый `finished_at` — признак прерывания."""
    # Только состоявшиеся действия: у сухого прогона позиции несут `candidate`, и записать
    # их как «очищено» значило бы соврать в журнале удалений.
    purged = sum(
        1 for item in items if item.action in (ACTION_ROWS_PURGED, ACTION_VERSION_DELETED)
    )
    skipped = sum(1 for item in items if item.action == ACTION_SKIPPED)
    rows = sum(item.rows_deleted for item in items)
    await session.execute(
        update(CapturePurgeRun)
        .where(CapturePurgeRun.run_id == run.run_id)
        .values(
            finished_at=db_now(),
            versions_purged=purged,
            versions_skipped=skipped,
            rows_deleted=rows,
        )
    )
    await session.commit()
    finished_at = await session.scalar(
        select(CapturePurgeRun.finished_at).where(CapturePurgeRun.run_id == run.run_id)
    )
    return finished_at


async def execute_plan(
    session: AsyncSession, plan: PurgePlan, *, confirm: bool, requested_by: str
) -> PurgeOutcome:
    """Исполнить план. Без `confirm` — сухой прогон: ничего не удаляется.

    Дефолт направлен в безопасную сторону не здесь, а на входе (`confirm` по умолчанию
    ложь): забытый параметр обязан давать предпросмотр, а не удаление.

    Raises:
        CapturePinnedError: явное удаление закреплённой версии. Отказ происходит ДО любых
            изменений — ни одна строка не удаляется.
    """
    if plan.operation == OPERATION_DELETE_VERSION and plan.skipped:
        # Единственный кандидат явного удаления оказался закреплённым. Отказываем сразу и
        # НЕ открываем прогон: журнал фиксирует прогоны, а этот не состоялся.
        candidate = plan.skipped[0]
        refs = ", ".join(
            f"{PIN_SOURCE_LABELS[ref.source]} №{ref.id}"
            for ref in candidate.version.pinned_refs
        )
        raise CapturePinnedError(
            f"Версия {candidate.capture_id} закреплена: на неё ссылаются загрузки плана"
            f" и/или версии регистра входов ({refs})",
            capture_id=candidate.capture_id,
            pinned_refs=candidate.version.pinned_refs,
        )

    mode = MODE_REAL if confirm else MODE_DRY
    run = await _open_run(session, plan, mode=mode, requested_by=requested_by)

    results: list[PurgeItemResult] = []
    for candidate in plan.candidates:
        results.append(await _process(session, run.run_id, plan, candidate, mode=mode))

    finished_at = await _close_run(session, run, tuple(results))
    outcome = PurgeOutcome(
        run_id=run.run_id,
        operation=plan.operation,
        mode=mode,
        chunk_rows=plan.chunk_rows,
        started_at=run.started_at,
        finished_at=finished_at,
        items=tuple(results),
        summary_limit=plan.summary_limit,
        detail_limit=plan.detail_limit,
        balances_limit=plan.balances_limit,
        sales_limit=plan.sales_limit,
    )
    log.info(
        "Прогон удаления %s: операция=%s, режим=%s, версий=%s, пропущено=%s, строк=%s",
        outcome.run_id,
        outcome.operation,
        outcome.mode,
        outcome.versions_purged,
        outcome.versions_skipped,
        outcome.rows_deleted,
    )
    return outcome


async def _process(
    session: AsyncSession,
    run_id: int,
    plan: PurgePlan,
    candidate: PurgeCandidate,
    *,
    mode: str,
) -> PurgeItemResult:
    """Обработать одну версию: пропуск, сухой прогон либо реальное удаление."""
    if candidate.skipped:
        # Закреплённая версия: только протокол. Она в журнале для того, чтобы «удерживает
        # историю» было проверяемым утверждением, а не догадкой оператора.
        await _record_item(session, run_id, candidate, action=ACTION_SKIPPED, rows_deleted=0)
        await session.commit()
        return PurgeItemResult(candidate=candidate, action=ACTION_SKIPPED, rows_deleted=0)

    if mode == MODE_DRY:
        await _record_item(
            session, run_id, candidate, action=ACTION_CANDIDATE, rows_deleted=0
        )
        await session.commit()
        return PurgeItemResult(candidate=candidate, action=ACTION_CANDIDATE, rows_deleted=0)

    final_action = (
        ACTION_VERSION_DELETED
        if plan.operation == OPERATION_DELETE_VERSION
        else ACTION_ROWS_PURGED
    )
    await _begin_version(session, run_id, candidate, action=final_action)
    rows_deleted = await delete_rows_in_chunks(
        session, candidate.capture_id, chunk_rows=plan.chunk_rows
    )
    if final_action == ACTION_VERSION_DELETED:
        await _finish_version_deleted(session, run_id, candidate, rows_deleted)
    else:
        await _finish_rows_purged(session, run_id, candidate, rows_deleted)
    return PurgeItemResult(
        candidate=candidate, action=final_action, rows_deleted=rows_deleted
    )
