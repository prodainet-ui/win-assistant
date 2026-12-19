"""Действие top_memory: процессы с наибольшим потреблением оперативной памяти."""

from __future__ import annotations

from typing import Any

from assistant.actions.base import ActionContext, ActionResult
from assistant.powershell import as_list

COLUMNS = [
    ("name", "Процесс"),
    ("memory_mb", "Память (МБ)"),
    ("pid", "PID"),
]


def run(params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    limit = int(params.get("limit", 10))
    data = ctx.ps.run_script("top_memory.ps1", params={"Limit": limit})
    rows = as_list(data.get("items"))
    return ActionResult(
        action="top_memory",
        success=True,
        message=f"Топ-{len(rows)} процессов по памяти.",
        columns=COLUMNS,
        rows=rows,
    )
