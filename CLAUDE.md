# CLAUDE.md — инструкции агента для fin-plan

Главный файл правил для Claude Code в этом репозитории. Читается первым.
Стандарт разработки: <http://gitlab.karatov.co/ai_dev/standarts.git>.

## О сервисе

`fin-plan` — управление финансовым планом. Текущее состояние — заготовка:
авторизация через `retail_users`, выход из сессии и раздел «Справочники».
Подробности — [docs/project-profile.md](docs/project-profile.md).

## Принципы, которые нельзя нарушать

- **П1. Пользователи и пароли — в `retail_users`.** Сервис только проверяет JWT.
  Не создавать локальную таблицу пользователей, не добавлять хеширование паролей.
  См. [ADR-0001](docs/adr/0001-identity-retail-users.md).
- **П2. Одна БД на сервис.** `app_fin_plan_db` на MS SQL. Схему меняет только
  alembic; приложение при старте миграции не накатывает.
- **П3. Секретов в репозитории нет.** Ни реальных, ни «примерных, но рабочих».
- **П4. Весь код — под `src/`**, тесты — в `tests/`. В корне только конфиги.
- **П5. Новый эндпоинт защищён по умолчанию.** Гард навешен на роутер
  (`dependencies=[Depends(current_user)]`). Открывать эндпоинт наружу — только
  осознанно и с обоснованием в MR.
- **П6. Без спецификации не пишем код.** Сначала `specs/`, потом реализация.

## Порядок работы (SDD)

`/speckit-specify` → `/speckit-clarify` → `/speckit-plan` → `/speckit-tasks`
→ `/speckit-implement` → `/speckit-git-commit`.

В Phase 0 плана (`research.md`) обязательно проверить каталог сервисов — не
реализуется ли нужная возможность где-то ещё.

Скиллы установлены в `.claude/skills/` (speckit-конвейер + гейты `speckit-verify`,
`speckit-review` + мост `gitlab-issue`). SDD-артефакты — в `specs/NNN-<краткое-имя>/`;
scaffolding spec-kit — в `.specify/` (шаблоны, скрипты, `memory/constitution.md`).

## Оркестрация агентов

**Одно окно = одна фича.** Вы говорите с оркестратором (главной сессией) слэш-командами
`/speckit-*`; проверяющих субагентов запускают скилы-гейты — по имени звать не нужно.
Субагенты установлены в `.claude/agents/` (локально, не коммитятся — см. `.gitignore`):

| Агент | Роль | Как запускается |
|---|---|---|
| `explorer` | read-only разведка кода, карта `путь:строка` | назвать явно: «пусть explorer покажет, где …» |
| `verifier` | независимая проверка изменения vs spec (трасса REQ→код→проверка) | гейтом `/speckit-verify` |
| `code-reviewer` | ревью diff перед MR (баги/безопасность/принципы) | гейтом `/speckit-review` |

- У проверяющих нет `Edit`/`Write` — код правит только `/speckit-implement`, не гейты.
- Порядок перед MR: `/speckit-implement` → `/speckit-verify` → `/speckit-review` → MR.
- Хук `guard-src` блокирует правки `src/` без активной задачи (снимается `/speckit-specify`);
  `secret-scan` не пускает секреты в коммит. Настройка — `.claude/settings.json`.
- Модель по риску шага: `[=]`-механика → Sonnet; `[Δ]`-изменение расчёта/поведения/схемы
  и планирование → Opus. Гейты для критичных проектов пиновать на Opus.

## Планирование и роадмап

Перед реализацией — планировочный слой (ведётся в форке, коммитится в `origin/main`):

1. **`/speckit-constitution`** → `.specify/memory/constitution.md` — принципы сервиса
   как провайдера master-data: схема справочников/регистров — это **контракт** для
   нескольких потребителей (ФинПлан + сторонние); стабильно, версионируемо, ломающие
   изменения — осознанно и с уведомлением. Запись в БД — только через этот сервис;
   read-путь потребителей — MCP read-only. Write-safety: транзакционно, идемпотентно
   (upsert по `code`), с аудитом/версионированием загрузки и откатом, без тихой перезаписи.
2. **`docs/roadmap.md`** — эпик → фичи с маркерами риска и зависимостями:
   `[=]` — поведение-сохраняющая механика (парсинг, конфиг, тесты); `[Δ]` — изменение
   схемы/поведения (миграции, запись в БД) — высокий риск, требует golden-master на
   write-payload и явного отката.
3. **task-spec** на первый этап (модель данных / схема справочников) по
   [`templates/task-spec.md`](templates/task-spec.md) — вход в `/speckit-specify`.

Стек фиксируется скелетом (Python/FastAPI/SQLAlchemy/alembic — см.
[docs/skeleton-map.md](docs/skeleton-map.md)); при неоднозначности — на `/speckit-plan`.

## Команды проверки

Всё гоняем в контейнере, на хост ничего не ставим:

```bash
docker compose -f docker-compose.dev.yml exec app pytest -q
docker compose -f docker-compose.dev.yml exec app ruff check src tests
docker compose -f docker-compose.dev.yml --profile migrate run --rm migrate
```

