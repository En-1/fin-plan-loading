# Записка ротации планирующего контура — 2026-12-23

Вход нового окна: эта записка (целиком), `docs/roadmap.md` (строки Э2-3 и F21), `docs/backlog.md`,
§7 [записки передачи](../process/planning-handoff.md) (две верхние строки), `git log -12`.
Предыдущая записка — `planning-rotation-2026-12-16.md`; её очередь закрыта (см. «Закрытое»), читать
не нужно.

## Платформа — Hermes (единственная)

goose больше не работает. Шаблон `templates/planning-chat-prompt.md` действует, кроме строк про pwsh,
cp866, CRLF/.NET, «sync/async-делегаты», `load` и рецептов §3в. Взамен:

- Инструменты: `patch` / `read_file` (диапазонами) / `search_files` / терминал. Shell есть только через
  `execute_code` (subprocess); `cut -c` режет UTF-8 по байту — обрезать строки в python.
- Делегаты — `delegate_task`, строго inline внутри хода владельца; фон-возврат — СТОП. Маршруты —
  пресет standards-glm54: разведка — `fast`, локальные правки — `coder-light`, многофайловое —
  `coder-deep`, гейты — `review`. Лимит делегата — 80 итераций.
- Гейты — скиллы `speckit-verify` и `speckit-review`; оба — `speckit-gate-loop` (парный PASS на одном
  код-SHA, предел двух фиксов).
- Проверки: `env -u PYTHONPATH .venv/bin/python -m pytest -q` (полный прогон ≈ 21 мин — фоном),
  `… -m ruff check src tests`; фронт — `cd web && npm test`, `npm run build` (build раньше полного pytest).
- Временные файлы — только `/opt/data/workspace/_scratch/`; путь `/tmp/…` — ошибка.
- Память окна goose (`planning-state`) недоступна: состояние — только в git. Крупные выдачи
  инструментов сразу писать файлом.

## Закрытое после записки 16.12

- **Очередь записки 16.12 исполнена до конца**: приёмка 035 (16.12, находки → волна 036), окно 036
  полным циклом (PASS `9c8a6aa`), деплой 036 (16.12), живая приёмка 17.12 («основа всё ок, принимаем»),
  свёртки Э2-1/Э2-2 — §7, строка «Живая приёмка 036 + СВЁРТКИ», роадмап, acceptance-log.
- **ОКНО 033 «отчётная пачка Э2-3 + UX-хвост приёмки 035/036» ЗАКРЫТО на Hermes (22.12)**: бриф
  `docs/task-specs/033-report-pack-ux-wave.task-spec.md`, база `13fbb78` → шесть код-коммитов +
  две волны правок review → **парный PASS круга 3 на одном код-SHA `62932d0`** (verify `3cd0e6b`,
  review `ed66527`). Числа: pytest **1115 / 0 / 0 / 11 deselected** (slow), ruff чист,
  npm **154 / 0**, build чист, смоук 697/0, ui-check 63/0. Подробности — `docs/handoff/033-freeze.md`,
  вердикты `docs/gates/033-*.md`.
- **МИГРАЦИИ 033: `0022_dict_scrap_rate`, `0023_declared_transfer_sign`** (отказ downgrade при живых
  минус-переносах — до DDL).
- Остаток гейтов 033 → `docs/backlog.md`: deferred №3 (двойной `load_operands` в
  `basis_repro_sums`, эффект не измерен), nit N1 (`pvChangeTotal`).
- **Слой Hermes канона раскатан 23.12**: `.hermes/skills/`, зеркала `model-and-effort` и
  `risk-classification` (`2d5ad17`), AGENTS.md платформенно-нейтральный (`6097f04`, `5435fbf`).

## Состояние контура (проверено чтением 23.12)

`healthz` 200; `alembic_version = 0021_plan_version_parent`; таблицы `dict_scrap_rate` нет —
**деплой 033 НЕ делан**. Код после `62932d0` не менялся (`git diff --stat 62932d0..HEAD -- src web
tests migrations specs` пуст).

## Очередь (порядок принят владельцем 23.12)

