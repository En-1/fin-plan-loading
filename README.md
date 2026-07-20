# fin-plan — управление финансовым планом

## Что это за проект

Внутренний веб-сервис для ведения финансового плана: справочники финансового
учёта, а в развитии — плановые показатели и сопоставление плана с фактом.

Текущая версия (0.1.0) — заготовка: вход по учётной записи платформы, выход из
сессии и раздел **Справочники** (ЦФО, статьи бюджета, валюты) с поиском и
полным редактированием.

## Стек и требования к окружению разработчика

Всё запускается в контейнерах — ставить Python и Node на хост не нужно.

| Нужно на машине | Версия |
|---|---|
| Docker + Docker Compose | Docker 24+, compose v2 |
| Git | любой актуальный |
| Доступ к `10.0.3.74:1433` | dev-сервер MS SQL |

Внутри образов: Python 3.12 (FastAPI, SQLAlchemy 2.0 async, Alembic),
Node 20 (React 18, Vite 5, Mantine 7), Microsoft ODBC Driver 18.

## Быстрый старт (настройка проекта для разработки)

```bash
git clone http://gitlab.karatov.co/ai_dev/fin-plan.git
cd fin-plan
git switch develop

cp .env.example .env
# заполнить DATABASE_URL (пароль fin_plan_app — в Vaultwarden)

# накатить схему
docker compose -f docker-compose.dev.yml --profile migrate run --rm migrate

# поднять сервис
docker compose -f docker-compose.dev.yml up -d app
```

Приложение: <http://localhost:8080> · документация API: <http://localhost:8080/docs>

Проверки — в том же контейнере:

```bash
docker compose -f docker-compose.dev.yml exec app pytest -q
docker compose -f docker-compose.dev.yml exec app ruff check src tests
```

Фронтенд отдельно (горячая перезагрузка, проксирует API на :8080):

```bash
cd web && npm install && npm run dev     # http://localhost:5173
```

Для входа нужен доступ к сервису `fin-plan` в `retail_users` — см.
[docs/runbooks/deploy.md](docs/runbooks/deploy.md).

## Как вести разработку — «Спецификация → План → Разработка»

```bash
git switch develop && git pull
git switch -c feature/<краткое-описание>
```

Дальше по цепочке SDD (скиллы Claude Code лежат в `.claude/skills/`):

1. `/speckit-specify` — зафиксировать намерение и границы задачи в `specs/`.
2. `/speckit-clarify` — снять неоднозначности, записать решения явно.
3. `/speckit-plan` — план изменений; в Phase 0 (`research.md`) обязательно
   проверить каталог сервисов, чтобы не продублировать чужую возможность.
4. `/speckit-tasks` — разбить на проверяемые шаги.
5. `/speckit-implement` — реализовать, не выходя за границы задачи.
6. `/speckit-git-commit` — коммит.

Перед коммитом должны проходить `ruff check src tests` и `pytest -q`.
Требования нумеруются (`REQ-1`, `REQ-2`, …) и прослеживаются до кода и тестов.

## Как отправить MR

1. Отправить ветку: `git push -u origin feature/<название>`.
2. Создать MR `feature/*` → `develop` по шаблону
   [templates/merge-request-template.md](templates/merge-request-template.md).
3. Пройти [templates/review-checklist.md](templates/review-checklist.md).
4. Дождаться зелёного пайплайна (`check`, `build`) и проверки архитектора.

Готовность репозитория к релизу — [templates/project-readiness.md](templates/project-readiness.md).

## Веточная модель

```
feature/<название> ─┐
fix/<название>     ─┼──► develop ──► main ──(ручной deploy)──► prod
                    ┘
hotfix/<название> ─────► main  (и обязательно обратно в develop)
```

| Ветка | Правило |
|---|---|
| `main` | зеркало прода, защищена, только MR из `develop` или `hotfix/*` |
| `develop` | интеграционная, ветка по умолчанию, защищена |
| `feature/*`, `fix/*` | от `develop`, одна задача |
| `hotfix/*` | от `main`, после влития — обратный merge в `develop` |

Прямой push в `main` и `develop` запрещён.

## Где что лежит

```
src/app/        FastAPI: конфиг, авторизация, роутеры
src/db/         модели и сессия SQLAlchemy
migrations/     миграции alembic (пишутся вручную)
tests/          pytest
web/            React SPA (Vite), собирается внутрь образа
scripts/        init-db.sql — разовая инициализация СУБД
docs/           профили проекта и выкладки, ADR, runbooks, карточка каталога
ai/             правила для ИИ-агентов
templates/      шаблоны задач, MR, ревью, релиза
.claude/skills/ обязательные скиллы Claude Code
specs/          SDD-артефакты (создаются /speckit-specify)
```

Правило раскладки: весь код приложения — под `src/`, тесты — отдельно в `tests/`.
В корне репозитория исходников быть не должно, только конфигурационные файлы.

## Главное правило безопасности

Токены, пароли и ключи в репозиторий **не коммитятся**. `.env` в `.gitignore`;
в `.env.example` — только заглушки. Реальные значения живут в GitLab CI/CD
Variables (Protected + Masked) и в Vaultwarden.

Выкладка в прод — только вручную, только с защищённой ветки `main`.
Сервис не хранит пароли пользователей: аутентификацию выполняет `retail_users`
(см. [ADR-0001](docs/adr/0001-identity-retail-users.md)).
