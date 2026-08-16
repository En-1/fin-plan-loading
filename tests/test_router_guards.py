"""Прикладные роутеры закрыты гардом НА УРОВНЕ РОУТЕРА (принцип VI, CLAUDE.md П5).

Почему проверка по исходнику, а не по HTTP: запрос без токена вернёт 401 и в том случае, если
гард держится только на `RequiredUser` в сигнатуре хендлера. А смысл требования именно в том,
что защита не зависит от внимательности автора следующего хендлера. Поэтому проверяем факт
`dependencies=[Depends(current_user)]` у `include_router`.
"""
from __future__ import annotations

import ast
from pathlib import Path

MAIN_PY = Path(__file__).resolve().parents[1] / "src" / "app" / "main.py"

#: Роутеры под API-префиксом, которым гард на роутере не навешивается осознанно.
#: `auth_proxy` содержит `/auth/login` — вход по определению до авторизации; свои защищённые
#: хендлеры (`/auth/me`, `/auth/logout`) он закрывает `RequiredUser` в сигнатуре.
GUARD_EXEMPT_ROUTERS = {"auth_proxy"}


def _include_router_calls(tree: ast.Module) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include_router"
    ]


def _router_module(call: ast.Call) -> str:
    """`app.include_router(plan_output.router, …)` → `plan_output`."""
    first = call.args[0]
    assert isinstance(first, ast.Attribute), ast.dump(first)
    assert isinstance(first.value, ast.Name)
    return first.value.id


def _kwarg(call: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


def _has_prefix(call: ast.Call) -> bool:
    """Роутер смонтирован под API-префиксом сервиса (а не в корне, как health)."""
    prefix = _kwarg(call, "prefix")
    if prefix is None:
        return False
    if isinstance(prefix, ast.Name):  # prefix=API_PREFIX
        return prefix.id == "API_PREFIX"
    # prefix=f"{API_PREFIX}/…"
    return isinstance(prefix, ast.JoinedStr)


def _guards(call: ast.Call) -> set[str]:
    """Имена зависимостей из `dependencies=[Depends(x), …]`."""
    dependencies = _kwarg(call, "dependencies")
    if not isinstance(dependencies, ast.List):
        return set()
    names: set[str] = set()
    for element in dependencies.elts:
        if (
            isinstance(element, ast.Call)
            and isinstance(element.func, ast.Name)
            and element.func.id == "Depends"
            and element.args
            and isinstance(element.args[0], ast.Name)
        ):
            names.add(element.args[0].id)
    return names


def test_api_routers_are_guarded_at_router_level() -> None:
    """Каждый прикладной роутер под API-префиксом закрыт `Depends(current_user)`.

    Регрессия F4: гард `plan_output` — путь ЗАПИСИ в регистр; его потеря открыла бы запись
    наружу (принципы II и VI). Проверка распространяется и на все будущие роутеры.
    """
    tree = ast.parse(MAIN_PY.read_text(encoding="utf-8"), filename=str(MAIN_PY))
    calls = _include_router_calls(tree)
    assert calls, "в main.py не найдено ни одного include_router — проверка потеряла смысл"

    checked = set()
    for call in calls:
        module = _router_module(call)
        if module in GUARD_EXEMPT_ROUTERS or not _has_prefix(call):
            continue
        assert "current_user" in _guards(call), (
            f"роутер {module} смонтирован под API-префиксом без гарда на роутере"
        )
        checked.add(module)

    # Явный якорь: путь записи плана обязан быть среди проверенных, а не «пропущен молча»
    # из-за изменившейся формы вызова.
    assert "plan_output" in checked
    assert "dictionaries" in checked
    # F8.1: приём захвата — второй путь ЗАПИСИ в БД, и он объёмнее первого в тысячи раз.
    assert "capture" in checked
