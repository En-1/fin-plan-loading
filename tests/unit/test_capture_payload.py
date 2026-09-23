"""Golden-master на нагрузку записи захвата (F8.1).

Конституция, принцип III: `[Δ]`-изменения пути записи прикрываются golden-master на
write-payload. Эталон фиксирует РЕЗУЛЬТАТ разбора — то, что реально уйдёт в INSERT: типы
(дата, `Decimal`, 16 байт ссылки, булев признак), порядок строк, состав ключей и значения
полей версии. Молчаливое изменение любого из них — регрессия схемы или разбора, и здесь
она падает, а не обнаруживается на бою через месяц.

Эталон детерминирован: набор строится по номеру строки, без случайности, а `loaded_at`
в нагрузку не входит вовсе (его ставит СУБД).

Эталоны читаются, но не перезаписываются автоматически — как и у выходного контура
(`write_payload_annual.json`): обновление эталона обязано быть осознанной правкой в MR,
иначе golden-master перестаёт что-либо доказывать.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

from app.capture.csv_reader import CaptureRowReader
from app.capture.models import GRAIN_DETAIL, GRAIN_SUMMARY, parse_capture_meta
from app.capture.writer import build_capture_payload, payload_to_jsonable
from tests.fixtures_capture import (
    KNOWN_GROUP_CODES,
    gzip_bytes,
    make_meta,
    make_rows,
    rows_to_csv,
)

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"
LOADED_BY = "finplan-job@karatov.co"

DIAGNOSTICS = {
    "sources": [
        {"code": "ФактПлан", "vintage": "2026-08-14T08:41:03", "class": "incremental"},
        {"code": "Остатки", "vintage": "2026-08-14T08:39:11", "class": "snapshot"},
    ],
    "completeness_checks": {"stability_probe": "passed", "movements_arrived": "passed"},
}


def _build(grain: str, count: int, *, unknown: bool = False, mass_fine: bool = False) -> dict:
    rows = make_rows(count, grain, mass_fine=mass_fine)
    if unknown:
        rows[1]["analytic_group_code"] = "99999"
        rows[1]["analytic_group_name"] = "Группа вне зеркала"
    meta = parse_capture_meta(
        json.dumps(
            make_meta(rows, grain, source_diagnostics=DIAGNOSTICS, mass_fine=mass_fine)
        )
    )
    header = None
    if mass_fine:
        from app.capture.csv_reader import COLUMNS_DETAIL_EXTENDED, COLUMNS_SUMMARY_EXTENDED

        header = list(COLUMNS_SUMMARY_EXTENDED if grain == GRAIN_SUMMARY else COLUMNS_DETAIL_EXTENDED)
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(rows_to_csv(rows, grain, header=header))),
        grain,
        known_group_codes=frozenset(KNOWN_GROUP_CODES),
    )
    parsed = [row for chunk in reader.chunks() for row in chunk]
    payload = build_capture_payload(
        meta,
        parsed,
        loaded_by=LOADED_BY,
        unknown_group_codes=reader.unknown_analytic_group_codes,
    )
    return payload_to_jsonable(payload)


def _golden(name: str) -> dict:
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))


def test_summary_write_payload_matches_golden() -> None:
    assert _build(GRAIN_SUMMARY, 5) == _golden("capture_write_payload_summary.json")


def test_detail_write_payload_matches_golden() -> None:
    assert _build(GRAIN_DETAIL, 5) == _golden("capture_write_payload_detail.json")


def test_summary_write_payload_with_mass_fine_matches_golden() -> None:
    """F8.4: расширенный заголовок — golden ОТДЕЛЬНЫЙ, легаси-эталон выше не меняется (FR-007)."""
    assert _build(GRAIN_SUMMARY, 5, mass_fine=True) == _golden(
        "capture_write_payload_summary_mass_fine.json"
    )


def test_detail_write_payload_with_mass_fine_matches_golden() -> None:
    assert _build(GRAIN_DETAIL, 5, mass_fine=True) == _golden(
        "capture_write_payload_detail_mass_fine.json"
    )


def test_unknown_codes_write_payload_matches_golden() -> None:
    """Список неизвестных кодов — часть нагрузки версии, а не только тела ответа."""
    assert _build(GRAIN_SUMMARY, 4, unknown=True) == _golden(
        "capture_write_payload_unknown.json"
    )


# --- свойства нагрузки, которые эталон один не удержит ----------------------


def test_payload_has_no_capture_id_in_rows() -> None:
    """`capture_id` известен только после вставки версии: эталон не должен зависеть от него."""
    payload = _build(GRAIN_SUMMARY, 3)
    assert all("capture_id" not in row for row in payload["rows"])


def test_payload_has_no_wall_clock_value() -> None:
    """`loaded_at` ставит СУБД. Попади оно в нагрузку — эталон протух бы через секунду."""
    payload = _build(GRAIN_SUMMARY, 3)
    assert "loaded_at" not in payload["batch"]


def test_measures_are_serialized_as_strings_keeping_scale() -> None:
    """`Decimal("10.500")` и `Decimal("10.5")` — разные значения меры; float их сравнял бы."""
    payload = _build(GRAIN_SUMMARY, 3)
    assert all(isinstance(row["mass_g"], str) for row in payload["rows"])
    assert isinstance(payload["batch"]["checksum_mass_g"], str)


def test_batch_carries_declared_characteristics_and_diagnostics() -> None:
    payload = _build(GRAIN_SUMMARY, 5)
    assert payload["batch"]["status"] == "accepted"
    assert payload["batch"]["loaded_by"] == LOADED_BY
    assert json.loads(payload["batch"]["source_diagnostics"]) == DIAGNOSTICS
    assert payload["batch"]["unknown_group_codes"] is None


def test_unknown_codes_are_recorded_sorted() -> None:
    payload = _build(GRAIN_SUMMARY, 4, unknown=True)
    assert json.loads(payload["batch"]["unknown_group_codes"]) == ["99999"]
