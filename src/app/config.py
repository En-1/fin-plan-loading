"""fin-plan — конфиг (pydantic-settings)."""
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- App ---
    app_host: str = "0.0.0.0"
    app_port: int = 8080
    app_env: str = Field("dev", description="dev / test / prod")
    log_level: str = "INFO"

    # --- БД app_fin_plan_db (внешний MS SQL Server) ---
    # Один URL на оба драйвера: alembic ходит по нему как есть (mssql+pyodbc),
    # приложение приводит его к async-эквиваленту (mssql+aioodbc) в db.session.
    database_url: str

    # --- retail_users identity (ADR-0001) ---
    # Сервис НЕ выпускает токены — только проверяет подпись retail_users.
    retail_users_base_url: str = ""        # HTTP-адрес для прокси-логина
    retail_users_jwks_url: str = ""        # предпочтительно: публичный ключ из JWKS
    retail_users_jwt_public_key: str = ""  # PEM-fallback, если JWKS не задан
    # ВНИМАНИЕ: код сервиса в retail_users — через ПОДЧЁРКИВАНИЕ (fin_plan),
    # в отличие от имени репозитория, образа и поддомена (fin-plan). Это значение
    # claim-а в токене, а не hostname, поэтому правило «хосты только через дефис»
    # здесь не действует. Ошибка в символе даёт 403 при исправном сервисе.
    retail_users_service_code: str = "fin_plan"

    # --- Ретенция регистра захвата (F8.2) ---
    # ПАРАМЕТРЫ, а не константы в коде: правило удаления опубликовано в контракте
    # (specs/009-.../contracts/capture-retention-rule.md), и применённое значение
    # записывается в журнал каждого прогона — иначе через полгода на вопрос «каким
    # правилом сработал прогон в августе» ответа не будет.
    capture_retention_summary_limit: int = 60
    #: §9 контракта владельца говорит «5–6»; авторитетным для сервиса принято 6.
    capture_retention_detail_limit: int = 6
    #: Лимит ретенции товарных остатков (F17). Согласовано от ФАКТА тела 346 516 строк
    #: (живой прогон соседей 12.11): 6 × ~21,8 МБ ≈ 131 МБ — бюджет 0,2 ГБ F8.3 не пробивается
    #: (ТЗ соседей §7.1, наше подтверждение §8.3). Оговорка: при росте тела к ~1 млн строк
    #: (~63 МБ/версия) лимит пересогласовывает владелец бюджета — правится конфигом, не кодом.
    capture_retention_balances_limit: int = 6
    #: Лимит ретенции факта продаж (F20). Старт 4 — решение владельца 01.12 (кандидат из
    #: кейс-файла: 6 версий ≈ +170 МБ к ~150 МБ регистра; пересчёт от факта первого тела —
    #: работа приёмки после живой публикации, не окна). Каждая версия несёт 2 месяца
    #: данных (окно выгрузки соседей), ретенция — версий слепков, не месяцев.
    capture_retention_sales_limit: int = 4
    #: Размер порции удаления строк. 5000 — середина рекомендованного диапазона и
    #: граница, на которой MS SQL начинает эскалацию блокировок (~5000 блокировок на
    #: объект). Выше брать нельзя, ниже можно — поэтому параметр.
    capture_purge_chunk_rows: int = 5000

    # --- Удаление версии планового регистра (F10) ---
    #: Размер порции удаления строк планового регистра. Настройка ОТДЕЛЬНАЯ от
    #: `capture_purge_chunk_rows`, хотя значение по умолчанию совпадает: совпадение
    #: случайное, а не по смыслу. У захвата порция рассчитана на версии ~150 тыс. строк,
    #: здесь — на сотни. Общая настройка означала бы, что подкрутка порции для одного
    #: контура молча меняет поведение другого — а меняет она поведение УДАЛЕНИЯ.
    #: Применённое значение пишется в журнал каждого прогона (`plan_batch_purge.chunk_rows`).
    plan_purge_chunk_rows: int = 5000


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings_cache() -> None:
    """Для тестов — сбросить синглтон Settings, чтобы перечитать env."""
    global _settings
    _settings = None
