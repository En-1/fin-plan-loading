# Quickstart: проверка регистра захвата

**Фича**: `008-registr-zahvata-vyborki` | **Дата**: 2026-08-15

Как убедиться, что F8.1 работает — сначала локально (без БД и без контура), затем на развёрнутом
контуре.

---

## 1. Локальные проверки (без контейнеров)

Контейнеры на этом хосте агенту недоступны, поэтому проверки идут в изолированном venv с
**пиннутыми версиями CI** — иначе дефекты, зависящие от версии, маскируются (так уже было с
`server_default` в F2: на 2.0.51 скобки добавлялись автоматически, на 2.0.36 — нет).

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt -r requirements-dev.txt
```

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check src tests
```

Нагрузочный тест помечен маркером и по умолчанию пропускается:

```bash
.venv/Scripts/python.exe -m pytest -q -m slow tests/test_capture_load_volume.py
```

Проверка миграции кросс-диалектно (`upgrade → downgrade → upgrade` на SQLite) выполняется тестом
`tests/test_migration_0004_capture.py` и отдельного запуска не требует.

> ⚠️ Ни один локальный замер **не** доказывает поведения MS SQL: в SQLite нет ни сети, ни предела в
> 2099 параметров на запрос, ни журнала транзакций. Локально проверяется, что путь не разваливается
> на объёме; скорость берётся с контура (§3).

## 2. Что должно получиться в тестах

| Проверка | Ожидание |
|---|---|
| публикация `summary` ~900 строк | `201`, ответ несёт `capture_id`, `row_count`, `created: true` |
| повтор той же публикации | `200`, **тот же** `capture_id`, версий по-прежнему одна |
| другое содержимое на тот же `(as_of, grain)` | `409`, регистр не изменился |
| битый gzip / неверный заголовок / переставленные колонки | `422`, ноль записей |
| неизвестная гранулярность | `422`, ноль записей |
| `row_count` в `meta` ≠ числу строк | `422` (не `409`) |
| контрольные суммы не сошлись при первичной публикации | `422` |
| нечисловая мера, отрицательная мера | `422` с номером строки и именем колонки |
| неизвестный `analytic_group_code` | `201`, код в `unknown_analytic_group_codes` |
| неизвестный `source_code` | `201` — перечень источников не наш |
| обрыв на середине | версия не появляется; повтор проходит |
| без токена / токен без `fin_plan` | `401` / `403` |
| чтение страниц | объединение страниц = отправленный набор **построчно** |

После **каждого** отказа тест сверяет, что число версий и число строк не изменилось. Это то же
правило, которым закрывались тринадцать негативных сценариев `plan-output/load`.

## 3. Проверка на развёрнутом контуре (после деплоя)

Выполняет планирующий чат. Токен — через `POST /api/v1/fin-plan/auth/login` (email + пароль
сервисной учётной записи из защищённого окружения; в репозитории их нет).

```bash
curl -s -X POST https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/capture/load \
  -H "Authorization: Bearer $TOKEN" \
  -F "meta=@meta.json;type=application/json" \
  -F "rows=@rows.csv.gz;type=application/gzip"
```

```bash
curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/capture/batches?grain=summary&limit=1" \
  -H "Authorization: Bearer $TOKEN"
```

```bash
curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/capture/batches/rows?capture_id=17&limit=100&offset=0" \
  -H "Authorization: Bearer $TOKEN"
```

**Сверка состояния** — через read-only MCP `mssql`: `alembic_version = 0004_capture_register`; типы
`capture_batch.as_of` = `datetime2(6)`, `capture_row.request_ref` = `binary(16)`, меры =
`numeric(18,3)`; `UNIQUE(as_of, grain)` на месте; FK `capture_row → capture_batch` есть, FK на
`dict_analytic_group` **нет**; в `load_batch` появились nullable `capture_id` и `mapping_version`, а
существующие 7+ версий плана целы.

**Опционально, после проверки редакции сервера** — сжатие страниц (рекомендация ТЗ, редакция 3;
в миграцию не включено, потому что во всех редакциях доступно лишь с SQL Server 2016 SP1, а падающая
миграция заблокировала бы деплой ради необязательной оптимизации):

```sql
ALTER TABLE capture_row REBUILD WITH (DATA_COMPRESSION = PAGE);
```

**Авторитетный замер SC-007** снимается здесь же: публикация `detail` на 50 000 и на 150 000 строк,
время от начала запроса до видимости версии. Результат записывается в `spec.md` (SC-007) и в
`contracts/capture-load-endpoint.md` §8. До этого замера цифра 10–30 с обязательством не является.

## 4. Порядок сдачи

1. `/speckit-implement` — реализация по `tasks.md`.
2. `/speckit-verify` (Opus) — независимая трасса REQ → код → проверка.
3. `/speckit-review` (Opus) — ревью diff перед фиксацией.
4. Коммит и push в `origin/main` форка.
5. Деплой и реальный прогон — планирующий чат (MR форк → upstream, ручной `deploy_prod`).
