"""Структурная проверка .gitlab-ci.yml без обращения к GitLab.

Зачем: ошибки в CI-файле обнаруживаются только при запуске пайплайна, а часть
из них — молчаливые. Этот линтер ловит их заранее:

1. YAML не разбирается (с учётом GitLab-тега `!reference`).
2. Стадия job-а не объявлена в `stages` — job просто не запустится.
3. Внутри `script:` строка вида `- echo "TODO: текст"` парсится YAML-ом как
   маппинг, а не строка, и GitLab падает с
   `jobs:X:script config should be a string or a nested array`.
   Лечится обрамлением строки в одинарные кавычки.

Запуск: python ci/lint_ci.py [путь-к-.gitlab-ci.yml]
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


def lint(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8")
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
    path = Path(sys.argv[1] if len(sys.argv) > 1 else ".gitlab-ci.yml")
    if not path.is_file():
        print(f"файл не найден: {path}")
        return 1

    problems = lint(path)
    if problems:
        print("\nПРОБЛЕМЫ:")
        for p in problems:
            print(f"  - {p}")
        return 1

    print("\nOK: структура .gitlab-ci.yml корректна")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
