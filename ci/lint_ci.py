"""Структурная проверка .gitlab-ci.yml без обращения к GitLab.

Зачем: ошибки в CI-файле обнаруживаются только при запуске пайплайна, а часть
из них — молчаливые. Этот линтер ловит их заранее:

1. YAML не разбирается (с учётом GitLab-тега `!reference`).
2. Стадия job-а не объявлена в `stages` — job просто не запустится.
3. Внутри `script:` строка вида `- echo "TODO: текст"` парсится YAML-ом как
   маппинг, а не строка, и GitLab падает с
   `jobs:X:script config should be a string or a nested array`.
   Лечится обрамлением строки в одинарные кавычки.

Запуск:
    python ci/lint_ci.py [путь]     # по умолчанию .gitlab-ci.yml
    python ci/lint_ci.py -          # читать со стандартного ввода

Вариант со stdin нужен в CI: раннер ходит в ХОСТОВЫЙ docker-сокет, поэтому
`docker run -v "$PWD/файл:..."` резолвит путь на хосте, а не в рабочем каталоге
job-а — файла там нет, и docker молча подставляет пустой каталог. Передача
через stdin от способа запуска не зависит.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml


class GitLabLoader(yaml.SafeLoader):
    """SafeLoader, понимающий GitLab-тег !reference [.anchor, key]."""


GitLabLoader.add_constructor(
    "!reference", lambda loader, node: loader.construct_sequence(node)
)

# Ключи верхнего уровня, которые не являются job-ами.
NOT_A_JOB = frozenset(
    {"stages", "variables", "default", "workflow", "include", "image", "services"}
)
SCRIPT_KEYS = ("script:", "before_script:", "after_script:")


def lint(raw: str) -> list[str]:
    problems: list[str] = []

    try:
        data = yaml.load(raw, Loader=GitLabLoader)
    except yaml.YAMLError as e:
        return [f"YAML не разбирается: {e}"]

    if not isinstance(data, dict):
        return ["корневой элемент .gitlab-ci.yml должен быть маппингом"]

    stages = data.get("stages", [])
    jobs: dict[str, dict] = {}
    for key, value in data.items():
        if key.startswith(".") or key in NOT_A_JOB or not isinstance(value, dict):
            continue
        jobs[key] = value
        stage = value.get("stage")
        if stage is None:
            problems.append(f"job '{key}': не указан stage")
        elif stage not in stages:
            problems.append(f"job '{key}': стадия '{stage}' отсутствует в stages")
        if not ({"script", "trigger", "extends"} & set(value)):
            problems.append(f"job '{key}': нет script")

    if not jobs:
        problems.append("не найдено ни одного job-а")

    # Проверяем ТОЛЬКО блоки script: в rules: элементы `- if: ...` — законные маппинги.
    in_script = False
    script_indent = 0
    for lineno, line in enumerate(raw.splitlines(), 1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        if in_script and indent <= script_indent and not stripped.startswith("-"):
            in_script = False

        if any(stripped.startswith(k) or stripped[2:].startswith(k) for k in SCRIPT_KEYS):
            in_script = True
            script_indent = indent
            continue

        if in_script and stripped.startswith("- ") and ": " in stripped:
            body = stripped[2:]
            if not body.startswith(("'", '"', "|", "!")) and body.split(": ")[0].isidentifier():
                problems.append(
                    f"строка {lineno}: `{body[:60]}` — обрамите одинарными кавычками, "
                    f"иначе GitLab разберёт её как маппинг"
                )

    print(f"stages: {stages}")
    print(f"jobs:   {sorted(jobs)}")
    return problems


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else ".gitlab-ci.yml"

    # Читаем БАЙТЫ и декодируем UTF-8 сами. sys.stdin.read() опирается на локаль
    # процесса, а в python:3.12-slim LANG не задан — при неудачном стечении
    # обстоятельств кириллические комментарии в CI-файле уронили бы разбор.
    # utf-8-sig заодно снимает BOM, который добавляют некоторые оболочки.
    if arg == "-":
        data = sys.stdin.buffer.read()
        source = "stdin"
    else:
        path = Path(arg)
        if not path.is_file():
            print(f"файл не найден: {path}")
            return 1
        data = path.read_bytes()
        source = str(path)

    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        print(f"{source}: содержимое не в UTF-8 — {e}")
        return 1

    if not raw.strip():
        print(f"{source}: пусто, проверять нечего")
        return 1

    print(f"источник: {source}")

    problems = lint(raw)
    if problems:
        print("\nПРОБЛЕМЫ:")
        for p in problems:
            print(f"  - {p}")
        return 1

    print("\nOK: структура .gitlab-ci.yml корректна")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
