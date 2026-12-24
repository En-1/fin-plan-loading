# Документация fin-plan

Оглавление документов сервиса управления финансовым планом.

| Документ | О чём |
|---|---|
| [project-profile.md](project-profile.md) | Что за продукт, границы, стек, решения |
| [deployment-profile.md](deployment-profile.md) | Как и куда разворачивается, переменные, наблюдаемость |
| [architecture-brief.md](architecture-brief.md) | Архитектура: слои, потоки, интеграции |
| [service-catalog-entry.yml](service-catalog-entry.yml) | Карточка сервиса для каталога (business + tech) |
| [db-schema-dump.md](db-schema-dump.md) | Механический снимок схемы БД (таблицы/колонки, без данных) для пакета `scripts/export-external-context.sh` |
| [adr/0001-identity-retail-users.md](adr/0001-identity-retail-users.md) | Почему авторизация вынесена в retail_users |
| [adr/0002-mssql-app-db.md](adr/0002-mssql-app-db.md) | Почему БД приложения — MS SQL Server |
| [adr/0003-spa-inside-service.md](adr/0003-spa-inside-service.md) | Почему SPA собирается и отдаётся тем же сервисом |
| [runbooks/deploy.md](runbooks/deploy.md) | Выкладка, откат, типовые сбои |
| [runbooks/database.md](runbooks/database.md) | Учётные записи СУБД, миграции, ротация паролей |

## Процесс

| Документ | О чём |
|---|---|
| [roadmap.md](roadmap.md) | Эпик → шаги: открытые целиком, закрытые строкой; риск, маршрут, состав пачки, модель |
| [acceptance-log.md](acceptance-log.md) | Журнал приёмок закрытых шагов: контрольные цифры, решения оператора, снятые блокеры. Читается точечно |
| [process/risk-markers.md](process/risk-markers.md) | Маркеры `[=]`/`[Δ]`: правило выбора и пограничные случаи. От маркера зависит состав гейтов |
| [process/risk-classification.md](process/risk-classification.md) | Уровни риска, маршруты и модели — зеркало стандарта |
| [backlog.md](backlog.md) | Отложенные находки: с измеренным эффектом / косметика. Планирующий чат читает при декомпозиции |
| [process/planning-handoff.md](process/planning-handoff.md) | Передача **роли** планирующего чата: цикл работы, чего агент не может, как писать промпты, грабли, §8 — правила ведения плана. **Ведётся непрерывно**; сигналы ротации — в шапке |
| [process/planning-handoff-archive.md](process/planning-handoff-archive.md) | Архив §7 записки планирующего контура: строки «Что открыто» старше последних семи записей — дословно (с 24.12) |
| [../templates/planning-chat-prompt.md](../templates/planning-chat-prompt.md) | Стартовый промпт планирующего чата |
| [../templates/planning-handoff-template.md](../templates/planning-handoff-template.md) | Канон структуры записки (составлен по этой записке) |
| [process/testing-baseline.md](process/testing-baseline.md) | Команды, golden-master, «одна команда — одно число» |
| [task-specs/](task-specs/) | Постановки и заключения (`*.review.md`) на чужие ТЗ |
| [skeleton-map.md](skeleton-map.md) | Что где лежит в скелете сервиса |
| [pitfalls.md](pitfalls.md) | Грабли, на которые уже наступали. Указатель — в `AGENTS.md`, детали здесь |
| [consumer-guide.md](consumer-guide.md) | Как потребители читают регистры |
| `gates/` | Вердикты гейтов (`<NNN>-verify.md`, `<NNN>-review.md`); появляются по ходу работы |
| `handoff/` | Заморозка и передача состояния **окна** (не роли); появляются по ходу работы |

Шаблоны вердикта и заморозки — [../templates/gate-verdict-template.md](../templates/gate-verdict-template.md)
и [../templates/handoff-template.md](../templates/handoff-template.md).
Стартовый промпт следующего окна при плановом разрезе — [../templates/phase-opening-prompt.md](../templates/phase-opening-prompt.md)
(`docs/handoff/<NNN>-opening.md`, тем же коммитом, что и заморозка). Модели, эффорт и кто переключает —
[process/model-and-effort.md](process/model-and-effort.md).
Разбор расхождения с владельцем, исправление на месте и реестр допущений расчёта —
[process/discrepancy-triage.md](process/discrepancy-triage.md).

## С чего начать

1. Прочитать [project-profile.md](project-profile.md) — рамки задачи.
2. Поднять локально по разделу «Быстрый старт» в [README](../README.md).
3. Перед изменениями — правила для ИИ-агента в [`ai/`](../ai/) и [AGENTS.md](../AGENTS.md).
