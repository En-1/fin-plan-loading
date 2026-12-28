"""Замер времени публикации захвата ФинПлана через HTTP (specs/039, FR-011).

Клиент замера для планирующего чата: отправляет на боевой контур multipart-запрос
(`meta` + `rows`) в эндпоинт `POST /api/v1/fin-plan/capture/load` и печатает одну
строку результата — код ответа, elapsed, `capture_id`, `created`, `row_count`.
В pytest и CI не участвует.

Запуск::

    env -u PYTHONPATH .venv/bin/python scripts/measure-capture-load.py \\
        --url https://<контур>/api/v1/fin-plan/capture/load \\
        --meta meta.json --rows rows.csv.gz \\
        [--token-env CAPTURE_LOAD_TOKEN] [--timeout 900]

Токен берётся ТОЛЬКО из переменной окружения (по умолчанию `CAPTURE_LOAD_TOKEN`)
и нигде не печатается — ни в stdout, ни в stderr, ни в сообщениях об ошибках.
Коды выхода: 0 — ответ 200/201; 1 — иной код ответа либо ошибка соединения/таймаута;
2 — переменная с токеном не задана.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

_SUCCESS = (200, 201)
_BODY_LIMIT = 2000
_DEFAULT_TOKEN_ENV = "CAPTURE_LOAD_TOKEN"
_DEFAULT_TIMEOUT = 900


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="measure-capture-load.py",
        description=(
            "Замер времени публикации захвата: POST multipart в "
            "/api/v1/fin-plan/capture/load."
        ),
    )
    parser.add_argument(
        "--url",
        required=True,
        help="Полный адрес эндпоинта, напр. https://<контур>/api/v1/fin-plan/capture/load",
    )
    parser.add_argument("--meta", required=True, help="Путь к JSON-файлу метаданных")
    parser.add_argument("--rows", required=True, help="Путь к csv-файлу строк (csv или csv.gz)")
    parser.add_argument(
        "--token-env",
        default=_DEFAULT_TOKEN_ENV,
        help=f"Имя переменной окружения с токеном (по умолчанию {_DEFAULT_TOKEN_ENV})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=_DEFAULT_TIMEOUT,
        help=f"Таймаут запроса в секундах (по умолчанию {_DEFAULT_TIMEOUT})",
    )
    return parser


def _rows_content_type(name: str) -> str:
    return "application/gzip" if name.lower().endswith(".gz") else "text/csv"


def _summary_line(response: httpx.Response, elapsed: float) -> str:
    capture_id = created = row_count = None
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        capture_id = body.get("capture_id")
        created = body.get("created")
        row_count = body.get("row_count")
    return (
        f"код={response.status_code} elapsed={elapsed:.3f}s "
        f"capture_id={capture_id} created={created} row_count={row_count}"
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    meta_path = Path(args.meta)
    rows_path = Path(args.rows)
    token = os.environ.get(args.token_env)
    if not token:
        print(
            f"Переменная окружения {args.token_env} не задана — токен для запроса отсутствует.",
            file=sys.stderr,
        )
        return 2

    files = {
        "meta": (meta_path.name, meta_path.read_bytes(), "application/json"),
        "rows": (rows_path.name, rows_path.read_bytes(), _rows_content_type(rows_path.name)),
    }

    started = time.perf_counter()
    try:
        with httpx.Client(timeout=args.timeout) as client:
            response = client.post(
                args.url,
                files=files,
                headers={"Authorization": f"Bearer {token}"},
            )
    except (httpx.HTTPError, OSError) as exc:
        print(f"Ошибка соединения: {type(exc).__name__}", file=sys.stderr)
        return 1
    elapsed = time.perf_counter() - started

    print(_summary_line(response, elapsed))
    if response.status_code not in _SUCCESS:
        print(response.text[:_BODY_LIMIT])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