1. **Владелец**: MR 033 в upstream (`ai_dev/fin-plan`) — инкремент кода `13fbb78..62932d0`; в диапазон
   MR войдут и docs-коммиты после него (вердикты, rollout канона, AGENTS.md). До деплоя — миграции
   0022/0023 на копии `app_fin_plan_db` (runbooks). `deploy_prod` — человек.
2. **Планирующий чат — контурная проверка после деплоя (в чате, без владельца)**, программа ниже.
3. **Живая приёмка 033 владельцем** — программа «что смотреть» выдаётся после пункта 2. При «всё ок» —
   свёртка Э2-3 (роадмап: строка в таблицу закрытых; acceptance-log; §7).
4. **Бриф F21 ГОТОВ 23.12** — `docs/task-specs/037-capture-load-latency.task-spec.md` (база `494ffc4`;
   направление (а) — синхронный `pyodbc` + `fast_executemany`, переключатель отката, замер — критерий).
   Окно `037` стартует после приёмки 033. Открытый вопрос В-1 брифа — репетиция на копии БД до
   деплоя — задан владельцу 23.12; ответа в файле нет — уточнить, если владелец его уже не дал.
5. **Пачка правок** — следующее плановое окно: known-edge `client_ref` (`months`/`ost_assign`),
   should 2 review 035, should 1 + nit 3 review 036, deferred №3 и nit review 033. Окно правок до MR 033
   не открывать: добавит код поверх неразвёрнутого инкремента.

В6/Э3 — назначает владелец.

## Контурная проверка после деплоя 033 (в чате)

- `GET /healthz` → 200; эндпоинт за гардом без токена → 401.
- MCP `mssql`: `alembic_version = 0023_declared_transfer_sign`; таблица `dict_scrap_rate` на месте;
   у `declared_input_row` констрейнт `ck_declared_input_row_mass_sign_rule` снят, на месте
   `ck_declared_input_row_mass_signed` (имена — `migrations/versions/0023_declared_transfer_sign.py`).
- MCP `mssql`: регресс чтения — число версий захвата и батчей плана не упало; `plan_version` на месте.
- Имя бандла `/assets/index-*.js` на бою = хешу локальной сборки того же коммита.
- `GET /dictionaries/meta` за гардом (файл `credentials.local`) — в реестре появился справочник
  `scrap-rates` («Проценты планового брака»); значения кредов не печатать.

## Каналы и доступ

- Контур: `https://fin-plan.srv-services.darlok.ru`; API-префикс `/api/v1/fin-plan`; доступ — файл
  `credentials.local` в корне репозитория (вне git, без ведущей точки): читать по пути, значения не
  печатать; `POST /auth/login`, поле `email`. Ввод данных на бою — только владелец.
- MCP станции: `mssql` — БОЕВАЯ `app_fin_plan_db`, `fin_plan_ro`, только чтение; `mssql_src` —
  BI-источник. Один запрос за вызов, без «;».
- Git: на станции сконфигурирован только `origin` (форк); remote `upstream` отсутствует — MR через
  интерфейс GitLab, открывает владелец.

## Грабли этого окна

- Терминал — только через `execute_code` (python `subprocess`); аргумент `encoding='utf-8'` обязателен,
  иначе кириллица падает на декодировании.
- Полный pytest ≈ 21 мин — превысит лимит `execute_code` (5 мин): запускать фоном с логом в
  `_scratch/` и забирать результат отдельным вызовом.

## Опенинг нового окна (paste-ready)

> Ты — планирующий чат проекта «fin-plan-loader» (репозиторий fin-plan-loading). Работай по
> templates/planning-chat-prompt.md с overrides для Hermes из записки. Прочитай на старте:
> docs/handoff/planning-rotation-2026-12-23.md (целиком), docs/roadmap.md, docs/backlog.md,
> AGENTS.md, .specify/memory/constitution.md. Первый ход: `git status -sb`, `git log --oneline -8`,
> доклад очереди по записке и предложение порядка. Код/тесты/числы своим ходом не пишешь; MR и деплой —
> владелец; при сомнениях — вопрос владельцу с рекомендацией.
