"""Действие find_large_files: поиск самых крупных файлов в разрешённой папке."""

from __future__ import annotations

from typing import Any

from assistant.actions.base import ActionContext, ActionResult
from assistant.powershell import as_list

COLUMNS = [
    ("size_mb", "Размер (МБ)"),
    ("modified", "Изменён"),
    ("path", "Путь"),
]


def run(params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    root = ctx.safety.validate_path(params["root"])
    min_mb = int(params.get("min_mb", 100))
    days = params.get("days")
    limit = int(params.get("limit", 20))

    ps_params: dict[str, str | int] = {
        "Root": str(root),
        "MinBytes": min_mb * 1024 * 1024,
        "Days": int(days) if days is not None else 0,
        "Limit": limit,
    }
    data = ctx.ps.run_script("find_large_files.ps1", params=ps_params, timeout=300)
    rows = as_list(data.get("items"))
    period_note = f", изменённых за {days} дн." if days is not None else ""
    return ActionResult(
        action="find_large_files",
        success=True,
        message=f"Найдено файлов от {min_mb} МБ{period_note} в {root}: {len(rows)}.",
        columns=COLUMNS,
        rows=rows,
    )
