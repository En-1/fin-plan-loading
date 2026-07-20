# Runbook: выкладка fin-plan

## Штатная выкладка

1. Изменения влиты в `develop` через MR, пайплайн `check` + `build` зелёный.
2. MR `develop` → `main`, ревью пройдено.
3. В пайплайне `main` запустить job **`deploy_prod`** вручную
   (GitLab → CI/CD → Pipelines → ▶ на `deploy_prod`).
4. Job сам: соберёт `.env` из CI-переменных → выполнит `alembic upgrade head`
   в одноразовом контейнере `migrate` → поднимет `app` → дождётся `healthy` →
   проверит роутер в Traefik.
5. Проверить руками:

```bash
curl -fsS https://fin-plan.${PUBLIC_BASE_DOMAIN}/healthz   # {"status":"ok"}
curl -fsS https://fin-plan.${PUBLIC_BASE_DOMAIN}/readyz    # {"status":"ready"...}
curl -fsS https://fin-plan.${PUBLIC_BASE_DOMAIN}/version   # git_sha == задеплоенный SHA
```

`/version` должен вернуть SHA того коммита, который выкладывали. Если там
`unknown` или чужой SHA — выложился не тот образ.

## Первая выкладка: что должно быть сделано заранее

- [ ] БД `app_fin_plan_db` существует, выполнен `scripts/init-db.sql`
      (логины `fin_plan_app` и `fin_plan_ro`).
- [ ] В GitLab заданы `DB_HOST_PROD`, `DB_NAME_PROD`, `DB_USER_PROD` (Protected)
      и `DB_PASSWORD_PROD` (Protected + Masked).
- [ ] Групповые `PUBLIC_BASE_DOMAIN` и `TRAEFIK_CERT_RESOLVER` доступны проекту.
- [ ] **Сервис заведён в `retail_users`** под кодом `fin_plan` (подчёркивание!),
      сотрудникам выдан доступ. Без этого вход даёт `403` при исправном сервисе.
- [ ] Существует внешняя docker-сеть `web` (CI создаёт её идемпотентно).

## Откат

Container Registry не используется, поэтому образ предыдущей версии мог быть
удалён с хоста сборщиком мусора. Штатный путь:

1. `git revert <плохой-коммит>` в `main` (через MR).
2. Запустить `deploy_prod` на новом пайплайне.

Сборка детерминирована по SHA, поэтому результат воспроизводится. Если образ
предыдущей версии ещё жив на хосте, можно быстрее:

```bash
TAG=<старый-short-sha> docker compose up -d --force-recreate app
```

⚠️ Откат **не откатывает миграции БД**. Если в выкладке была необратимая
миграция, сначала оцените, совместима ли старая версия кода с новой схемой.

## Типовые сбои

### Пайплайн упал с «не заданы обязательные CI/CD переменные»

Так и задумано: проверка стоит до деплоя, чтобы не ловить стектрейс драйвера БД
внутри контейнера. Заполните названные переменные в Settings → CI/CD → Variables.

### Контейнер не становится `healthy`

```bash
docker compose logs app --tail 100
```

Частые причины: неверный `DATABASE_URL`, недоступен `10.0.3.74:1433`,
не установлен ODBC-драйвер (в штатном образе установлен).
Помните: `/healthz` от БД **не** зависит — если он не отвечает, процесс не
стартовал вовсе; проблемы с БД видны в `/readyz`.

### Сервис отвечает, но снаружи 404

Traefik не подхватил роутер. Проверить:

```bash
docker inspect <container> --format '{{json .Config.Labels}}'
docker network inspect web | grep fin-plan
wget -qO- http://127.0.0.1:8080/api/http/routers/fin-plan@docker
```

Обычно причина — контейнер не в сети `web` или пустая `PUBLIC_BASE_DOMAIN`
(Compose молча подставляет пустую строку и делает нерабочий Host-матч).

### `/readyz` отдаёт 503

В теле ответа есть разбивка по проверкам:

- `db: fail ...` — недоступна БД или неверные учётные данные;
- `jwt_key: fail ...` — не задан ни `RETAIL_USERS_JWKS_URL`, ни
  `RETAIL_USERS_JWT_PUBLIC_KEY`.

### Пользователь получает 403 при верном пароле

Токен валиден, но в claim `services` нет `fin_plan`. Это настройка на стороне
`retail_users`, а не сервиса — выдайте пользователю доступ к сервису.

Проверьте написание: код сервиса — `fin_plan` **через подчёркивание**, тогда как
репозиторий, образ и поддомен — `fin-plan` через дефис. Расшифровать полученный
токен и посмотреть claim можно так:

```bash
# вторая часть JWT — payload в base64url
echo '<токен>' | cut -d. -f2 | base64 -d 2>/dev/null | python3 -m json.tool
```

## Чистка места на раннере

Job `cleanup_runner` (manual) удаляет старые контейнеры, образы, кеш сборки и
неиспользуемые сети. После обычных job-ов автоматически остаются последние
`KEEP_LAST_IMAGES` (по умолчанию 3) образов сервиса.
