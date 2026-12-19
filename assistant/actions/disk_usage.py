"""Действие disk_usage: свободно/занято по всем готовым дискам."""

from __future__ import annotations

from typing import Any

from assistant.actions.base import ActionContext, ActionResult
from assistant.powershell import as_list

COLUMNS = [
    ("drive", "Диск"),
    ("label", "Метка"),
    ("format", "ФС"),
    ("total_gb", "Всего (ГБ)"),
    ("used_gb", "Занято (ГБ)"),
    ("free_gb", "Свободно (ГБ)"),
    ("free_percent", "Свободно (%)"),
]


def run(params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    data = ctx.ps.run_script("disk_usage.ps1")
    rows = as_list(data.get("items"))
    return ActionResult(
        action="disk_usage",
        success=True,
        message=f"Найдено дисков: {len(rows)}.",
        columns=COLUMNS,
        rows=rows,
    )
