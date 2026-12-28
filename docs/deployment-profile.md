# Профиль выкладки: fin-plan

## Контуры

| Контур | Адрес | БД | Назначение |
|---|---|---|---|
| local | `http://localhost:8080` | `app_fin_plan_db` на dev MSSQL `10.0.3.74` | разработка |
| prod | `https://fin-plan.${PUBLIC_BASE_DOMAIN}` | `app_fin_plan_db`, URL из `DATABASE_URL_PROD` | эксплуатация |

Отдельного тестового контура нет: ветка `develop` проходит `check` + `build`,
деплой выполняется только с `main` и только вручную.

## Схема развёртывания

Внутренний контур: **co-located runner** с тегом `int_service` стоит на той же
машине, где работает сервис, и имеет доступ к хостовому docker-сокету.
Container Registry не используется — образ собирается локально и сразу виден
job-у деплоя. DinD на этом раннере не работает (сокет уже занят), поэтому в CI
его нет.

Внешний трафик терминирует **Traefik** во внешней docker-сети `web`.
Портов наружу контейнер не публикует. Маршрут задаётся метками в
`docker-compose.yml` и параметризован: `Host = ${CI_PROJECT_NAME}.${PUBLIC_BASE_DOMAIN}`.

```
GitLab CI (int_service runner)
  check  → ruff + pytest в test-стадии образа
  build  → fin-plan:$SHA (+latest), запуск контейнера, ожидание healthy
  deploy → .env из CI Variables → migrate (alembic) → compose up → health + Traefik
```

## Контейнеры

| Сервис | Команда | Когда |
|---|---|---|
| `app` | `uvicorn app.main:app --host 0.0.0.0 --port 8080` | постоянно, `restart: unless-stopped` |
| `migrate` | `alembic upgrade head` | одноразово перед `up`, профиль `migrate` |

Приложение схему **не** накатывает — это ответственность `migrate`.

## Переменные CI/CD

Задаются в GitLab: Settings → CI/CD → Variables.

### Подключение к БД (переменные проекта)

Строка подключения собирается в CI из частей, а не хранится целиком. Причина:
GitLab маскирует только значения из алфавита base64 плюс `@ : . ~`, а символы
`?` и `&` из query-строки DSN делают маскирование невозможным — полный URL
пришлось бы хранить открытым, и пароль попал бы в лог при любом `set -x`.
Отдельная переменная с паролем маскируется штатно.

| Переменная | Protected | Masked | Значение |
|---|---|---|---|
| `DB_HOST_PROD` | да | нет | `10.0.3.74:1433` |
| `DB_NAME_PROD` | да | нет | `app_fin_plan_db` |
| `DB_USER_PROD` | да | нет | `fin_plan_app` |
| `DB_PASSWORD_PROD` | да | **да** | пароль `fin_plan_app` |

Итоговый `DATABASE_URL` формируется в job-е `deploy_prod`:

```
mssql+pyodbc://${DB_USER}:${DB_PASSWORD}@${DB_HOST}/${DB_NAME}?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes
```

Пароль генерируется URL-safe (буквы и цифры), поэтому percent-encoding не нужен
и он проходит правила маскирования GitLab.

### Групповые переменные ai_dev (уже существуют)

| Переменная | Назначение |
|---|---|
| `PUBLIC_BASE_DOMAIN` | базовый домен публикации сервисов |
| `TRAEFIK_CERT_RESOLVER` | резолвер сертификатов Traefik (по умолчанию `letsencrypt`) |

### Механизм вставки публикации захвата (опциональная)

`CAPTURE_LOAD_WRITER` — положение переключателя пути записи `POST /capture/load` (F21,
`specs/039`): `fast_executemany` (по умолчанию, переменная может быть не задана) или
`insertmanyvalues` (прежний механизм — откат). Иное значение — сервис не стартует
(`ValidationError` с именем настройки). Смена требует рестарта. Применённое значение пишется
в строку журнала каждой публикации (`путь=…`, логгер `fin_plan.capture.writer`). В контейнер
на бой переменная попадает только через рендер `.env` в `render_env` (`.gitlab-ci.yml`);
строки `CAPTURE_LOAD_WRITER` там пока нет — до её добавления откат на бою переключателем
недоступен (`docs/backlog.md`, строка от 28.12).

### Собираются в CI, отдельной переменной не требуют

`RETAIL_USERS_BASE_URL` и `RETAIL_USERS_JWKS_URL` выводятся из
`PUBLIC_BASE_DOMAIN` (= `srv-services.darlok.ru`) в job-е `deploy_prod`, давая
`https://retail-users.srv-services.darlok.ru/.well-known/jwks.json`.

`RETAIL_USERS_SERVICE_CODE` зафиксирован как `fin_plan` — **через
подчёркивание**, в отличие от `CI_PROJECT_NAME` (`fin-plan`), который
используется для хоста и имени образа.

`.env` внутри job-а формируется под `umask 077` и в репозиторий не попадает.

## Наблюдаемость

Профиль — **basic**, с элементами standard.

| Эндпоинт | Есть | Что проверяет |
|---|---|---|
| `/healthz` | да | процесс жив; используется Docker HEALTHCHECK и CI |
| `/readyz` | да | доступность БД (`SELECT 1`) + настроен источник ключа JWT |
| `/version` | да | `version`, `git_sha`, `build_time` — SHA сборки виден на проде |
| `/metrics` | нет | добавить при переходе на профиль full |

Логи — в stdout/stderr, собираются docker-драйвером. Структурные JSON-логи
пока не подключены.

## Проверка после выкладки

Зелёный пайплайн не означает работающий сервис. CI дополнительно:

1. ждёт статус `healthy` у контейнера (не `compose ps`);
2. проверяет, что Traefik зарегистрировал роутер `fin-plan@docker`.

Ручная проверка:

```bash
curl -fsS https://fin-plan.${PUBLIC_BASE_DOMAIN}/healthz
curl -fsS https://fin-plan.${PUBLIC_BASE_DOMAIN}/version
```

## Откат

Registry нет, поэтому образ предыдущей версии может быть уже удалён с хоста.
Штатный откат — revert коммита в `main` и повторный ручной `deploy_prod`:
сборка детерминирована по SHA. Подробности — [runbooks/deploy.md](runbooks/deploy.md).
