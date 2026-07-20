# fin-plan Dockerfile — multi-stage (builder → frontend → runtime → test).
# Образ один; CMD различается в docker-compose для app / migrate.

ARG PYTHON_VERSION=3.12-slim

FROM python:${PYTHON_VERSION} AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.txt requirements-dev.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

# --- frontend: production-сборка React+Mantine SPA (web/) ----------------------
# Собирается ВНУТРИ образа — раннеру нужен только docker build, отдельный
# node-job не требуется. Результат (web/dist) копируется в runtime;
# FastAPI отдаёт SPA на / (см. app/main.py).
FROM node:20-alpine AS frontend
WORKDIR /fe
COPY web/package.json web/package-lock.json* ./
# npm ci требует lock-файл; при первой сборке без него — обычный install.
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY web/ ./
RUN npm run build

FROM python:${PYTHON_VERSION} AS runtime

# Проставляются CI (--build-arg) и отдаются наружу через /version.
ARG GIT_SHA=unknown
ARG BUILD_TIME=unknown

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    GIT_SHA=${GIT_SHA} \
    BUILD_TIME=${BUILD_TIME}

# MSSQL — БД приложения: pyodbc/aioodbc требуют системный Microsoft ODBC
# Driver 18 (msodbcsql18). python:3.12-slim = Debian 12 bookworm.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl gnupg ca-certificates \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
       | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" \
       > /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    # libgssapi-krb5-2 — runtime-зависимость драйвера (dlopen); ставим явно,
    # иначе purge --auto-remove curl уносит её и unixODBC отвечает «file not found».
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 unixodbc libgssapi-krb5-2 \
    && apt-get purge -y --auto-remove curl gnupg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

COPY src/ ./src/
COPY migrations/ ./migrations/
COPY alembic.ini ./
COPY pyproject.toml ./
# Собранный SPA: web/dist в .gitignore, поэтому берём его из стадии frontend,
# а не из контекста сборки.
COPY --from=frontend /fe/dist ./web/dist

# Non-root
RUN useradd -m -u 1000 finplan && chown -R finplan /app
USER finplan

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz', timeout=3)" || exit 1

# Миграции здесь НЕ запускаем — это отдельный одноразовый сервис migrate.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]

# --- test stage (для CI) ------------------------------------------------------
FROM runtime AS test
USER root
# requirements-dev.txt начинается с `-r requirements.txt` — нужен соседний
# requirements.txt, иначе pip упадёт с "Could not open requirements file".
COPY --from=builder /build/requirements.txt     /tmp/requirements.txt
COPY --from=builder /build/requirements-dev.txt /tmp/requirements-dev.txt
RUN pip install -r /tmp/requirements-dev.txt
COPY tests/ ./tests/
COPY ci/ ./ci/
USER finplan
CMD ["pytest", "-q"]
