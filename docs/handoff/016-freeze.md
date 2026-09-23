# Заморозка и передача — фича `016`

```text
ФАЗА: реализация, завершена; гейты (verify + review) — предстоят следующему шагу
SHA: фиксируется этим коммитом (docs(016) план — 6916366; диапазон инкремента для гейтов —
  6916366..<SHA этого коммита>, будет виден в `git log` сразу после коммита)
ТЕСТЫ: pytest -q -> 708 passed / 0 skipped (11 deselected — маркер slow, отдельная команда
  pytest -m slow, не гейтит MR — то же условие, что и до этой фичи)
СОСТАВ ЧИСЛА: было 681 (F8.3, docs/handoff/015-freeze.md) + 27 новых = 708. Новые — прирост по
  файлам: tests/test_migration_0010_capture_mass_fine.py (7, включая 3 параметризованных случая
  guard'а отката), tests/test_capture_schema.py (+2), tests/unit/test_capture_csv_reader.py
  (0 новых — 1 существующий тест уточнён под новый ключ mass_fine_g), tests/unit/test_capture_payload.py
  (+2 golden на расширенный заголовок), tests/test_capture_load.py (+7, включая 3 параметризованных
  случая формата ячейки), tests/test_capture_purge_delete.py (+2), tests/test_capture_purge_audit.py
  (+1), tests/test_capture_retention.py (+2, включая уточнение существующего сравнения полей),
  tests/test_capture_read.py (+3), tests/test_migration_0005_purge.py (0 новых — 1 существующий
  тест починен исключением новой колонки, см. НЕ СДЕЛАНО/ГРАБЛИ).
СОСТАВ КОММИТА: migrations/versions/0010_capture_mass_fine.py (новый); src/db/models.py
  (CaptureRow.mass_fine_g, CaptureBatch/CapturePurgeItem.checksum_mass_fine_g); src/app/capture/
  models.py (CaptureMeta/CaptureAccepted/CaptureVersionSnapshot + новое поле,
  _parse_optional_checksum); src/app/capture/csv_reader.py (COLUMNS_SUMMARY_EXTENDED,
  COLUMNS_DETAIL_EXTENDED, HEADER_VARIANTS_BY_GRAIN, _parse_optional_measure, CaptureRowReader —
  два варианта заголовка, накопление checksum_mass_fine_g); src/app/capture/writer.py
  (build_batch_values, _verify_structure, _resolve_existing, обе CaptureAccepted); src/app/capture/
  purge.py (_item_values); src/app/capture/retention.py (три места сборки
  CaptureVersionSnapshot); src/app/capture/queries.py (row_to_jsonable → COLUMNS_SUMMARY_EXTENDED,
  batch_to_jsonable); src/app/routers/capture.py (_accepted_to_jsonable, _item_to_jsonable,
  _optional_decimal_str); tests/fixtures_capture.py (make_row/make_rows/make_meta/make_capture —
  параметр mass_fine; mass_fine_checksum; seed_versions — mass_fine_g_each; registry_snapshot — новое
  поле в fields); tests/golden/capture_write_payload_{summary,detail,unknown}.json (регенерированы —
  новое поле null, остальные значения не изменились); tests/golden/capture_write_payload_
  {summary,detail}_mass_fine.json (новые, расширенный заголовок); тестовые файлы — см. ТЕСТЫ выше;
  specs/016-capture-mass-fine/tasks.md (все чекбоксы отмечены, найденные при реализации уточнения
  записаны инлайн: T041 переадресован, T042.5 добавлен).
СДЕЛАНО: все шесть слоёв мандата — миграция (0010, три ADD COLUMN NULL, без бэкфилла, без
  ветвления по диалекту — единственная миграция регистра, где оно не нужно, решение обосновано
  явно); модели и Pydantic/dataclass-схемы приёма и чтения; приём и подсчёт контрольных сумм
  (включая обратную совместимость обоих заголовков CSV — легаси и расширенный); исполнение удаления
  (perge._item_values переносит контрольную сумму в аудит и на пути явного удаления, и на пути
  ретенции); чтение (GET /capture/batches и /capture/batches/rows отдают меру, различая значение и
  NULL); контракт → MINOR (4 документа, история версий внутри каждого, сделано на Phase 1). Все
  readiness-критерии мандата закрыты тестами (см. tasks.md, чекбоксы T001–T046).
НЕ СДЕЛАНО: ничего из состава пачки не осталось. За рамками (осознанно, per mandate «Что точно не
  входит»): плановый регистр, ролевая модель, экраны захвата, регистр объявленных входов.
ОТЛОЖЕНО: ничего новое в docs/backlog.md этим окном не добавлено — находки реализации (см. ГРАБЛИ)
  закрыты в рамках этого же инкремента, а не отложены.
ОТКРЫТО: /speckit-verify и /speckit-review — не прогонялись в этом окне (следующий шаг). Приёмка на
  бою (read-only каналом, quickstart.md → «Приёмка на бою») — после деплоя, вне этой сессии (нет
  токена записи).
ДАЛЬШЕ: /speckit-verify → /speckit-review на диапазоне 6916366..<SHA>. После PASS обоих — коммит
  уже сделан, push src/ — по слову владельца (per CLAUDE.md: docs/ пушится сразу, src/ — по запросу).
  Приёмка на бою — владелец сервиса, три SQL-запроса из quickstart.md.
ГРАБЛИ: (1) `ALTER INDEX … REBUILD (ONLINE = ON)` — проверена и НЕ применяется к этой миграции:
  нет ни одного UPDATE (бэкфилла нет) и ни одного REBUILD вовсе (research.md §7) — решение
  зафиксировано явно, а не по умолчанию. (2) Позиционный CSV-заголовок не допускает «необязательного
  поля» как в JSON — решено двумя допустимыми заголовками на гранулярность (research.md §1),
  реальный технический узел фичи, не названный ни мандатом, ни ADR-0006. (3) ADR-0006 ошибочно
  предполагал, что `fingerprint` вычисляется приложением — на деле это непрозрачный токен клиента;
  расхождение зафиксировано в spec.md → Clarifications и здесь для передачи планирующему чату.
```

