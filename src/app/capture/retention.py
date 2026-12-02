"""Отбор кандидатов на удаление — правило ретенции регистра выборки (F8.2).

Модуль знает про SQLAlchemy, но НЕ про FastAPI. **Ничего не удаляет**: он только решает,
что подлежит удалению. Исполнением занимается `app.capture.purge`.

Разделение отбора и исполнения — несущая конструкция, а не аккуратность:

  - **сухой и реальный прогон обязаны отбирать одно и то же** (FR-017). Держа отбор
    отдельной функцией, которую вызывают оба, расхождение «предпросмотр показал одно,
    удалило другое» становится невозможным ПО ПОСТРОЕНИЮ, а не проверяется тестом;
  - **само правило лимитов — самая опасная логика фичи**, и она вынесена в ЧИСТУЮ
    `plan_for_grain`: доказуема без БД и закрыта golden-master (конституция требует
    эталон на `[Δ]`-путь записи, а удаление — это запись).

Раздельность лимитов (FR-002) обеспечена структурно: `plan_for_grain` получает версии
ОДНОЙ гранулярности и ОДИН лимит, а читающий запрос фильтрует по гранулярности. Смешать
две гранулярности здесь физически нечем — в отличие от одного запроса с
`ROW_NUMBER() OVER (PARTITION BY grain …)`, где независимость держалась бы правильностью
выражения. Ровно этой ошибки — «60 суточных съели историю недельных» — и опасается §9
контракта владельца.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.capture.models import (
    GRAIN_BALANCES,
    GRAIN_DETAIL,
    GRAIN_SALES,
    GRAIN_SUMMARY,
    OPERATION_DELETE_VERSION,
    OPERATION_RETENTION,
    PIN_SOURCE_DECLARED_INPUT,
    PIN_SOURCE_LOAD_BATCH,
    SKIP_REASON_PINNED,
    STATUS_ACCEPTED,
    STATUS_PURGING,
    CaptureVersionSnapshot,
    PinnedRef,
    PurgeCandidate,
    PurgePlan,
    validate_purge_params,
)
from db.models import CaptureBatch, CaptureRow, DeclaredInputRow, LoadBatch

log = logging.getLogger("fin_plan.capture.retention")


def plan_for_grain(
    versions: Sequence[CaptureVersionSnapshot], limit: int
) -> tuple[PurgeCandidate, ...]:
    """ЧИСТОЕ правило ретенции для ОДНОЙ гранулярности. Предмет golden-master.

    Args:
        versions: версии одной гранулярности, **от самой свежей к более старым** по
            моменту захвата.
        limit: сколько последних версий хранится.

    Returns:
        Кандидаты в порядке обработки: сначала дочистка, затем истёкшие.

    Правило целиком:

    1. **Дочистка.** Версия в состоянии `purging` берётся в работу НЕЗАВИСИМО от лимита и
       **независимо от закреплённости** — это единственное исключение из правила «на
       закреплённую версию не покушаемся», и оно записано в опубликованном контракте
       (`capture-retention-rule.md` §1.3).

       Обоснование, потому что исключение выглядит опасным. Версия попадает в `purging`
       только после проверки пиннинга, поэтому в норме конфликта нет; достижим он лишь
       узкой гонкой: план построен по версии, пока она была цела, а ссылка записана уже
       после начала очистки. В этой точке часть строк **уже удалена**, и выбор такой:

         - остановить дочистку — версия навсегда остаётся в `purging`, её чтение всё равно
           отдаёт пусто (`queries.rows_are_hidden`), то есть план всё равно без читаемых
           свидетельств, но вдобавок мёртвые строки лежат вечно и каждый следующий прогон
           упирается в ту же версию;
         - дочистить — тот же результат для плана, но состояние чистое, а метаданные,
           контрольные суммы и позиция журнала остаются.

       «Сохранить» версию нечем ни в одном из вариантов: удалённые строки не
       восстанавливаются. Поэтому дочистка доводится до конца, а факт — что пострадала
       закреплённая версия — пишется в журнал числом ссылок (`purge._item_values`).
    2. **Лимит считается по версиям, у которых строки НА МЕСТЕ** (`accepted`). «Хранится 60
       версий» значит 60 версий, которые можно прочитать, а не 60 записей в журнале.
       Очищенные и очищаемые слот не занимают.

       Почему это не педантизм: в установившемся режиме обе трактовки дают один и тот же
       результат — очищенные версии всегда самые старые и потому и так стоят за лимитом.
       Различие проявляется в одном случае, и он практический: прогон прервался, оператор
       поднимает лимит, чтобы остановить удаление. Считай мы очищаемую версию внутри окна
       за занятый слот — она вытолкнула бы за лимит ЛИШНЮЮ живую версию, то есть удалилось
       бы больше, чем оператор попросил. Для необратимой операции ошибка обязана быть в
       другую сторону.
    3. **Истёкшие.** Всё, что среди `accepted`-версий стоит дальше `limit`-й позиции.
       Свежесть — по моменту захвата `as_of`, а не по времени загрузки: версия,
       опубликованная задним числом, — старая версия, и лимит она занимает как старая
       (FR-004).
    4. **Уже очищенные** (`purged`) кандидатами не становятся: удалять нечего. Отсюда
       идемпотентность прогона по результату (FR-008).
    5. **Закреплённые** попадают в план с причиной пропуска, а НЕ выбрасываются молча:
       оператор должен видеть, что удерживает историю (FR-007).
    """
    resumed = tuple(
        PurgeCandidate(version=v, rows_planned=v.rows_present, resumed=True)
        for v in versions
        if v.status == STATUS_PURGING
    )
    # Слот лимита занимают только версии со строками на месте (см. пункт 2).
    with_rows = [v for v in versions if v.status == STATUS_ACCEPTED]
    expired = tuple(
        PurgeCandidate(
            version=version,
            rows_planned=version.rows_present,
            skip_reason=SKIP_REASON_PINNED if version.pinned else None,
        )
        for version in with_rows[limit:]
    )
    return resumed + expired


async def load_version_snapshots(
    session: AsyncSession, grain: str
) -> tuple[CaptureVersionSnapshot, ...]:
    """Версии одной гранулярности от свежей к старым, с числом строк и закреплённостью.

    Читается ОГРАНИЧЕННЫЙ набор колонок, а не сущность `CaptureBatch` целиком: у версии
    есть `source_diagnostics` — документ `NVARCHAR(max)`, и тянуть его для каждой из сотен
    версий только чтобы посчитать лимит, значит гонять мегабайты впустую.

    Порядок полный — `(as_of, capture_id)` по убыванию: двух версий на один момент в
    рамках гранулярности не бывает (`uq_capture_batch_as_of_grain`), но порядок не должен
    зависеть от плана запроса, а от него зависит, какая версия окажется за лимитом.

    Фильтр по гранулярности — здесь; ниже по стеку её сменить нечем (FR-002).
    """
    # Агрегат ОГРАНИЧЕН нужной гранулярностью соединением с версиями. Без этого условия
    # (`grain` наложен только на внешний запрос, внутрь агрегата он не проходит) подсчёт
    # шёл бы полным проходом `capture_row` — в установившемся режиме это 1,8–2,5 млн строк,
    # ДВАЖДЫ за прогон и на каждом прогоне, включая сухой и включая тот, которому нечего
    # удалять. Замечание ревью перед MR.
    rows_present = (
        select(CaptureRow.capture_id, func.count().label("rows_present"))
        .join(CaptureBatch, CaptureBatch.capture_id == CaptureRow.capture_id)
        .where(CaptureBatch.grain == grain)
        .group_by(CaptureRow.capture_id)
        .subquery()
    )
    result = await session.execute(
        select(
            CaptureBatch.capture_id,
            CaptureBatch.as_of,
            CaptureBatch.grain,
            CaptureBatch.fingerprint,
            CaptureBatch.row_count,
            CaptureBatch.checksum_qty_pcs,
            CaptureBatch.checksum_mass_g,
            CaptureBatch.checksum_mass_fine_g,
            CaptureBatch.status,
            CaptureBatch.rows_purged_at,
            func.coalesce(rows_present.c.rows_present, 0),
        )
        .outerjoin(rows_present, rows_present.c.capture_id == CaptureBatch.capture_id)
        .where(CaptureBatch.grain == grain)
        .order_by(CaptureBatch.as_of.desc(), CaptureBatch.capture_id.desc())
    )
    versions = [
        CaptureVersionSnapshot(
            capture_id=row[0],
            as_of=row[1],
            grain=row[2],
            fingerprint=row[3],
            row_count=row[4],
            checksum_qty_pcs=row[5],
            checksum_mass_g=row[6],
            checksum_mass_fine_g=row[7],
            status=row[8],
            rows_purged_at=row[9],
            rows_present=int(row[10]),
        )
        for row in result
    ]
    return await _with_pinning(session, versions)


async def pinned_references(
    session: AsyncSession, capture_ids: Sequence[int]
) -> dict[int, tuple[PinnedRef, ...]]:
    """Какие ссылки держат каждую версию. Пусто = версия не закреплена.

    Закреплённость — ПРОИЗВОДНОЕ свойство, а не хранимый флаг: флаг можно забыть
    поставить или снять, а ссылка отражает действительное положение дел.

    Два источника, и оба проверяются, потому что FK ни один из них защиты НЕ даёт:

    1. **Загрузки плана** (`load_batch`): `fk_load_batch_capture` запрещает удалить
       ЗАПИСЬ версии, на которую ссылается загрузка, но **не запрещает удалить её
       строки** — ссылка идёт на версию, а не на строки. То есть при ретенции, которая
       удаляет именно строки, проверка здесь — ЕДИНСТВЕННАЯ защита; FK в этом пути не
       срабатывает вовсе. Для явного удаления версии он остаётся второй линией.
    2. **Строки регистра объявленных входов** (`declared_input_row`, Р-6/Ш6.2): слепок,
       на котором согласовывалась правка, ретенция удалять не вправе — иначе
       согласованная корректировка старше недели теряла бы основание, на котором
       согласована (мотив Р-6 дословно). Закрепитель — `declared_input_batch.id`,
       идентификатор версии правки. Пиннится ЛЮБАЯ строка, без фильтра
       «действующая»: строки регистра не удаляются никогда, каждая несёт ссылку Р-3,
       и фильтр «только current» оставил бы историю корректировок без слепков-оснований
       (решение владельца, договорённость Ш6.2 №2).

    Возвращаются ссылки С ИСТОЧНИКОМ (`PinnedRef`), а не только признак: они нужны и в
    отказе `409`, и в журнале — «удерживают» должно быть проверяемым утверждением, а не
    словом. Источник введён окном 024 (бэклог 021): числовое совпадение id загрузки
    плана и id партии входов без источника давало дубль значения и завышало `len()` в
    HTTP-отчёте; пара `(source, id)` различает закрепители.

    **Исход загрузки не проверяется** (источник 1): закреплённой версию делает ЛЮБАЯ
    ссылка, включая загрузку с неуспешным `status`. Это не упущение — `load_batch.status`
    документирован как аудит исхода, а не флаг активной версии, и «текущая версия» в
    выходном контуре считается через `max(loaded_at)` без оглядки на него. Ввести здесь
    своё понятие «действующей загрузки» значило бы завести ВТОРОЕ определение
    актуальности рядом с существующим. Следствие (неуспешная загрузка удерживает строки
    бессрочно, и снять удержание нечем) зафиксировано в контракте правила §1.3 как
    известное ограничение с точкой снятия на этапе 3 владельца.
    """
    if not capture_ids:
        return {}
    references: dict[int, list[PinnedRef]] = {}
    result = await session.execute(
        select(LoadBatch.capture_id, LoadBatch.id)
        .where(LoadBatch.capture_id.in_(capture_ids))
        .order_by(LoadBatch.id)
    )
    for capture_id, load_batch_id in result:
        references.setdefault(capture_id, []).append(
            PinnedRef(source=PIN_SOURCE_LOAD_BATCH, id=load_batch_id)
        )
    # DISTINCT: строк в партии правки может быть много, закрепитель для ретенции один —
    # версия правки (`declared_input_batch.id`), и повторять её в кортеже незачем.
    declared = await session.execute(
        select(DeclaredInputRow.capture_id, DeclaredInputRow.batch_id)
        .where(DeclaredInputRow.capture_id.in_(capture_ids))
        .distinct()
        .order_by(DeclaredInputRow.batch_id)
    )
    for capture_id, batch_id in declared:
        references.setdefault(capture_id, []).append(
            PinnedRef(source=PIN_SOURCE_DECLARED_INPUT, id=batch_id)
        )
    return {key: tuple(value) for key, value in references.items()}


async def _with_pinning(
    session: AsyncSession, versions: Sequence[CaptureVersionSnapshot]
) -> tuple[CaptureVersionSnapshot, ...]:
    references = await pinned_references(session, [v.capture_id for v in versions])
    if not references:
        return tuple(versions)
    return tuple(
        version
        if version.capture_id not in references
        else CaptureVersionSnapshot(
            capture_id=version.capture_id,
            as_of=version.as_of,
            grain=version.grain,
            fingerprint=version.fingerprint,
            row_count=version.row_count,
            checksum_qty_pcs=version.checksum_qty_pcs,
            checksum_mass_g=version.checksum_mass_g,
            checksum_mass_fine_g=version.checksum_mass_fine_g,
            status=version.status,
            rows_purged_at=version.rows_purged_at,
            rows_present=version.rows_present,
            pinned_refs=references[version.capture_id],
        )
        for version in versions
    )


async def plan_retention(
    session: AsyncSession,
    *,
    summary_limit: int,
    detail_limit: int,
    balances_limit: int,
    sales_limit: int,
    chunk_rows: int,
) -> PurgePlan:
    """План прогона ретенции. Единственная точка отбора — её вызывают оба режима.

    Гранулярности обрабатываются по отдельности и складываются: `plan_for_grain` не
    получает ни второй гранулярности, ни второго лимита, поэтому переполнение одной не
    может затронуть другую (FR-002, SC-002). С F17 гранулярностей три, с F20 — четыре:
    по одной паре `(grain, limit)` на каждую, тем же правилом.

    Raises:
        CaptureRejectedError: лимит или размер порции меньше 1 (HTTP 422).
    """
    validate_purge_params(
        chunk_rows=chunk_rows,
        summary_limit=summary_limit,
        detail_limit=detail_limit,
        balances_limit=balances_limit,
        sales_limit=sales_limit,
    )
    candidates: list[PurgeCandidate] = []
    for grain, limit in (
        (GRAIN_SUMMARY, summary_limit),
        (GRAIN_DETAIL, detail_limit),
        (GRAIN_BALANCES, balances_limit),
        (GRAIN_SALES, sales_limit),
    ):
        versions = await load_version_snapshots(session, grain)
        candidates.extend(plan_for_grain(versions, limit))

    plan = PurgePlan(
        operation=OPERATION_RETENTION,
        candidates=tuple(candidates),
        chunk_rows=chunk_rows,
        summary_limit=summary_limit,
        detail_limit=detail_limit,
        balances_limit=balances_limit,
        sales_limit=sales_limit,
    )
    log.info(
        "План ретенции: к очистке %s версий (%s строк), пропущено %s, лимиты %s/%s/%s/%s",
        len(plan.actionable),
        plan.rows_planned,
        len(plan.skipped),
        summary_limit,
        detail_limit,
        balances_limit,
        sales_limit,
    )
    return plan


async def load_single_version(
    session: AsyncSession, capture_id: int
) -> CaptureVersionSnapshot | None:
    """Снимок одной версии — вход явного удаления. `None`, если версии нет."""
    result = await session.execute(
        select(
            CaptureBatch.capture_id,
            CaptureBatch.as_of,
            CaptureBatch.grain,
            CaptureBatch.fingerprint,
            CaptureBatch.row_count,
            CaptureBatch.checksum_qty_pcs,
            CaptureBatch.checksum_mass_g,
            CaptureBatch.checksum_mass_fine_g,
            CaptureBatch.status,
            CaptureBatch.rows_purged_at,
        ).where(CaptureBatch.capture_id == capture_id)
    )
    row = result.first()
    if row is None:
        return None
    rows_present = await session.scalar(
        select(func.count()).select_from(CaptureRow).where(CaptureRow.capture_id == capture_id)
    )
    snapshot = CaptureVersionSnapshot(
        capture_id=row[0],
        as_of=row[1],
        grain=row[2],
        fingerprint=row[3],
        row_count=row[4],
        checksum_qty_pcs=row[5],
        checksum_mass_g=row[6],
        checksum_mass_fine_g=row[7],
        status=row[8],
        rows_purged_at=row[9],
        rows_present=int(rows_present or 0),
    )
    return (await _with_pinning(session, [snapshot]))[0]


async def plan_version_deletion(
    session: AsyncSession, capture_id: int, *, chunk_rows: int
) -> PurgePlan | None:
    """План удаления ОДНОЙ версии целиком. `None`, если версии не существует.

    Закреплённость проверяет тот же код, что и ретенция (`pinned_references`) — второй
    реализации быть не должно: две реализации одного правила не проверяют друг друга, они
    расходятся.

    Raises:
        CaptureRejectedError: размер порции меньше 1 (HTTP 422).
    """
    validate_purge_params(chunk_rows=chunk_rows)
    version = await load_single_version(session, capture_id)
    if version is None:
        return None
    return PurgePlan(
        operation=OPERATION_DELETE_VERSION,
        candidates=(
            PurgeCandidate(
                version=version,
                rows_planned=version.rows_present,
                skip_reason=SKIP_REASON_PINNED if version.pinned else None,
                resumed=version.status == STATUS_PURGING,
            ),
        ),
        chunk_rows=chunk_rows,
    )
