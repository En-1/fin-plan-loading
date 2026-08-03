# Quickstart — F5: сверка загруженного плана с источником

**Feature**: 004-sverka-s-istochnikom | **Date**: 2026-08-03

## 1. Загрузить план, затем сверить тем же файлом (развёрнутый контур)

```bash
curl -s -X POST "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/load" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@ФинПланГод26.xlsx" -F "year=2026" -F "plan_kind=Годовой"
# → {"load_batch_id": 3, "row_count": 420, ...}

curl -s -X POST "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/reconcile" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@ФинПланГод26.xlsx" -F "load_batch_id=3"
# → {"status": "match" | "discrepancies_found", "row_discrepancies": [...], "aggregate_checks": [...]}
```

`year`/`plan_kind` при сверке не передаются — берутся из записи `load_batch_id=3`. Полный контракт —
[contracts/reconcile-endpoint-v1.md](contracts/reconcile-endpoint-v1.md).

## 2. Прочитать отчёт

- `status = "match"` — источник и текущая версия регистра согласованы, никаких дальнейших действий.
- `row_discrepancies` — точные координаты (лист/строка/столбец) + кортеж измерений; `value_mismatch`
  требует объяснения (искажение при загрузке или файл поменяли после загрузки), `missing_in_registry`
  — либо кортеж не загрузился, либо более новая загрузка его перекрыла (см. edge case spec.md).
- `aggregate_checks` — все проверенные контрольные суммы; `within_tolerance = false` — единственный
  сигнал реальной ошибки среди них; `true` — записано в отчёт, но не влияет на `status`, если нет
  других расхождений.

## 3. Локальные проверки (docker на хосте недоступен, как в F3/F4)

venv с пиннутыми версиями CI:

```bash
python -m venv .venv-ci && .venv-ci/Scripts/python -m pip install -r requirements-dev.txt greenlet
```

```bash
.venv-ci/Scripts/python -m ruff check src tests
```

```bash
.venv-ci/Scripts/python -m pytest -q
```

В контейнере (когда docker доступен) — как в `CLAUDE.md`:

```bash
docker compose -f docker-compose.dev.yml exec app pytest -q
```

## 4. Чистая логика без HTTP/БД — для быстрой проверки формулы допуска

```python
from decimal import Decimal
from app.planning.reconciliation import tolerance

assert tolerance(3) == Decimal("0.01")     # минимум
assert tolerance(420) == Decimal("2.10")   # 0.005 × 420
```