## Находки при реализации, не входившие в исходный мандат/план (записаны, не спрятаны)

- **T041 переадресован.** `docs/consumer-guide.md` относится к ПЛАНОВОМУ регистру (потребители по
  прямому SQL); уведомление для API-контракта регистра захвата — история версий внутри самих
  файлов `specs/008-.../contracts/*.md` и `capture-purge-endpoints.md`, обновлённых на Phase 1.
  Правка `plan.md`/`data-model.md`/`tasks.md` внесена инлайн, `docs/consumer-guide.md` не тронут.
- **T042.5.** `tests/test_migration_0005_purge.py` сравнивал схему `capture_purge_item` НА МОМЕНТ
  ревизии `0005` с ТЕКУЩИМИ моделями целиком — грабля CLAUDE.md «тест, сравнивающий схему миграции
  с моделями ЦЕЛИКОМ, краснеет от каждой следующей миграции», сработавшая впервые для этой таблицы.
  Починено тем же приёмом, что `added_after_0004` в `test_migration_0004_capture.py`.
- **Golden-файлы легаси-пути (`capture_write_payload_{summary,detail,unknown}.json`) пришлось
  регенерировать**, а не оставить нетронутыми, как изначально предполагал `tasks.md` (T023):
  `build_batch_values`/`csv_reader._build_row` теперь безусловно несут ключ `checksum_mass_fine_g`/
  `mass_fine_g` (значение `null` у легаси-версий) — расширение формы нагрузки, а не рассогласование.
  Уточнено инлайн в `tasks.md`.
- **Скейл нуля.** Аккумулятор `checksum_mass_fine_g` при расширенном заголовке без единой заполненной
  ячейки инициализировался `Decimal(0)` (сериализуется `"0"`), а не `Decimal("0.000")` — edge case из
  spec.md (версия несёт меру, но пуста) требует отличать это состояние от «меры нет вовсе» (`NULL`)
  именно по форме, и тест на этот случай сразу поймал несоответствие. Исправлено в
  `csv_reader.py` (`_ZERO_MASS_FINE`) и в тестовой фикстуре `mass_fine_checksum`.
