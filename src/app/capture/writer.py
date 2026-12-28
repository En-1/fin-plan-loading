"""Публикация версии захвата — единственный путь записи в регистр выборки (принцип II).

Модуль знает про SQLAlchemy, но НЕ про FastAPI/HTTP: веб-адаптер — `app/routers/capture.py`.

Гарантии принципа III (NON-NEGOTIABLE):

  - **транзакционность** — версия и все её строки пишутся ОДНОЙ транзакцией; порции нужны
    для памяти, а не для атомарности, поэтому отказ на любой из них откатывает публикацию
    целиком, и в регистре не остаётся ни строки, ни записи версии;
  - **идемпотентность** — серверная, по `(as_of, grain)`. Повтор после таймаута возвращает
    существующую версию и НЕ разбирает тело запроса вовсе;
  - **аудируемость** — автор берётся из токена, время ставит СУБД, число строк и
    контрольные суммы сохраняются;
  - **без тихой перезаписи** — другое содержимое на занятый момент даёт конфликт, а не
    молчаливую замену.

Сборка нагрузки на запись вынесена в ЧИСТУЮ `build_capture_payload` (без БД и без времени) —
именно она закрыта golden-master-тестом, как того требует конституция для `[Δ]`-пути записи.

Ядро — СИНХРОННОЕ: функции модуля работают с `sqlalchemy.orm.Session` над движком
`mssql+pyodbc`, а роутер вызывает их в рабочем потоке (`run_in_threadpool`), поэтому цикл
событий не блокируется. Причина не вкусовая: `fast_executemany` — единственный механизм,
который вставляет порцию одним `executemany`, — на `mssql+aioodbc` не работает (обёртка
курсора слотирована, `docs/pitfalls.md`). Механизм задаёт движок по переключателю
`CAPTURE_LOAD_WRITER` (specs/039): `fast_executemany` или прежние страницы `insertmanyvalues`;
код вставки порции при этом один и тот же.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from time import perf_counter
from typing import IO, Any

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.capture.csv_reader import CHUNK_ROWS, CaptureRowReader
from app.capture.models import (
    LOADED_BY_MAX,
    STATUS_ACCEPTED,
    CaptureAccepted,
    CaptureConflictError,
    CaptureMeta,
    CaptureRejectedError,
    decode_unknown_codes,
    encode_unknown_codes,
)
from app.config import get_settings
from db.models import AnalyticGroup, CaptureBatch, CaptureRow

log = logging.getLogger("fin_plan.capture.writer")


@dataclass(frozen=True, slots=True)
class CaptureWritePayload:
    """Ровно то, что уйдёт в INSERT. Предмет golden-master.

    `capture_id` в строках отсутствует осознанно: он известен только после вставки версии,
    и его включение сделало бы эталон зависимым от автоинкремента БД.
    """

    batch: dict[str, Any]
    rows: list[dict[str, Any]] = field(default_factory=list)


def build_batch_values(
    meta: CaptureMeta,
    *,
    loaded_by: str,
    unknown_group_codes: Sequence[str] = (),
) -> dict[str, Any]:
    """Значения записи версии. Чистая функция: без БД и без обращения к времени.

    `row_count` и контрольные суммы берутся ИЗ `meta` — но попадают в регистр только после
    сверки с фактически принятыми строками (`_verify_structure`), поэтому сохранённые
    характеристики версии всегда описывают её настоящее содержимое.
    """
    return {
        "as_of": meta.as_of,
        "grain": meta.grain,
        "fingerprint": meta.fingerprint,
        "row_count": meta.row_count,
        "checksum_qty_pcs": meta.checksum_qty_pcs,
        "checksum_mass_g": meta.checksum_mass_g,
        "checksum_mass_fine_g": meta.checksum_mass_fine_g,
        "checksum_cost_rub": meta.checksum_cost_rub,
        "status": STATUS_ACCEPTED,
        # Обрезаем, а не роняем загрузку: длинный адрес — не повод потерять аудит.
        "loaded_by": loaded_by[:LOADED_BY_MAX],
        "unknown_group_codes": encode_unknown_codes(unknown_group_codes),
        "source_diagnostics": meta.diagnostics_document(),
    }


def build_capture_payload(
    meta: CaptureMeta,
    rows: Sequence[dict[str, Any]],
    *,
    loaded_by: str,
    unknown_group_codes: Sequence[str] = (),
) -> CaptureWritePayload:
    """Собрать нагрузку на запись целиком — вход golden-master-теста.

    В боевом пути строки не материализуются списком (их до 150 тыс.), поэтому эта функция
    используется для проверки, а `publish_capture` вставляет те же самые словари порциями.
    Общая часть — `build_batch_values` и разбор строк — у обоих путей одна и та же.

    `grain` добавляется к каждой строке здесь же (F8.3, вариант A) — в отличие от
    `capture_id`, он известен ДО вставки версии (это `meta.grain`, а не автоинкремент), и его
    включение в эталон не создаёт зависимости от состояния БД.
    """
    return CaptureWritePayload(
        batch=build_batch_values(
            meta, loaded_by=loaded_by, unknown_group_codes=unknown_group_codes
        ),
        rows=[{**row, "grain": meta.grain} for row in rows],
    )


def payload_to_jsonable(payload: CaptureWritePayload) -> dict[str, Any]:
    """Сериализовать нагрузку для golden-master: `Decimal` — строкой, ссылки — hex.

    Строкой, а не `float`: `Decimal("10.500")` и `Decimal("10.5")` различаются масштабом,
    а три знака — часть контракта мер, и эталон обязан их различать.
    """

    def _value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return value

    return {
        "batch": {key: _value(val) for key, val in payload.batch.items()},
        "rows": [{key: _value(val) for key, val in row.items()} for row in payload.rows],
    }


def load_known_group_codes(session: Session) -> frozenset[str]:
    """Коды зеркала аналитических групп — ТОЛЬКО чтобы раскрыть неизвестные (FR-016).

    Отсутствие кода в зеркале не отклоняет строку: захват неизменяем, справочник изменяем,
    и отказ означал бы «наше зеркало устарело», то есть наказание корректных данных за нашу
    несвежесть. Блокирующая проверка остаётся на стороне владельца данных, где видны и
    источник, и зеркало.
    """
    result = session.execute(select(AnalyticGroup.code))
    return frozenset(result.scalars())


def find_capture_version(session: Session, as_of: datetime, grain: str) -> CaptureBatch | None:
    result = session.execute(
        select(CaptureBatch).where(CaptureBatch.as_of == as_of, CaptureBatch.grain == grain)
    )
    return result.scalar_one_or_none()


def publish_capture(
    session: Session,
    meta: CaptureMeta,
    rows_stream: IO[bytes],
    *,
    loaded_by: str,
    chunk_size: int = CHUNK_ROWS,
) -> CaptureAccepted:
    """Опубликовать версию захвата. Успех — новая версия либо идемпотентный повтор.

    Порядок принципиален: идемпотентность разрешается ДО разбора тела, поэтому повтор
    недельного набора после таймаута стоит доли секунды — а ради него идемпотентность и
    заводилась.

    Выполняется в рабочем потоке роутера над синхронной сессией (`get_capture_session`);
    механизм вставки порций задаёт движок, здесь он только называется в строке журнала.

    Raises:
        CaptureConflictError: на момент и гранулярность уже есть версия с другим
            отпечатком, либо отпечаток тот же, а объявленные характеристики отличаются
            от сохранённых.
        CaptureRejectedError: дефект содержимого; регистр при этом не меняется.
    """
    started = perf_counter()
    writer_path = get_settings().capture_load_writer
    existing = find_capture_version(session, meta.as_of, meta.grain)
    if existing is not None:
        return _resolve_existing(existing, meta)

    known_codes = load_known_group_codes(session)
    reader = CaptureRowReader(
        rows_stream,
        meta.grain,
        known_group_codes=known_codes,
        chunk_size=chunk_size,
        # Разбор остановится на ПЕРВОЙ лишней строке, а не после того, как весь набор
        # проехал через БД ради гарантированного отказа.
        expected_rows=meta.row_count,
    )

    try:
        batch = CaptureBatch(**build_batch_values(meta, loaded_by=loaded_by))
        session.add(batch)
        # flush нужен ради capture_id (он же FK строк); refresh — ради `loaded_at`, которое
        # ставит СУБД: читаем его ЯВНО до коммита, а не ленивой загрузкой после него.
        session.flush()
        session.refresh(batch)
        capture_id = batch.capture_id
        loaded_at = batch.loaded_at

        for chunk in reader.chunks():
            session.execute(
                insert(CaptureRow),
                [
                    {**row, "capture_id": capture_id, "grain": meta.grain}
                    for row in chunk
                ],
            )

        _verify_structure(meta, reader)

        unknown_codes = reader.unknown_analytic_group_codes
        if unknown_codes:
            # Единственное обновление версии, и оно внутри той же транзакции: список
            # известен лишь после разбора всех строк.
            session.execute(
                update(CaptureBatch)
                .where(CaptureBatch.capture_id == capture_id)
                .values(unknown_group_codes=encode_unknown_codes(unknown_codes))
            )
        session.commit()
    except IntegrityError as exc:
        # Гонка: параллельная публикация того же ключа приземлилась между чтением и
        # вставкой. Гарантию даёт UNIQUE(as_of, grain) в СУБД, а не порядок операций здесь.
        session.rollback()
        winner = find_capture_version(session, meta.as_of, meta.grain)
        if winner is None:
            # Ошибка целостности пришла НЕ от uq_capture_batch_as_of_grain — значит это не
            # гонка, а рассинхрон схемы или данных. Детали БД (`exc.orig` несёт имя базы,
            # схемы, таблицы и констрейнта) уходят в лог, а не в HTTP-ответ, — та же
            # политика, что в выходном контуре (`planning/writer.py`).
            log.warning("Отказ публикации захвата по целостности БД: %s", exc.orig)
            raise
        log.info(
            "Гонка публикаций на %s/%s разрешена в пользу версии %s",
            meta.as_of,
            meta.grain,
            winner.capture_id,
        )
        return _resolve_existing(winner, meta)
    except CaptureRejectedError:
        # Ожидаемый отказ контракта (422): роутер уже пишет причину с координатами, а
        # предупреждение «Отказ публикации» зарезервировано за отказом пути записи/500 (В7).
        session.rollback()
        raise
    except Exception as exc:
        # Отказ пути записи: откат целиком (принцип III), в журнал — путь и класс исключения,
        # детали — как сегодня, в лог, не в ответ. Автоматической подмены механизма нет.
        session.rollback()
        log.warning("Отказ публикации захвата: путь=%s, ошибка=%s", writer_path, type(exc).__name__)
        raise

    log.info(
        "Опубликована версия захвата %s: as_of=%s, grain=%s, строк=%s, неизвестных групп=%s, "
        "путь=%s, длительность=%.3f с",
        capture_id,
        meta.as_of,
        meta.grain,
        reader.row_count,
        len(unknown_codes),
        writer_path,
        perf_counter() - started,
    )
    return CaptureAccepted(
        capture_id=capture_id,
        created=True,
        as_of=meta.as_of,
        grain=meta.grain,
        fingerprint=meta.fingerprint,
        row_count=meta.row_count,
        checksum_qty_pcs=meta.checksum_qty_pcs,
        checksum_mass_g=meta.checksum_mass_g,
        checksum_mass_fine_g=meta.checksum_mass_fine_g,
        checksum_cost_rub=meta.checksum_cost_rub,
        status=STATUS_ACCEPTED,
        loaded_at=loaded_at,
        loaded_by=loaded_by[:LOADED_BY_MAX],
        unknown_analytic_group_codes=unknown_codes,
    )


def _verify_structure(meta: CaptureMeta, reader: CaptureRowReader) -> None:
    """Структурная сверка объявленного с фактически принятым.

    Она заменяет пересчёт отпечатка: отпечаток непрозрачен, и воспроизводить канонизацию
    владельца означало бы завести вторую реализацию того же пути — а две реализации не
    проверяют друг друга, они расходятся.

    Сравнение точное, без допуска: обе стороны складывают одни и те же десятичные
    значения, поэтому расхождение означает другое содержимое, а не округление.
    """
    if reader.row_count != meta.row_count:
        raise CaptureRejectedError(
            f"Объявлено {meta.row_count} строк, фактически принято {reader.row_count}",
            code="row_count_mismatch",
        )
    for name, declared, actual in (
        ("qty_pcs", meta.checksum_qty_pcs, reader.checksum_qty_pcs),
        ("mass_g", meta.checksum_mass_g, reader.checksum_mass_g),
        # F8.4: `None == None` уже равно `True` в Python, поэтому эта пара без изменений кода
        # ловит и обычное расхождение суммы, и рассинхрон «заголовок расширенный, а
        # meta.checksums.mass_fine_g не заявлен» (и наоборот) — research.md §4.
        ("mass_fine_g", meta.checksum_mass_fine_g, reader.checksum_mass_fine_g),
        # F20: та же механика для Σcost_rub — у `sales` заявленная сумма обязательна
        # (отсутствие ключа = заявлено None ≠ фактический ноль → checksum_mismatch),
        # NULL-строки в сумму не входят; у прочих зерн обе стороны None.
        ("cost_rub", meta.checksum_cost_rub, reader.checksum_cost_rub),
    ):
        if declared != actual:
            raise CaptureRejectedError(
                f"Контрольная сумма {name} не сошлась: объявлено {declared}, "
                f"фактически {actual}",
                code="checksum_mismatch",
            )


def _resolve_existing(existing: CaptureBatch, meta: CaptureMeta) -> CaptureAccepted:
    """Момент и гранулярность заняты — это идемпотентный повтор либо конфликт.

    Разница с первичной публикацией существенна: там расхождение объявленного и
    фактического — дефект запроса (422), а здесь клиент утверждает «то же содержимое»,
    предъявляя другое, и это конфликт (409).
    """
    if existing.fingerprint != meta.fingerprint:
        raise CaptureConflictError(
            f"На момент {meta.as_of.isoformat()} (grain={meta.grain}) уже опубликована "
            f"версия {existing.capture_id} с другим отпечатком",
            code="fingerprint_conflict",
            capture_id=existing.capture_id,
            details={
                "existing_fingerprint": existing.fingerprint,
                "submitted_fingerprint": meta.fingerprint,
            },
        )

    mismatched = {
        name: {"existing": str(stored), "submitted": str(declared)}
        for name, stored, declared in (
            ("row_count", existing.row_count, meta.row_count),
            ("qty_pcs", existing.checksum_qty_pcs, meta.checksum_qty_pcs),
            ("mass_g", existing.checksum_mass_g, meta.checksum_mass_g),
            ("mass_fine_g", existing.checksum_mass_fine_g, meta.checksum_mass_fine_g),
            ("cost_rub", existing.checksum_cost_rub, meta.checksum_cost_rub),
        )
        if stored != declared
    }
    if mismatched:
        raise CaptureConflictError(
            f"Отпечаток совпал с версией {existing.capture_id}, но объявленные "
            f"характеристики отличаются от сохранённых: {', '.join(sorted(mismatched))}",
            code="checksum_conflict",
            capture_id=existing.capture_id,
            details={"mismatched": mismatched},
        )

    return CaptureAccepted(
        capture_id=existing.capture_id,
        created=False,
        as_of=existing.as_of,
        grain=existing.grain,
        fingerprint=existing.fingerprint,
        row_count=existing.row_count,
        checksum_qty_pcs=existing.checksum_qty_pcs,
        checksum_mass_g=existing.checksum_mass_g,
        checksum_mass_fine_g=existing.checksum_mass_fine_g,
        checksum_cost_rub=existing.checksum_cost_rub,
        status=existing.status,
        loaded_at=existing.loaded_at,
        loaded_by=existing.loaded_by,
        unknown_analytic_group_codes=decode_unknown_codes(existing.unknown_group_codes),
    )
