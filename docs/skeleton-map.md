# Карта скелета fin-plan (Фаза 0 — разведка)

> Снято при планировании загрузчика планов. Источники: чтение кода (Read/Grep/Glob)
> и снимок схемы БД через MCP read-only (`fin_plan_ro` → `app_fin_plan_db` на `SRV-DEV`,
> MS SQL Server 2019). Даты/значения секретов не фиксируются — только имена.
>
> **Главный вывод:** несмотря на имя репозитория `fin-plan-loading`/`-loader`, логики
> **загрузки Excel в коде НЕТ**. Сервис сегодня — CRUD-заготовка справочников master-data.
> Загрузка из Excel + сверка — это то, что предстоит спроектировать (Фаза 2), а не то,
> что уже есть.

## 1. Стек и структура

- **Язык/рантайм:** Python `>=3.12` (`pyproject.toml:5`), ruff+mypy target py312.
- **Фреймворк:** FastAPI 0.115 + uvicorn 0.32; pydantic 2.9 / pydantic-settings 2.6
  (`requirements.txt`).
- **ORM/драйвер:** SQLAlchemy 2.0 (async) + aioodbc (рантайм приложения) / pyodbc
  (alembic, синхронно); alembic 1.13.
- **Прочее:** httpx (прокси-логин), python-jose[cryptography] RS256 (JWT),
  python-multipart (form-login), structlog.
- **Структура:**
  - `src/app/` — FastAPI: `main.py`, `config.py`, `auth.py`, `dictionaries_meta.py`,
    `routers/{health,auth_proxy,dictionaries}.py`. `PYTHONPATH=src`.
  - `src/db/` — SQLAlchemy: `models.py`, `session.py`.
  - `migrations/` — alembic (`env.py`, `versions/0001_initial_dictionaries.py`).
  - `web/` — React SPA (Vite, TS), собирается в `web/dist` и монтируется сервисом.
  - `tests/` — pytest на in-memory SQLite (реальный MSSQL для тестов не нужен).

## 2. Точки входа и endpoints

- `FastAPI(title="fin-plan", version="0.1.0")` — `src/app/main.py:31`.
- Префикс API: `API_PREFIX = "/api/v1/fin-plan"` — `main.py:41`.
- Роутеры (`main.py:44-55`): `health` (без префикса, без auth), `auth_proxy` (API-префикс),
  `dictionaries` (префикс `/dictionaries`, **гард на уровне роутера**
  `dependencies=[Depends(current_user)]`).
- SPA из `web/dist` монтируется поверх, с history-fallback на `index.html` (`main.py:71-98`).

| Метод + путь | Назначение | Где |
|---|---|---|
| `GET /healthz` | liveness, всегда 200 | `routers/health.py:21` |
| `GET /readyz` | readiness: `SELECT 1` + наличие JWT-ключа, иначе 503 | `health.py:27` |
| `GET /version` | version / git_sha / build_time | `health.py:57` |
| `POST /api/v1/fin-plan/auth/login` | прокси в retail_users (503 если BASE_URL пуст) | `auth_proxy.py:26` |
| `GET .../auth/me`, `POST .../auth/logout` | сессия | `auth_proxy.py:55,66` |
| `GET /dictionaries/meta` | реестр справочников для UI/API | `dictionaries.py:87` |
| `GET /dictionaries/{name}` | список (поиск `q`, limit/offset) | `dictionaries.py:93` |
| `POST /dictionaries/{name}` | создать (201) | `dictionaries.py:132` |
| `PUT /dictionaries/{name}/{id}` | обновить | `dictionaries.py:155` |
| `DELETE /dictionaries/{name}/{id}` | удалить (204) | `dictionaries.py:185` |

**Точки загрузки Excel нет** (искал `openpyxl|pandas|xlsx|UploadFile|File(|multipart|read_excel|load_workbook`).
Запись в БД сегодня — только через ручной CRUD справочников.

## 3. Write-доступ к БД

