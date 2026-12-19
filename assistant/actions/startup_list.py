"""Действие startup_list: программы автозагрузки (реестр Run + папка Startup)."""

from __future__ import annotations

from typing import Any

from assistant.actions.base import ActionContext, ActionResult
from assistant.powershell import as_list

COLUMNS = [
    ("name", "Программа"),
    ("location", "Источник"),
    ("command", "Команда / путь"),
]


def run(params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    data = ctx.ps.run_script("startup_list.ps1")
    rows = as_list(data.get("items"))
    return ActionResult(
        action="startup_list",
        success=True,
        message=f"Найдено элементов автозагрузки: {len(rows)}.",
        columns=COLUMNS,
        rows=rows,
    )