Перед коммитом обязаны проходить и линтер, и тесты.

## Коммиты и ветки

- Ветки: `feature/<имя>` и `fix/<имя>` от `develop`; `hotfix/<имя>` от `main`.
- Сообщения: `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`
  (допустим scope: `fix(ci): ...`).
- Перед коммитом показать `git status --short`, объяснить `git diff`,
  добавить в stage **только** файлы текущей задачи.
- **Прямой push в `main` и `develop` запрещён** — только через MR.
- После успешного push вывести строку:
  `Создайте запрос на слияние и дождитесь проверки архитектора.`

## Как устроен код

| Что | Где |
|---|---|
| Проверка JWT, `CurrentUser`, `RequiredUser` | `src/app/auth.py` |
| Прокси-логин, `/auth/me`, `/auth/logout` | `src/app/routers/auth_proxy.py` |
| Настройки (pydantic-settings) | `src/app/config.py` |
| Реестр справочников (мета для API и UI) | `src/app/dictionaries_meta.py` |
| CRUD справочников | `src/app/routers/dictionaries.py` |
| Приём захвата ФинПлана (разбор, запись, чтение) | `src/app/capture/` |
| Эндпоинты регистра выборки | `src/app/routers/capture.py` |
| Модели и сессия | `src/db/` |
| Оболочка UI, навигация, выход | `web/src/App.tsx` |
| API-клиент и хранение токена | `web/src/api.ts` |

**Добавить справочник:** модель в `src/db/models.py` → миграция → запись в
`DICTIONARIES` в `src/app/dictionaries_meta.py`. Фронтенд править не нужно —
формы и таблицы строятся по `GET /dictionaries/meta`.

## Грабли, на которые уже наступали

- **FastAPI + 204.** У обработчика с `status_code=204` нужно явно указать
  `response_model=None`: иначе FastAPI выведет модель из аннотации `-> None`
  (это `NoneType`, он «истинный») и откажется регистрировать маршрут.
- **Пароль БД в URL.** Спецсимволы требуют percent-encoding, а `%` ломает
  `configparser` внутри alembic. Пароли генерируем URL-safe (буквы и цифры).
- **GitLab не раскрывает `${VAR:-default}`** в блоке `variables:` — незаданная
  переменная станет литералом. Значения по умолчанию задаём в shell-скрипте job-а.
- **Хосты только через дефис** (`retail-users`, `fin-plan`): `_` невалиден в
  hostname по RFC, и Python/OpenSSL не сматчит wildcard-сертификат.
- **Но код сервиса в `retail_users` — `fin_plan`, через ПОДЧЁРКИВАНИЕ.** Это
  значение claim-а `services` в токене, а не hostname, и правило выше на него
  не распространяется. Перепутанный символ даёт 403 при исправном сервисе;
  регрессия закрыта тестом `test_service_code_is_underscored_not_hyphenated`.
- **`fast_executemany` на `mssql+aioodbc` не работает** (проверено на пиннутой sqlalchemy
  2.0.36). `create_async_engine(url, fast_executemany=True)` **сконструируется без ошибки**,
  а упадёт только на первом `executemany` — то есть на боевой загрузке: обёртка курсора
  `AsyncAdapt_aioodbc_cursor` слотирована и без `__dict__`, а диалект делает
  `cursor.fast_executemany = True`. Массовую вставку ведём штатным `insertmanyvalues`
  (на MS SQL это `floor(2099/<число колонок>)` строк на запрос). Ускоритель доступен только
  через синхронное соединение `pyodbc` в рабочем потоке.
- **`UnicodeText` на MS SQL — это `NTEXT`, а `LargeBinary(16)` — `IMAGE`.** Оба типа
  устаревшие, и длина у второго молча теряется. Нужны `Unicode(None)` → `NVARCHAR(max)` и
  `.with_variant(mssql.BINARY(16), "mssql")`. DDL при этом создаётся без ошибки, поэтому
  подмена типов обнаруживается только на боевой БД — закрыто тестами в
  `tests/test_capture_schema.py`.
- **`libgssapi-krb5-2` ставим явно** в Dockerfile: это runtime-зависимость
  ODBC-драйвера, и `apt-get purge --auto-remove` уносит её вместе с `curl`.

## Чего не делать

- Не ставить пакеты глобально на хост (`pip install` без venv, `npm i -g`, `apt`).
- Не менять настройки MCP и CI/CD переменные без явного указания.
- Не выкладывать в прод самостоятельно — `deploy_prod` запускает человек.
- Не расширять границы задачи молча: заметил смежную проблему — вынеси в TODO
  или отдельную задачу.

## Ограничения и эскалация

Полные правила — в [`ai/`](ai/): `constraints.md`, `allowed-tools.md`,
`self-checks.md`, `output-format.md`, `anti-patterns.md`, `escalation-rules.md`.

Вспомогательные MCP (настраивает архитектор, в проект не коммитятся):
GitLab MCP `http://10.0.3.71:8990/mcp`, Service Catalog MCP `http://10.0.3.71:8991/mcp`.