- **Коннект:** `create_async_engine` с `pool_pre_ping=True` (`src/db/session.py:46-63`);
  `_coerce_async_url` приводит `mssql+pyodbc → mssql+aioodbc` для приложения
  (`session.py:28-43`), alembic делает обратное (`migrations/env.py:25-31`).
- **Сессии/транзакции:** `async_sessionmaker(expire_on_commit=False)`, `get_session()` как
  FastAPI-dependency; `commit`/`rollback` — явно в хендлерах (`dictionaries.py:143-177`).
- **Креды:** единственная переменная **`DATABASE_URL`** (`config.py:20`). Значения — из
  env/CI, в репозитории нет (принцип П3 в CLAUDE.md).
- **Разделение прав на уровне СУБД** (`scripts/init-db.sql:31-77`):
  - `fin_plan_app` — `db_owner`: пишет и катит миграции. Приложение всегда под ним.
  - `fin_plan_ro` — `db_datareader` + **`db_denydatawriter`** (запись запрещена явно,
    DENY > GRANT). Именно этот аккаунт используется потребителями через MCP-RO.
- **Миграции:** схему меняет только alembic; приложение при старте миграции **не** катит
  (compose-профиль `migrate` → `alembic upgrade head`). Текущая версия в БД: `0001_initial`.

## 4. Схема БД сейчас (снимок MCP-RO)

Три справочника master-data + служебная `alembic_version`. Единый паттерн, **FK нет**
(`parent_code` — это строка, не внешний ключ). У каждого справочника: PK `id` (int,
identity), уникальный индекс `uq_dict_*_code` по `code` (натуральный бизнес-ключ) +
неуникальный `ix_dict_*_code`, `is_active BIT default 1`, `created_at`/`updated_at`
`datetime default getdate()`. Все текстовые поля — NVARCHAR (Unicode, русский текст).

| Таблица | Поля (сверх общих) | Ключ |
|---|---|---|
| `dict_cfo` | `code` NVARCHAR(50), `name` NVARCHAR(255), `parent_code` NVARCHAR(50) NULL | uq по `code` |
| `dict_budget_item` | `code` NVARCHAR(50), `name` NVARCHAR(255), `kind` NVARCHAR(20) default `'expense'`, `group_name` NVARCHAR(255) NULL | uq по `code` |
| `dict_currency` | `code` NVARCHAR(3), `name` NVARCHAR(255), `symbol` NVARCHAR(10) NULL | uq по `code` |

**Наполнение сейчас: 0 строк во всех трёх** — данные ещё не загружались (greenfield для загрузки).

ORM-модели повторяют схему: `Cfo`/`BudgetItem`/`Currency` + `TimestampMixin`
(`src/db/models.py:36-71`). Реестр `DICTIONARIES` в `src/app/dictionaries_meta.py:53-106`
описывает поля/типы/подписи/required для API и UI (`meta_payload()`); валидация CRUD
(`_clean_payload`) опирается на него.

**Переиспользуем при проектировании загрузки:** `code` как идемпотентный ключ upsert,
`is_active` для мягкого вывода из оборота, `updated_at` для аудита, реестр
`dictionaries_meta` как контракт полей. **Кандидаты на добавление (обосновать в Фазе 2):**
таблица/поля аудита загрузки (батч, источник, кто/когда), версия загрузки.

## 5. Деплой и CI

- **Контур:** co-located GitLab runner (тег `int_service`), без Container Registry и без
  DinD; образ собирается на хостовом docker и сразу виден deploy-job (`.gitlab-ci.yml:1-15`).
- **Стадии:** `check` → `build` → `deploy_prod` → `cleanup` (тестового контура нет).
  - `check` (`:52-71`): собирает `--target test`, гоняет `ruff check src tests`,
    `pytest -q`, `ci/lint_ci.py` (валидация самого CI-yaml). На MR/develop/main.
    **Это реальные проверки, не заглушки** — стек уже выбран.
  - `build` (`:77`): runtime-образ `:$SHA`/`:latest`, smoke реального контейнера до
    `healthy`. develop и main.
  - `deploy_prod` (`:214`): только `main`, `when: manual`; DSN собирается из частей
    `DB_HOST/NAME/USER/PASSWORD_PROD`; `migrate` (alembic upgrade head) → `compose up -d app`
    → ожидание health → проверка роутера в Traefik.
