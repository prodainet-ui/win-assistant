"""Действие open_folder: открытие разрешённой папки в Проводнике Windows."""

from __future__ import annotations

from typing import Any

from assistant.actions.base import ActionContext, ActionResult


def run(params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    target = ctx.safety.validate_path(params["path"])
    data = ctx.ps.run_script("open_folder.ps1", params={"Path": str(target)})
    opened = data.get("opened") or str(target)
    return ActionResult(
        action="open_folder",
        success=True,
        message=f"Папка открыта в Проводнике: {opened}",
        columns=[("opened", "Открытая папка")],
        rows=[{"opened": opened}],
    )
