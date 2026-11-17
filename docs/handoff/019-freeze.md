# Заморозка и передача — фича `019`

```text
БАЗА: a0b4c6379f5f6824e087542be44c1fb6b1da655b (записана первым действием, коммит c69d725)
ФАЗА: реализация, завершена (гейты не прогонялись — их запускает следующее окно по этой заморозке)
SHA: ac0d176feddf584a3d0eb1c897ec51667551a495 (код) + финализация доков после;
     диапазон инкремента для гейтов — a0b4c63..ac0d176
ТЕСТЫ: .venv\Scripts\python.exe -m pytest -q -> 828 passed / 0 skipped, 11 deselected
  SKIP: скипов нет; DESELECT — маркер slow, поимённо: test_capture_load_volume ×7
        (parsing_throughput, weekly_capture_is_published_whole, all_rows_are_readable_back_in_order,
        interrupted_publication_at_volume_leaves_nothing, repeat_of_a_weekly_capture_is_cheap —
        параметризация 50000/150000), test_capture_purge_volume ×4. Условие неизменно с базы.
  LINT: ruff check src tests migrations -> All checks passed
СОСТАВ ЧИСЛА: было 788 базы + 40 новых = 828.
  Новые: test_migration_0013 ×7 · test_declared_inputs_write ×24 · test_declared_inputs_golden ×2 ·
  test_declared_inputs_read ×7 (последний файл +1 assert усилен по мутации (в)).
СОСТАВ КОММИТА (финализации): docs/handoff/019-freeze.md · docs/roadmap.md · docs/project-profile.md ·
  specs/019-declared-inputs/tasks.md · tests/test_declared_inputs_read.py
СДЕЛАНО: полный SDD + реализация по мандату 019:
  1. spec.md: Р-1…Р-8 без переоткрытия; три открытых вопроса ADR закрыты (FR-030 без статуса
     утверждения; FR-031 откат новой правкой; FR-032 граница записи) — по рекомендациям брифа,
     отступлений нет. 7 решений clarify по праву брифа (имена, заголовок версии, вторая ось в
     уникальности, stale-механика, external_ref построчно).
  2. Миграция 0013 (3 таблицы, обратимая, guard отката при живых строках, mssql-компиляция,
     литералы models↔миграция тестом) + модели DeclaredInputBatch/Row/Audit.
  3. Домен src/app/declared_inputs (models/writer/queries): чистая build_declared_payload,
     publish_declared — транзакция, идемпотентность client_ref, 409 stale_basis со свежими
     операндами, аудит old/new/external_ref/reverts, current_value — один источник действующего.
  4. Роутер /api/v1/fin-plan/declared-inputs (load/batches/batches-rows/current/audit), гард
     на роутере (П5), RequiredUser на write.
  5. Golden ×2 (correction/transfer) + мутационное зондирование: (а) old←new — ловится golden+
     write; (б) stale без фильтра зерна — ловится write; (в) min↔max в current_value — ловится
     audit-тестом (добавлен assert old отката = средней правке; исходно дыра — закрыта).
  6. /speckit-analyze: ЧИСТ, 0 критических; 2 MEDIUM-детали поведения зафиксированы ниже.
НЕ СДЕЛАНО: гейты verify+review — следующее окно (эта заморозка их вход); приёмка на бою —
  планирующий чат (не окно).
ОТЛОЖЕНО: пусто — should-fix от гейтов пока не поступали.
ОТКРЫТО: нет.
ДАЛЬШЕ: окно гейтов: /speckit-verify → /speckit-review по этой заморозке, диф a0b4c63..<SHA>;
  вердикты docs/gates/019-{verify,review}.md; предел три прогона; при PASS не правится ничего.
  Модель GLM-5.3 / medium (переключение подтверждено 17.11 15:45).
ГРАБЛИ:
  1) Идемпотентный повтор валидирует тело (нужно для 409-конфликта client_ref) — формулировка
     research §1 «тело не разбирается вовсе» неточна; идемпотентность ДО stale-проверок — да.
  2) Повтор существующего client_ref с невалидным телом даёт 422, а не 200: «та же правка»
     по определению валидна; порядок отказов data-model §5 п.2/п.3 скорректирован поведением.
  3) Аудит берёт external_ref из тела построчно, а хранит его только аудит: сравнение
     идемпотентного повтора идёт по join строк+аудита, не по строкам одним запросом.
```

## ПРЕДМЕТ (из брифа docs/task-specs/019-declared-inputs-core.task-spec.md)

Ш6.1 — регистр объявленных входов, спецификация и ядро. `[Δ]` высокий риск (новая сущность,
схема, write-путь). Полный SDD. REQ-1..4 закрыты (трассировка — spec.md, чеклист).

## ВАЖНОЕ

- Р-3 — единственное место базиса: в `load_batch` не дублируется (F18 — окно 020, не тронуто).
- Регистр захвата и plan-output не менялись вовсе (read-only ссылки: FK + SELECT).
- Сверх мандата находок нет; docs/backlog.md не пополнялся.
