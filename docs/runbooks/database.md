# Runbook: база данных fin-plan

## Учётные записи

Сервер `10.0.3.74:1433` (SQL Server 2019), база `app_fin_plan_db`,
collation `Cyrillic_General_CI_AS`.

| Логин | Роли | Кому |
|---|---|---|
| `fin_plan_app` | `db_owner` | приложению; накатывает миграции |
| `fin_plan_ro` | `db_datareader` + `db_denydatawriter` | BI, аналитике, дежурному при разборе |

`db_denydatawriter` у read-only логина стоит намеренно: в MS SQL DENY побеждает
GRANT, поэтому даже если кто-то по ошибке выдаст `db_datawriter`, запись всё
равно останется запрещённой.

Пароли — в Vaultwarden и в GitLab CI/CD Variables. В репозитории их нет.

## Создание и ротация учётных записей

Скрипт `scripts/init-db.sql` идемпотентен: при первом запуске создаёт логины и
права, при повторном — меняет пароли (это и есть ротация).

```bash
sqlcmd -S 10.0.3.74,1433 -U sa -P '<SA-ПАРОЛЬ>' -C \
       -v app_password="<НОВЫЙ>" ro_password="<НОВЫЙ>" \
       -i scripts/init-db.sql
```

Пароли генерируйте **URL-safe** (буквы и цифры, 32+ символа). Причина: пароль
попадает в `DATABASE_URL`, где спецсимволы нужно percent-кодировать
(`@` → `%40`, `$` → `%24`), а символ `%` дополнительно ломает `configparser`
внутри alembic. URL-safe пароль снимает обе проблемы.

После ротации `fin_plan_app`: обновить `DB_PASSWORD_PROD` в GitLab
(Settings → CI/CD → Variables) и перевыложить сервис. Остальные части строки
подключения (`DB_HOST_PROD`, `DB_NAME_PROD`, `DB_USER_PROD`) при ротации
пароля не меняются.

## Миграции

Схему меняет **только** alembic. Приложение при старте миграции не накатывает —
это делает одноразовый контейнер `migrate`.

```bash
# локально
docker compose -f docker-compose.dev.yml --profile migrate run --rm migrate

# посмотреть текущую ревизию
docker compose -f docker-compose.dev.yml run --rm migrate alembic current

# сгенерировать SQL, не применяя (полезно для ревью необратимых изменений)
docker compose -f docker-compose.dev.yml run --rm migrate alembic upgrade head --sql
```

Новая ревизия пишется **вручную** (не autogenerate) — так изменения схемы
остаются осознанными и всегда имеют рабочий `downgrade`:

```bash
docker compose -f docker-compose.dev.yml run --rm migrate \
  alembic revision -m "краткое описание"
```

Требования к ревизии:
- строковые поля — `Unicode`/`NVARCHAR` (значения на русском);
- колонкам в индексах и уникальных ключах — явная длина
  (`NVARCHAR(max)` не может быть ключом индекса);
- `downgrade()` должен быть рабочим, а не `pass`.

## Проверки

```sql
-- какая ревизия накатана
SELECT version_num FROM alembic_version;

-- права учётных записей
SELECT USER_NAME(m.member_principal_id) AS db_user,
       USER_NAME(m.role_principal_id)   AS role_name
FROM sys.database_role_members AS m
WHERE USER_NAME(m.member_principal_id) IN (N'fin_plan_app', N'fin_plan_ro');

-- размер таблиц
SELECT t.name, SUM(p.rows) AS rows
FROM sys.tables t JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0,1)
GROUP BY t.name ORDER BY rows DESC;
```

## Восстановление

Бэкапы БД — зона ответственности администратора СУБД, отдельной процедуры на
стороне сервиса нет. Структура полностью воспроизводится из миграций:

```bash
# на чистой базе
alembic upgrade head
```

Справочные данные при утрате придётся вводить заново — они пока не выгружаются
автоматически. Если объём справочников вырастет, стоит добавить экспорт.
