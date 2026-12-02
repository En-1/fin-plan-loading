"""Разбор набора строк и метаданных захвата — без БД и без HTTP (F8.1).

Проверяется ровно та граница, которую задаёт конституция v1.2.0, принцип I: структура и
правила приёма — да, бизнес-смысл — нет. Поэтому неизвестный источник и неизвестный код
аналитической группы здесь ПРИНИМАЮТСЯ, а нечисловая мера и переставленный заголовок — нет.

У каждого отказа проверяются координаты (строка и колонка): «файл не принят» без указания
места означает, что источник чинят наугад.
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.capture.csv_reader import (
    COLUMNS_BALANCES,
    COLUMNS_DETAIL,
    COLUMNS_SALES,
    COLUMNS_SUMMARY,
    CaptureRowReader,
)
from app.capture.models import (
    GRAIN_BALANCES,
    GRAIN_DETAIL,
    GRAIN_SALES,
    GRAIN_SUMMARY,
    CaptureRejectedError,
    parse_capture_meta,
)
from tests.fixtures_capture import (
    DEFAULT_FINGERPRINT,
    KNOWN_GROUP_CODES,
    cost_rub_checksum,
    gzip_bytes,
    make_meta,
    make_rows,
    rows_to_csv,
)

KNOWN = frozenset(KNOWN_GROUP_CODES)


def _read(
    rows_csv: str,
    grain: str = GRAIN_SUMMARY,
    *,
    known: frozenset[str] = KNOWN,
    chunk_size: int = 5_000,
    payload: bytes | None = None,
) -> tuple[CaptureRowReader, list[dict]]:
    body = payload if payload is not None else gzip_bytes(rows_csv)
    reader = CaptureRowReader(
        io.BytesIO(body), grain, known_group_codes=known, chunk_size=chunk_size
    )
    collected = [row for chunk in reader.chunks() for row in chunk]
    return reader, collected


def _csv(rows: list[dict[str, str]], grain: str = GRAIN_SUMMARY, **kwargs) -> str:
    return rows_to_csv(rows, grain, **kwargs)


# --- happy path -------------------------------------------------------------


def test_summary_rows_are_parsed_into_storable_values() -> None:
    rows = make_rows(3, GRAIN_SUMMARY)
    reader, parsed = _read(_csv(rows))

    assert reader.row_count == 3
    assert [r["row_no"] for r in parsed] == [1, 2, 3]
    first = parsed[0]
    assert isinstance(first["period"], date)
    assert isinstance(first["qty_pcs"], Decimal)
    assert isinstance(first["use_flag"], bool)
    assert first["channel"] == rows[0]["channel"]


def test_summary_rows_carry_detail_columns_as_absent() -> None:
    """Состав ключей у всех строк одинаков: SQLAlchemy собирает пакетный INSERT по первой.

    `mass_fine_g` (F8.4) — тоже ключ, ПРИСУТСТВУЮЩИЙ всегда, даже когда легаси-заголовок не
    нёс такой колонки вовсе: значение `None` («принята до расширения контракта»), а не
    отсутствие ключа — тот же приём, что уже применялся к `request_ref` и другим полям
    `detail`, только теперь к мере. `cost_rub` (F20) — тот же приём: у зерён без заявленной
    меры ключ несёт `None` («мера не заявлена»), а не отсутствует.
    """
    _, parsed = _read(_csv(make_rows(2, GRAIN_SUMMARY)))
    for row in parsed:
        assert set(row) == {"row_no", "mass_fine_g", "cost_rub", *COLUMNS_DETAIL}
        assert row["request_ref"] is None
        assert row["plan_type_name"] is None
        assert row["mass_fine_g"] is None
        assert row["cost_rub"] is None


def test_detail_rows_decode_references_into_sixteen_bytes() -> None:
    rows = make_rows(3, GRAIN_DETAIL)
    _, parsed = _read(_csv(rows, GRAIN_DETAIL), GRAIN_DETAIL)

    for row in parsed:
        assert isinstance(row["request_ref"], bytes)
        assert len(row["request_ref"]) == 16


def test_empty_reference_is_sixteen_zero_bytes_not_absence() -> None:
    """Конвенция владельца: пустая ссылка — 32 нуля, а не отсутствие значения."""
    rows = make_rows(3, GRAIN_DETAIL)
    empty = [r for r in rows if r["plan_ref"] == "0" * 32]
    assert empty, "фикстура обязана содержать хотя бы одну пустую ссылку"

    _, parsed = _read(_csv(rows, GRAIN_DETAIL), GRAIN_DETAIL)
    zeros = [row for row in parsed if row["plan_ref"] == b"\x00" * 16]
    assert len(zeros) == len(empty)


def test_checksums_and_row_count_are_accumulated_during_the_single_pass() -> None:
    """Второго прохода быть не может: поток одноразовый, а набор в памяти не держим."""
    rows = make_rows(50)
    reader, _ = _read(_csv(rows))

    assert reader.row_count == 50
    assert reader.checksum_qty_pcs == sum(Decimal(r["qty_pcs"]) for r in rows)
    assert reader.checksum_mass_g == sum(Decimal(r["mass_g"]) for r in rows)


def test_rows_are_delivered_in_chunks_without_loss() -> None:
    rows = make_rows(25)
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(_csv(rows))), GRAIN_SUMMARY, known_group_codes=KNOWN, chunk_size=10
    )
    chunks = list(reader.chunks())

    assert [len(c) for c in chunks] == [10, 10, 5]
    assert [row["row_no"] for chunk in chunks for row in chunk] == list(range(1, 26))


def test_trailing_newline_does_not_produce_a_phantom_row() -> None:
    rows = make_rows(2)
    reader, parsed = _read(_csv(rows) + "\n")
    assert reader.row_count == 2
    assert len(parsed) == 2


# --- принимаем, а не отклоняем ---------------------------------------------


def test_unknown_analytic_group_code_is_accepted_and_reported() -> None:
    """FR-016: отказ означал бы «наше зеркало устарело» — наказание корректных данных."""
    rows = make_rows(3)
    rows[1]["analytic_group_code"] = "99999"
    rows[1]["analytic_group_name"] = "Новая группа"

    reader, parsed = _read(_csv(rows))

    assert reader.row_count == 3
    assert reader.unknown_analytic_group_codes == ("99999",)
    assert parsed[1]["analytic_group_code"] == "99999"


def test_unknown_source_code_is_accepted() -> None:
    """Перечень источников живёт в контракте владельца; второй справочник у нас устарел бы."""
    rows = make_rows(2)
    rows[0]["source_code"] = "НовыйИсточник"

    reader, parsed = _read(_csv(rows))

    assert reader.row_count == 2
    assert parsed[0]["source_code"] == "НовыйИсточник"


def test_duplicate_rows_are_not_rejected() -> None:
    """Захват — выборка как она есть; дубли это бизнес-смысл, а не структура."""
    rows = make_rows(1) * 3
    reader, parsed = _read(_csv(rows))
    assert reader.row_count == 3
    assert len({row["row_no"] for row in parsed}) == 3


def test_empty_optional_name_in_detail_is_kept_as_empty_string() -> None:
    rows = make_rows(3, GRAIN_DETAIL)
    rows[0]["plan_name"] = ""
    _, parsed = _read(_csv(rows, GRAIN_DETAIL), GRAIN_DETAIL)
    assert parsed[0]["plan_name"] == ""


# --- отказы по содержимому --------------------------------------------------


def test_broken_gzip_is_rejected() -> None:
    with pytest.raises(CaptureRejectedError) as exc:
        _read("", payload=b"this is not gzip at all")
    assert exc.value.code == "gzip_invalid"


def test_truncated_gzip_is_rejected_even_though_it_starts_correctly() -> None:
    """Повреждение на середине обязано давать тот же отказ, что и повреждение в начале."""
    payload = gzip_bytes(_csv(make_rows(500)))
    with pytest.raises(CaptureRejectedError) as exc:
        _read("", payload=payload[: len(payload) // 2])
    assert exc.value.code in ("gzip_invalid", "row_invalid")


def test_non_utf8_payload_is_rejected() -> None:
    with pytest.raises(CaptureRejectedError) as exc:
        _read("", payload=gzip_bytes(_csv(make_rows(2)), encoding="cp1251"))
    assert exc.value.code == "encoding_invalid"


def test_missing_header_column_is_rejected() -> None:
    header = list(COLUMNS_SUMMARY)[:-1]
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(make_rows(2), header=header))
    assert exc.value.code == "header_mismatch"


def test_extra_header_column_is_rejected() -> None:
    header = [*COLUMNS_SUMMARY, "direction_code"]
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(make_rows(2), header=header))
    assert exc.value.code == "header_mismatch"
    # `direction_code` в захвате нет и быть не должно — он вычисляется при записи выхода.
    assert "direction_code" in exc.value.message


def test_reordered_header_is_rejected_although_the_set_of_columns_matches() -> None:
    """Порядок — часть контракта: молча переставленные колонки дали бы тихую порчу данных."""
    header = list(COLUMNS_SUMMARY)
    header[0], header[1] = header[1], header[0]
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(make_rows(2), header=header))
    assert exc.value.code == "header_mismatch"


def test_detail_header_in_a_summary_publication_is_rejected() -> None:
    rows = make_rows(2, GRAIN_DETAIL)
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_DETAIL), GRAIN_SUMMARY)
    assert exc.value.code == "header_mismatch"


def test_completely_empty_payload_is_rejected() -> None:
    with pytest.raises(CaptureRejectedError) as exc:
        _read("")
    assert exc.value.code == "header_mismatch"


@pytest.mark.parametrize(
    ("column", "value", "fragment"),
    [
        ("period", "01.09.2026", "ГГГГ-ММ-ДД"),
        ("period", "2026-13-01", "ГГГГ-ММ-ДД"),
        ("qty_pcs", "не число", "десятичное число"),
        ("mass_g", "-12.500", "отрицательное"),
        ("mass_g", "10.5001", "знак"),
        ("mass_g", "1e5", "экспоненц"),
        ("contract_type_d", "true", "0 или 1"),
        ("use_flag", "", "0 или 1"),
        ("source_code", "", "обязательно"),
        ("channel", "", "обязательно"),
        ("analytic_group_code", "", "обязательно"),
    ],
)
def test_bad_value_is_rejected_with_coordinates(column: str, value: str, fragment: str) -> None:
    rows = make_rows(4)
    rows[2][column] = value

    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows))

    assert exc.value.code == "row_invalid"
    assert exc.value.row == 3, "координата обязана указывать на строку набора, а не файла"
    assert exc.value.column == column
    assert fragment in exc.value.message


@pytest.mark.parametrize(
    ("column", "limit"),
    [
        ("channel", 30),
        ("analytic_group_code", 5),
        ("analytic_group_name", 150),
        ("source_code", 20),
    ],
)
def test_too_long_text_is_rejected_by_us_not_by_the_database(column: str, limit: int) -> None:
    """Урок F4: на MS SQL это дало бы DataError → 500, а на SQLite не воспроизвелось бы вовсе."""
    rows = make_rows(2)
    rows[0][column] = "я" * (limit + 1)

    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows))

    assert exc.value.column == column
    assert exc.value.row == 1


@pytest.mark.parametrize("value", ["", "0" * 31, "0" * 33, "z" * 32])
def test_malformed_reference_is_rejected(value: str) -> None:
    rows = make_rows(2, GRAIN_DETAIL)
    rows[1]["cw_ref"] = value

    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_DETAIL), GRAIN_DETAIL)

    assert exc.value.column == "cw_ref"
    assert exc.value.row == 2


def test_short_row_is_rejected_with_its_number() -> None:
    payload = _csv(make_rows(2)).splitlines()
    payload[2] = ",".join(payload[2].split(",")[:-1])
    with pytest.raises(CaptureRejectedError) as exc:
        _read("\n".join(payload) + "\n")
    assert exc.value.row == 2


# --- метаданные -------------------------------------------------------------


def test_meta_is_parsed_with_microsecond_precision() -> None:
    meta = parse_capture_meta(json.dumps(make_meta(make_rows(2))))
    assert meta.as_of == datetime(2026, 8, 14, 9, 0, 42, 123456)
    assert meta.grain == GRAIN_SUMMARY
    assert meta.fingerprint == DEFAULT_FINGERPRINT
    assert meta.row_count == 2


def test_meta_keeps_diagnostics_verbatim() -> None:
    """Состав диагностики принадлежит владельцу: сервис её не интерпретирует."""
    diagnostics = {"sources": [{"code": "ФактПлан", "class": "incremental"}], "checks": {"a": 1}}
    meta = parse_capture_meta(
        json.dumps(make_meta(make_rows(1), source_diagnostics=diagnostics))
    )
    assert meta.source_diagnostics == diagnostics
    assert json.loads(meta.diagnostics_document()) == diagnostics


def test_meta_without_diagnostics_stores_nothing() -> None:
    meta = parse_capture_meta(json.dumps(make_meta(make_rows(1))))
    assert meta.source_diagnostics is None
    assert meta.diagnostics_document() is None


def test_checksums_are_read_as_decimals_not_floats() -> None:
    """Строкой, а не числом: литерал JSON стал бы double и потерял третий знак."""
    meta = parse_capture_meta(
        json.dumps(
            make_meta(make_rows(1), checksums={"qty_pcs": "0.1", "mass_g": "987654.321"})
        )
    )
    assert meta.checksum_mass_g == Decimal("987654.321")
    assert meta.checksum_qty_pcs * 3 == Decimal("0.3")


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"grain": "hourly"}, "гранулярность"),
        ({"grain": ""}, "grain"),
        ({"fingerprint": "abc"}, "шестнадцатеричн"),
        ({"fingerprint": "z" * 64}, "шестнадцатеричн"),
        ({"row_count": 0}, "не меньше 1"),
        ({"row_count": "12"}, "не меньше 1"),
        ({"row_count": True}, "не меньше 1"),
        ({"checksums": {"qty_pcs": 1.5, "mass_g": "1"}}, "строкой"),
        ({"checksums": {"qty_pcs": "нечисло", "mass_g": "1"}}, "десятичным"),
        ({"checksums": []}, "checksums"),
        ({"source_diagnostics": "текст"}, "source_diagnostics"),
        ({"as_of": "2026-08-14"}, "должен содержать время"),
        ({"as_of": "вчера"}, "ISO-8601"),
    ],
)
def test_malformed_meta_is_rejected(overrides: dict, fragment: str) -> None:
    document = make_meta(make_rows(1))
    document.update(overrides)
    with pytest.raises(CaptureRejectedError) as exc:
        parse_capture_meta(json.dumps(document))
    assert exc.value.code == "meta_invalid"
    assert fragment in exc.value.message


@pytest.mark.parametrize(
    "value", ["2026-08-14T09:00:42+03:00", "2026-08-14T09:00:42Z", "2026-08-14T09:00:42+00:00"]
)
def test_as_of_with_timezone_is_rejected_not_converted(value: str) -> None:
    """Тихий перевод в другую зону означал бы публикацию версии не на тот момент."""
    document = make_meta(make_rows(1))
    document["as_of"] = value
    with pytest.raises(CaptureRejectedError) as exc:
        parse_capture_meta(json.dumps(document))
    assert "часовой пояс" in exc.value.message


def test_meta_that_is_not_json_is_rejected() -> None:
    with pytest.raises(CaptureRejectedError) as exc:
        parse_capture_meta("{это не json")
    assert exc.value.code == "meta_invalid"


def test_meta_that_is_not_an_object_is_rejected() -> None:
    with pytest.raises(CaptureRejectedError) as exc:
        parse_capture_meta("[1, 2, 3]")
    assert exc.value.code == "meta_invalid"


# --- ранний обрыв, шкала мер и одноразовость (правки по ревью) ---------------


def test_extra_rows_abort_on_the_first_one_not_after_the_whole_set() -> None:
    """Объявлено меньше, чем есть — разбор обязан встать сразу, а не прогнать весь набор.

    Иначе публикация, которая ГАРАНТИРОВАННО закончится отказом (декартово соединение у
    владельца вместо 150 тыс. дало бы миллионы строк), успела бы целиком проехать через БД
    в одной транзакции и только потом откатиться: раздутый журнал, удерживаемая блокировка
    и съеденное ночное окно ради заранее известного 422.
    """
    rows = make_rows(500)
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(_csv(rows))), GRAIN_SUMMARY, known_group_codes=KNOWN,
        expected_rows=10,
    )

    with pytest.raises(CaptureRejectedError) as exc:
        for _ in reader.chunks():
            pass

    assert exc.value.code == "row_count_mismatch"
    assert exc.value.row == 11
    assert reader.row_count == 11, "разбор обязан встать на первой лишней строке"


def test_declared_count_equal_to_actual_passes() -> None:
    rows = make_rows(25)
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(_csv(rows))), GRAIN_SUMMARY, known_group_codes=KNOWN,
        expected_rows=25,
    )
    assert sum(len(chunk) for chunk in reader.chunks()) == 25


@pytest.mark.parametrize("value", ["1.5000", "10.500000", "7", "7.0", "0.000"])
def test_trailing_zeros_are_accepted_and_normalized(value: str) -> None:
    """Форма записи — не дефект. Выгрузки 1С и BI пишут фиксированное число знаков.

    Отказывать в «1.5000» значило бы ронять всю ночную публикацию из-за расхождения
    форматирования, которое нечем починить на нашей стороне.
    """
    rows = make_rows(2)
    rows[0]["mass_g"] = value

    _, parsed = _read(_csv(rows))

    assert parsed[0]["mass_g"] == Decimal(value)
    assert parsed[0]["mass_g"].as_tuple().exponent == -3, "шкала приводится к трём знакам"


@pytest.mark.parametrize("value", ["10.5001", "0.0001"])
def test_real_precision_loss_is_still_rejected(value: str) -> None:
    """Отклоняется потеря точности, а не хвостовые нули."""
    rows = make_rows(2)
    rows[0]["mass_g"] = value
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows))
    assert "знак" in exc.value.message


def test_reader_refuses_a_second_pass() -> None:
    """Поток одноразовый: второй проход дал бы пустой результат при удвоенных счётчиках."""
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(_csv(make_rows(3)))), GRAIN_SUMMARY, known_group_codes=KNOWN
    )
    assert sum(len(chunk) for chunk in reader.chunks()) == 3

    with pytest.raises(RuntimeError, match="уже разобран"):
        list(reader.chunks())


def test_row_count_beyond_the_ceiling_is_rejected_in_meta() -> None:
    """Потолок проверяется в `meta`, то есть ДО открытия транзакции и до чтения строк."""
    document = make_meta(make_rows(1))
    document["row_count"] = 10_000_001
    with pytest.raises(CaptureRejectedError) as exc:
        parse_capture_meta(json.dumps(document))
    assert exc.value.code == "meta_invalid"
    assert "превышает предел" in exc.value.message


def test_non_utf8_meta_reports_encoding_not_broken_json() -> None:
    """Байты доходят до домена неиспорченными, поэтому причина называется точно.

    Декодирование с заменой битых байтов в роутере сделало бы эту ветку недостижимой, а
    испорченный текст тихо доехал бы до регистра и до потребителя.
    """
    # Диагностика с кириллицей: без неё `meta` состоит из одного ASCII и в cp1251
    # закодировалась бы байт в байт, то есть тест проверял бы не то.
    document = json.dumps(
        make_meta(make_rows(1), source_diagnostics={"источник": "ФактПлан"}),
        ensure_ascii=False,
    )
    with pytest.raises(CaptureRejectedError) as exc:
        parse_capture_meta(document.encode("cp1251"))
    assert exc.value.code == "meta_invalid"
    assert "UTF-8" in exc.value.message


# --- зерно balances (F17) ------------------------------------------------------------------


def test_balances_fixed_header_is_accepted() -> None:
    """Единственный допустимый заголовок зерна — фиксированные 13 колонок образца соседей."""
    reader, rows = _read(_csv(make_rows(3, GRAIN_BALANCES), GRAIN_BALANCES), GRAIN_BALANCES)
    assert len(rows) == 3
    assert reader.row_count == 3


@pytest.mark.parametrize(
    "header",
    [
        # лишняя колонка чужого измерения
        ["period", "source_code", "channel", "series_ref", "nomenclature_ref",
         "warehouse_ref", "warehouse_rest_ref", "wh_type", "wh_type_rest",
         "contract_type_d", "use_flag", "qty_pcs", "mass_g", "mass_fine_g"],
        # перестановка
        ["source_code", "period", "series_ref", "nomenclature_ref", "warehouse_ref",
         "warehouse_rest_ref", "wh_type", "wh_type_rest", "contract_type_d", "use_flag",
         "qty_pcs", "mass_g", "mass_fine_g"],
        # недостающая колонка
        ["period", "source_code", "series_ref", "nomenclature_ref", "warehouse_ref",
         "warehouse_rest_ref", "wh_type", "wh_type_rest", "contract_type_d", "use_flag",
         "qty_pcs", "mass_g"],
    ],
)
def test_balances_rejects_any_other_header(header: list[str]) -> None:
    rows = make_rows(1, GRAIN_BALANCES)
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_BALANCES, header=header), GRAIN_BALANCES)
    assert exc.value.code == "header_mismatch"


def test_balances_mismatch_hint_names_the_only_header_without_fake_choice() -> None:
    """N1 (бэклог 017, окно 024): у `balances` допустим заголовок РОВНО ОДИН (легаси-варианта
    нет), и подсказка обязана называть его без «один из вариантов … ИЛИ» — та фраза
    предлагала бы клиенту несуществующую вариативность."""
    rows = make_rows(1, GRAIN_BALANCES)
    header = list(COLUMNS_BALANCES)[:-1]  # недостающая колонка — любой иной брак
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_BALANCES, header=header), GRAIN_BALANCES)
    assert exc.value.code == "header_mismatch"
    message = exc.value.message
    assert "Ожидается заголовок:" in message
    assert "один из вариантов" not in message
    assert "ИЛИ" not in message


def test_summary_mismatch_hint_offers_both_variants() -> None:
    """Парная сторона N1: у `summary`/`detail` два варианта реальны (F8.4, переходная
    вариативность) — подсказка по-прежнему называет оба, с «ИЛИ»."""
    header = list(COLUMNS_SUMMARY)[:-1]
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(make_rows(1), header=header))
    assert exc.value.code == "header_mismatch"
    message = exc.value.message
    assert "Ожидается один из вариантов" in message
    assert " ИЛИ (с mass_fine_g)" in message


def test_balances_measure_not_declared_column_present_cells_empty() -> None:
    """REQ-5 (находка §7.3 ТЗ): колонка `mass_fine_g` в заголовке ЕСТЬ, ячейки пустые, ключа
    в checksums нет — аккумулятор не стартует, контрольная сумма версии «мера не объявлена».

    Без правки F17 аккумулятор стартовал бы от наличия колонки и первый publish соседей
    ловил бы `checksum_mismatch` (0.000 против отсутствующего ключа).
    """
    rows = make_rows(4, GRAIN_BALANCES)
    assert all(row["mass_fine_g"] == "" for row in rows)
    reader, parsed = _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert reader.checksum_mass_fine_g is None
    assert all(row["mass_fine_g"] is None for row in parsed)


def test_balances_non_empty_measure_cell_is_rejected() -> None:
    """Провод соседей ДО их правки (`0.000` в каждой строке) — бито у источника (§6.2 ТЗ):
    детерминированный 422 с координатами, а не TypeError аккумулятора и не 500 от CHECK."""
    rows = make_rows(2, GRAIN_BALANCES)
    rows[1]["mass_fine_g"] = "1.500"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert exc.value.code == "row_invalid"
    assert exc.value.row == 2
    assert exc.value.column == "mass_fine_g"


def test_balances_rows_carry_nulls_for_absent_dimensions() -> None:
    """Измерений нет на гранулярности: парсер кладёт явные NULL, единообразно с суточной
    гранулярностью; счётчик неизвестных групп версии не заполняется."""
    reader, parsed = _read(_csv(make_rows(3, GRAIN_BALANCES), GRAIN_BALANCES), GRAIN_BALANCES)
    for row in parsed:
        assert row["channel"] is None
        assert row["analytic_group_code"] is None
        assert row["analytic_group_name"] is None
        for column in COLUMNS_DETAIL:
            if column in ("period", "source_code", "contract_type_d", "use_flag",
                          "qty_pcs", "mass_g", "nomenclature_ref"):
                continue
            assert row[column] is None, f"{column} у balances — NULL"
    assert reader.unknown_analytic_group_codes == ()


def test_balances_wh_type_rest_empty_cell_is_null_not_empty_string() -> None:
    """«Пути» без получателя: пустая ячейка — NULL по построению источника, а не `''`."""
    rows = make_rows(4, GRAIN_BALANCES)
    rows[0]["wh_type_rest"] = ""
    reader, parsed = _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert parsed[0]["wh_type_rest"] is None
    filled = [row for row in parsed if row["wh_type_rest"] is not None]
    assert filled, "фикстура обязана давать и заполненные значения"


def test_balances_wh_type_empty_cell_is_null_not_empty_string() -> None:
    """F17.1 (ТЗ §12/§13): пустая ячейка `wh_type` — NULL по построению источника
    («Пути»-получатели без типа склада, 2 999 строк из 326 197), симметрично
    `wh_type_rest`; прежний негатив «пусто → 422» переквалифицирован в приём."""
    rows = make_rows(4, GRAIN_BALANCES)
    rows[0]["wh_type"] = ""
    reader, parsed = _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert parsed[0]["wh_type"] is None
    filled = [row for row in parsed if row["wh_type"] is not None]
    assert filled, "фикстура обязана давать и заполненные значения"


@pytest.mark.parametrize("column", ["wh_type", "wh_type_rest"])
def test_balances_wh_type_over_limit_is_rejected(column: str) -> None:
    """Непустое значение — прежняя проверка: не длиннее 30 символов (TEXT_LIMITS)."""
    rows = make_rows(1, GRAIN_BALANCES)
    rows[0][column] = "Р" * 31
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == column


@pytest.mark.parametrize("column", ["series_ref", "nomenclature_ref", "warehouse_ref", "warehouse_rest_ref"])
def test_balances_references_are_32_hex_sentinel_or_value(column: str) -> None:
    """Сентинел 32 нуля — законная пустая ссылка; мусор и пустая ячейка — отказ (§4.2.2)."""
    rows = make_rows(1, GRAIN_BALANCES)
    rows[0][column] = "0" * 32
    _, parsed = _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert parsed[0][column] == bytes(16)

    rows[0][column] = "zz"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == column


def test_balances_sums_only_declared_measures() -> None:
    """Контрольные суммы шт и массы считаются как у существующих зерн; третья — нет."""
    rows = make_rows(5, GRAIN_BALANCES)
    reader, _ = _read(_csv(rows, GRAIN_BALANCES), GRAIN_BALANCES)
    qty = sum((Decimal(row["qty_pcs"]) for row in rows), Decimal(0))
    mass = sum((Decimal(row["mass_g"]) for row in rows), Decimal(0))
    assert reader.checksum_qty_pcs == qty
    assert reader.checksum_mass_g == mass
    assert reader.checksum_mass_fine_g is None


# --- зерно sales (F20) --------------------------------------------------------------------


def test_sales_rows_are_parsed_into_storable_values() -> None:
    """REQ-1: 15 колонок фиксированного заголовка; wire-None `mass_fine_g` → NULL."""
    rows = make_rows(4, GRAIN_SALES)
    reader, parsed = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)

    assert reader.row_count == 4
    assert all(row["mass_fine_g"] is None for row in parsed)
    assert all(row["period"].day == 1 for row in parsed)
    assert set(parsed[0]) == {"row_no", *COLUMNS_SALES, *COLUMNS_BALANCES, *COLUMNS_DETAIL}


def test_sales_header_mismatch_hint_names_the_only_header() -> None:
    """У `sales` ОДИН вариант заголовка (15 колонок) — подсказка без фальшивого «ИЛИ»
    (N1-канон balances)."""
    rows = make_rows(1, GRAIN_SALES)
    header = list(COLUMNS_SALES)[:-1]
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES, header=header), GRAIN_SALES)
    assert exc.value.code == "header_mismatch"
    message = exc.value.message
    assert "Ожидается заголовок:" in message
    assert "один из вариантов" not in message
    assert "ИЛИ" not in message


@pytest.mark.parametrize("column", ["qty_pcs", "mass_g", "cost_rub"])
def test_sales_measures_may_be_negative(column: str) -> None:
    """REQ-2: нетто-семантика ТОЛЬКО у `sales` — возвраты/корректировки отрицательные (K1)."""
    rows = make_rows(2, GRAIN_SALES)
    rows[0][column] = "-1.000" if column != "cost_rub" else "-54155.980"
    _, parsed = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert parsed[0][column] == Decimal(rows[0][column])


@pytest.mark.parametrize("grain", [GRAIN_SUMMARY, GRAIN_DETAIL, GRAIN_BALANCES])
def test_negative_measures_stay_rejected_for_other_grains(grain: str) -> None:
    """REQ-2 (регресс): у прочих зерн знак остаётся неотрицательным — K1 у НЕ-sales — 422."""
    rows = make_rows(2, grain)
    rows[0]["mass_g"] = "-3.810"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, grain), grain)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "mass_g"
    assert "отрицательное" in exc.value.message


def test_sales_period_must_be_first_day_of_month() -> None:
    """REQ-7: `period` у sales — бакет месяца, день ≠ 1 — ошибка выгрузки (422 row_invalid)."""
    rows = make_rows(2, GRAIN_SALES)
    rows[0]["period"] = "2026-11-15"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "period"
    assert "первое число месяца" in exc.value.message


@pytest.mark.parametrize("grain", [GRAIN_SUMMARY, GRAIN_DETAIL])
def test_other_grains_keep_any_day_of_month(grain: str) -> None:
    """REQ-7 (регресс): суточная гранулярность — день любой, `2026-11-15` проходит."""
    rows = make_rows(2, grain)
    rows[0]["period"] = "2026-11-15"
    _, parsed = _read(_csv(rows, grain), grain)
    assert parsed[0]["period"] == date(2026, 11, 15)


def test_sales_cost_rub_scale_is_two_digits() -> None:
    """REQ-3: шкала 2 знака; форма записи значения не меняет (`14758.000` проходит),
    реальная потеря точности (`14758.001`) — отказ."""
    rows = make_rows(2, GRAIN_SALES)
    rows[0]["cost_rub"] = "14758.000"
    _, parsed = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert parsed[0]["cost_rub"] == Decimal("14758.00")

    rows[0]["cost_rub"] = "14758.001"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "cost_rub"
    assert "2 знаков дробной части" in exc.value.message


def test_sales_cost_rub_exponent_is_rejected() -> None:
    rows = make_rows(2, GRAIN_SALES)
    rows[0]["cost_rub"] = "1e5"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "cost_rub"


def test_sales_cost_rub_limit_is_16_integer_digits() -> None:
    """REQ-3: NUMERIC(18,2) — 16 целых; 17-я цифра — отказ (SQLite бы молчал, MS SQL — нет)."""
    rows = make_rows(2, GRAIN_SALES)
    rows[0]["cost_rub"] = "10000000000000000.00"  # 17 цифр целой части
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "cost_rub"


def test_sales_null_cost_rub_is_none_and_outside_the_sum() -> None:
    """REQ-3/REQ-5 (K2): пустая ячейка — NULL «мера не объявлена для строки», НЕ ноль;
    в Σ`cost_rub` не входит; при заявленной мере и всех пустых ячейках Σ = 0.00, не NULL."""
    rows = make_rows(4, GRAIN_SALES)  # row_no % 4 == 0 → cost_rub ""
    rows[2]["cost_rub"] = ""
    reader, parsed = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert parsed[2]["cost_rub"] is None
    assert parsed[3]["cost_rub"] is None
    filled = [row for row in parsed if row["cost_rub"] is not None]
    assert filled, "фикстура обязана давать и заполненные значения"
    assert reader.checksum_cost_rub == cost_rub_checksum(rows)


def test_sales_sums_declared_measures_only() -> None:
    """REQ-5: Σ`cost_rub` считается у sales; Σ`mass_fine_g` — нет (wire-None, ровно как
    balances); у прочих зерн Σ`cost_rub` не стартует вовсе."""
    rows = make_rows(5, GRAIN_SALES)
    reader, _ = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    qty = sum((Decimal(row["qty_pcs"]) for row in rows), Decimal(0))
    mass = sum((Decimal(row["mass_g"]) for row in rows), Decimal(0))
    assert reader.checksum_qty_pcs == qty
    assert reader.checksum_mass_g == mass
    assert reader.checksum_cost_rub == cost_rub_checksum(rows)
    assert reader.checksum_mass_fine_g is None

    other, _ = _read(_csv(make_rows(3, GRAIN_SUMMARY), GRAIN_SUMMARY), GRAIN_SUMMARY)
    assert other.checksum_cost_rub is None


def test_sales_non_empty_mass_fine_cell_is_rejected() -> None:
    """Wire-None (вариант (а) 01.12): НЕ-пустая `mass_fine_g` у sales — бито у источника
    (§6.2 ТЗ), ровно как у balances."""
    rows = make_rows(2, GRAIN_SALES)
    rows[1]["mass_fine_g"] = "1.500"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.row == 2
    assert exc.value.column == "mass_fine_g"


@pytest.mark.parametrize("column", ["channel", "dept_group"])
def test_sales_nullable_text_empty_cell_is_null(column: str) -> None:
    """NULL-политика веток 2–4: пустые `channel`/`dept_group` — NULL (K3–K5), не `''`."""
    rows = make_rows(3, GRAIN_SALES)  # row_no % 3 == 0 → ветка 2–4
    rows[0][column] = ""
    _, parsed = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert parsed[0][column] is None
    filled = [row for row in parsed if row[column] is not None]
    assert filled, "фикстура обязана давать и заполненные значения"


def test_sales_channel_is_still_required_for_other_grains() -> None:
    """REQ-1 (регресс): обязательность `channel` снята ТОЛЬКО у sales — у summary пустой
    канал по-прежнему отказ."""
    rows = make_rows(2, GRAIN_SUMMARY)
    rows[0]["channel"] = ""
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SUMMARY), GRAIN_SUMMARY)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "channel"


def test_sales_dept_group_over_limit_is_rejected() -> None:
    """Непустое `dept_group` — не длиннее 30 (TEXT_LIMITS), как прочие тексты."""
    rows = make_rows(1, GRAIN_SALES)
    rows[0]["dept_group"] = "С" * 31
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "dept_group"


def test_sales_contractor_ref_is_32_hex_sentinel_or_value() -> None:
    """Сентинел 32 нуля — законный пустой контрагент (K5); мусор — отказ."""
    rows = make_rows(2, GRAIN_SALES)
    rows[0]["contractor_ref"] = "0" * 32
    _, parsed = _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert parsed[0]["contractor_ref"] == bytes(16)

    rows[0]["contractor_ref"] = "zz"
    with pytest.raises(CaptureRejectedError) as exc:
        _read(_csv(rows, GRAIN_SALES), GRAIN_SALES)
    assert exc.value.code == "row_invalid"
    assert exc.value.column == "contractor_ref"


def test_sales_rows_carry_absent_fields_as_explicit_none() -> None:
    """Ровная раскладка (REQ-1): absent-поля прочих зерн — явные NULL-ключи, включая
    `cost_rub` у НЕ-sales."""
    _, parsed = _read(_csv(make_rows(2, GRAIN_SALES), GRAIN_SALES), GRAIN_SALES)
    for row in parsed:
        assert row["request_ref"] is None
        assert row["plan_type_name"] is None
        assert row["warehouse_ref"] is None
        assert row["wh_type"] is None
        assert row["wh_type_rest"] is None