- **Домен:** `https://$CI_PROJECT_NAME.$PUBLIC_BASE_DOMAIN`,
  `PUBLIC_BASE_DOMAIN=srv-services.darlok.ru` → **`https://fin-plan.srv-services.darlok.ru`**.
- **Healthcheck:** Docker/compose бьёт `/healthz` (liveness, от БД не зависит);
  `/readyz` (SELECT 1 + JWT-ключ) — для ручной/внешней проверки, в docker-healthcheck не
  используется. `Dockerfile` multi-stage: builder → frontend(node:20) → runtime
  (python:3.12-slim + msodbcsql18, non-root) → test.

## 6. Тесты

`tests/` на in-memory SQLite (StaticPool), RSA-пара + `make_token()` для RS256, override
`get_session`. Покрыто: CRUD справочников + 409/422/404, auth (401/403, JWKS-режим, кеш/refresh),
преобразования DB-URL. **Не покрыто:** сеть retail_users, SPA-монтирование, миграции против MSSQL.
Golden-master на write-payload загрузки — предстоит (Фаза 2, высокий риск).

## 7. Открытые вопросы для архитектора — ЗАКРЫТО 2026-09-18

Восемь вопросов этого раздела задавались в Фазе 0, когда сервис был CRUD-заготовкой трёх справочников
master-data (`dict_cfo`, `dict_budget_item`, `dict_currency`). **Все закрыты реализацией**, и держать их
как «открытые» вредно: следующее окно примет отменённый вопрос за действующий.

Куда делись ответы:

| Вопрос Фазы 0 | Где закрыт |
|---|---|
| формат Excel-источника, точка загрузки | F3/F7 — `POST /plan-output/load`, две раскладки, с F11.1 обе плоские |
| семантика upsert по `code`, защита от тихой деактивации | снята моделью: загрузка **добавляет** версию, текущий план — `max(loaded_at)` |
| аудит и версионирование загрузки, откат | `load_batch` (F4), удаление версии (F10), ретенция захвата (F8.2) |
| `parent_code` в `dict_cfo` | вне скоупа: три legacy-справочника к плану выпуска не относятся |
| контракт для сторонних потребителей | [consumer-guide.md](consumer-guide.md) + `register-contract.md`, сейчас v1.5.0 |
| «появятся ли регистры вместо master-data» | **да, и это стало сутью сервиса**: регистр плана выпуска и регистр захвата |
| расхождение имени репозитория и кода | подтверждено: загрузчик — действительно скоуп этого сервиса |

**Чем сервис стал.** Главный вывод шапки («логики загрузки в коде НЕТ, сервис — CRUD-заготовка
master-data») верен **только для Фазы 0** и на 2026-09-18 не описывает ничего. Сегодня это:

- **провайдер данных** — регистр плана выпуска (6 измерений, пять мер) и регистр захвата
  (неизменяемые слепки ФинПлана), со стабильным версионируемым контрактом;
- **приложение оператора** — SPA внутри сервиса (ADR-0003), и с Э2 оператор становится источником
  изменений (ADR-0004, ADR-0005). Ручной ввод живёт здесь и нигде больше;
- **единственный путь записи** в `app_fin_plan_db`; общая БД — путь чтения потребителей, не шина обмена.

Действующее состояние — [roadmap.md](roadmap.md), «Статус реализации»; что открыто —
[process/planning-handoff.md](process/planning-handoff.md), §7. Разделы 1–6 этой карты остаются
полезными как снимок скелета, но **датированы Фазой 0** и схему давно не описывают: снимок схемы —
[db-schema-dump.md](db-schema-dump.md).
