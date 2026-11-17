# Quickstart — ручная проверка регистра объявленных входов (Phase 1)

**Фича**: 019-declared-inputs · **Дата**: 2026-11-17

Сценарий тестового контура (не боевого): руками подтвердить то, что закрыто автотестами.
Токен берётся как у остальных защищённых ресурсов (JWT `retail_users`, claim `fin_plan`).

## 0. Предусловия

```bash
# venv с пиннутыми версиями CI; приложение миграции при старте не накатывает (П2)
alembic upgrade head          # → 0013_declared_inputs
pytest -q                     # весь набор зелёный, число зафиксировано
ruff check src tests          # чист
```

Нужны живые операнды: слепок `capture_id` (любого зерна) и версия плана `load_batch.id`
(например, из `GET /capture/batches?limit=1` и `GET /plan-output/…` или прямым SQL).

## 1. Объявить корректировку

```bash
curl -s -X POST "$API/api/v1/fin-plan/declared-inputs/load" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{
    "client_ref": "qs-2026-11-17-001",
    "rows": [{"period": "2026-12-01", "request_period": "2026-12-01",
              "direction_code": "<код направления>", "analytic_group_code": "00001",
              "mass_g": "1500.000", "origin": "manual",
              "capture_id": <N>, "load_batch_id": <M>,
              "external_ref": "письмо №58"}]}'
```

→ 200, `created: true`, `batch_id` запомнить. Повтор того же тела → 200, `created: false`,
новых версий нет (`GET /declared-inputs/batches`).

## 2. Отрицательные пути (каждый — регистр нетронут)

- тот же `client_ref`, другое `mass_g` → 409 `client_ref_conflict`;
- `capture_id` старше свежего слепка того же зерна → 409 `stale_basis` + свежие операнды;
- `capture_id` = 999999 → 422; `direction_code` = «Нет такого» → 422; `mass_g` = "-1.000"
  → 422; `period` = "2026-12-15" → 422; пустой `rows` → 422;
- дубль полного ключа внутри пачки → 422.

## 3. Перенос, вторая правка, откат

- перенос: `period=2026-12-01`, `request_period=2026-11-01` → принят; в
  `GET /declared-inputs/current` перенос и корректировка — разные строки полного ключа;
- вторая правка того же ключа (новый `client_ref`): `current` отдаёт последнюю, `audit` —
  обе, `old_mass_g` второй = массе первой;
- откат: `reverts_batch_id=<batch первой правки>`, `mass_g` прежний → `current` вернулся,
  история цела.

## 4. Миграция туда-обратно

```bash
alembic downgrade -1   # при пустом регистре — ок
alembic upgrade head   # обратно
alembic downgrade -1   # при живых строках — RuntimeError ДО DDL (защита канона 0011)
```
