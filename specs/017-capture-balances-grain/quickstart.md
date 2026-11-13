# Quickstart — ручная проверка приёма `balances` (Phase 1)

**Фича**: 017-capture-balances-grain · **Дата**: 2026-11-13

Сценарий для тестового контура (не боевого): подтвердить руками то, что закрыто автотестами,
на пути, максимально близком к проводу соседей. Живой прогон соседей (чистая версия
`20261112T060117`, `be02d1e5…`) — приёмка планирующего чата ПОСЛЕ их повторного publish, не
этого окна.

## 0. Предусловия

```bash
# venv с пиннутыми версиями CI; миграция накатывается отдельной командой (П2: приложение
# миграции при старте НЕ накатывает)
alembic upgrade head
pytest -q                 # весь набор зелёный, число зафиксировано
ruff check src tests      # чист
```

## 1. Опубликовать версию balances по образцу соседей

Собрать meta (ключей `mass_fine_g` в checksums НЕТ — мера не объявлена):

```json
{
  "as_of": "2026-11-12T06:01:17",
  "grain": "balances",
  "fingerprint": "be02d1e5000000000000000000000000000000000000000000000000000000ff",
  "row_count": 3,
  "checksums": { "qty_pcs": "4.000", "mass_g": "7.710", "row_count": "3" }
}
```

(третий ключ `row_count` в checksums — намеренно: посторонние ключи обязаны игнорироваться,
§8.1 ТЗ).

Строки — из `ФинПлан/docs/drafts/balances-rows-sample.csv` с ПУСТЫМИ ячейками `mass_fine_g`
(после их правки; файл соседей ещё несёт `0.000` — руками заменить на пустые, сценарий §3
проверяет и это). Сжать gzip, отправить:

```bash
curl -s -X POST "$BASE/api/v1/fin-plan/capture/load" \
  -H "Authorization: Bearer $TOKEN" \
  -F "meta=@meta.json;type=application/json" \
  -F "rows=@rows.csv.gz;type=application/gzip"
```

**Ожидание:** `201`, `"grain": "balances"`, `"status": "accepted"`,
`"checksums": {"qty_pcs": "4.000", "mass_g": "7.710", "mass_fine_g": null}` — NULL, не ноль.
Повтор той же командой → `200`, `"created": false`, тот же `capture_id` (тело не разбирается).

## 2. Прочитать принятое

```bash
curl -s "$BASE/api/v1/fin-plan/capture/batches/rows?grain=balances&limit=5" -H "Authorization: Bearer $TOKEN"
```

**Ожидание:** строка 2 («Пути») несёт `"wh_type_rest": null`, пустые ссылки —
`"00000000000000000000000000000000"`, `"mass_fine_g": null`; ключей `channel`/`analytic_*`/
`request_*`/`plan_*`/`cw_*` в строках НЕТ. Список версий с `?grain=balances` показывает версию.

## 3. Негативные проверки

1. Тот же набор с НЕ-пустой `mass_fine_g` (как файл соседей ДО их правки) → `422`, код
   `row_invalid`, координаты строки/колонки; регистр не изменился.
2. Заголовок с добавленной `channel` (или переставленной колонкой) → `422 header_mismatch`.
3. Другой `fingerprint` на ту же пару `(as_of, grain)` → `409 fingerprint_conflict`; тот же
   отпечаток, другая `row_count` → `409 checksum_conflict`.
4. Пустая ячейка `wh_type` → `422 row_invalid`; 31-символьный `wh_type` → `422 row_invalid`.

## 4. Ретенция

```bash
curl -s -X POST "$BASE/api/v1/fin-plan/capture/retention" -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{}'
```

**Ожидание:** сухой прогон (без `confirm`); `limits` несёт `{"summary": 60, "detail": 6,
"balances": 6}`; версии `summary`/`detail` в плане не зависят от глубины истории balances.

## 5. Откат схемы (по необходимости, тестовый контур)

```bash
alembic downgrade 0010_capture_mass_fine   # отказывает при живых версиях balances
alembic upgrade head
```
