# Contract — ресурс declared-inputs (REST, v1.0.0)

**Фича**: 019-declared-inputs · Префикс: `/api/v1/fin-plan/declared-inputs` · Гард:
`current_user` на роутере (П5), write — `RequiredUser`. Новый контракт, v1.0.0;
потребителей на бою нет — UI Э2 первый.

Общие правила:

- Коды отказа по содержимому — **422** (по стилю `capture`), дефект формы — 422 со
  структурой FastAPI `detail: [...]`.
- Масса — строкой с тремя знаками (`"1500.000"`): масштаб — часть контракта мер
  (правило golden у захвата).
- Даты — ISO (`2026-12-01`), всегда первый день месяца.
- Идемпотентность write — `client_ref` (обязателен в теле).

## 1. `POST /declared-inputs/load` — объявить пачку правок

Тело (JSON):

```json
{
  "client_ref": "ui-session-2026-11-17-1432-a1b2",
  "reverts_batch_id": 3,
  "rows": [
    {
      "period": "2026-12-01",
      "request_period": "2026-12-01",
      "direction_code": "Ювелирка",
      "analytic_group_code": "00001",
      "mass_g": "1500.000",
      "origin": "manual",
      "capture_id": 43,
      "load_batch_id": 12,
      "external_ref": "согласование в чате от 17.11, письмо №58"
    }
  ]
}
```

- `client_ref` — ключ отправки (UNIQUE): повтор тем же ключом идемпотентен; повтор с другим
  телом — `409 client_ref_conflict`.
- `reverts_batch_id` — NULLable, только у отката: версия, чья правка возвращается.
- `origin` — `manual` | `calculated`; Ш6.1 — `manual`.
- `external_ref` — опционально: пустая строка допустима (031/П.3 — основание не задано;
  фронт с 030 шлёт `""`). Длина — до 400 символов; хранится пустой строкой.

Ответы:

| Код | Случай | Тело |
|---|---|---|
| 200 | Принято | `{"batch_id": 4, "created": true, "row_count": 1, "loaded_at": "...", "loaded_by": "..."}` |
| 200 | Идемпотентный повтор | то же, `"created": false` |
| 409 `stale_basis` | Базис сменился | `{"detail": "...", "fresh_operands": {"capture": {...} \| null, "load_batch": {...} \| null}}` |
| 409 `client_ref_conflict` | Тот же ключ, другое тело | `{"detail": "..."}` |
| 422 | Содержимое не принято | доменная причина (пустая пачка, дубли ключа, справочник, мёртвый операнд, масса, периоды, origin, reverts) |

Гарантия: любой отказ — регистр нетронут (ни версии, ни строк, ни аудита).

## 2. `GET /declared-inputs/batches` — список версий

`?limit=10&offset=0` (`limit` 1..50). Свежие первыми.

```json
{"items": [{"batch_id": 4, "client_ref": "...", "row_count": 1, "status": "accepted",
            "loaded_at": "...", "loaded_by": "..."}], "total": 1, "limit": 10, "offset": 0}
```

## 3. `GET /declared-inputs/batches/rows` — строки версии

`?batch_id=4&limit=100&offset=0` (`limit` 1..1000). Порядок — `row_no`.

Строка: полный ключ, `mass_g`, `origin`, обе ссылки, `external_ref` (для экрана достаточно
без второго запроса к аудиту).

## 4. `GET /declared-inputs/current` — действующие значения

`?period=2026-12-01&direction_code=…&analytic_group_code=…&request_period=…` (все фильтры
опциональны; `limit` 1..1000, `offset`). Последняя правка каждого полного ключа:

```json
{"items": [{"period": "...", "request_period": "...", "direction_code": "...",
            "analytic_group_code": "...", "mass_g": "1500.000", "origin": "manual",
            "capture_id": 43, "load_batch_id": 12, "batch_id": 4,
            "loaded_at": "...", "loaded_by": "..."}], "total": 1, "limit": 100, "offset": 0}
```

Этого достаточно экрану Э2: кортеж, оси, мера, происхождение, операнды, автор/момент.

## 5. `GET /declared-inputs/audit` — аудит правок

`?period=…&direction_code=…&analytic_group_code=…&request_period=…&batch_id=…` (фильтры
опциональны; `limit` 1..1000, `offset`). Цепочка по полному ключу, свежие первыми:

```json
{"items": [{"batch_id": 4, "period": "...", "request_period": "...", "direction_code": "...",
            "analytic_group_code": "...", "old_mass_g": null, "new_mass_g": "1500.000",
            "external_ref": "письмо №58", "reverts_batch_id": null,
            "loaded_at": "...", "loaded_by": "..."}], "total": 1, "limit": 100, "offset": 0}
```

`old_mass_g: null` = первая правка ключа (не ноль). Откат виден парой записей и
`reverts_batch_id`.
