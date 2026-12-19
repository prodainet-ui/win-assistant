"""Действие cleanup_candidates: размер %TEMP%, Корзины, «Загрузок» и кэша Gradle."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from assistant.actions.base import ActionContext, ActionResult, format_mb
from assistant.powershell import as_list

COLUMNS = [
    ("category", "Категория"),
    ("size_mb", "Размер (МБ)"),
    ("files_count", "Файлов"),
    ("path", "Путь"),
]


def run(params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    home = ctx.home_dir or Path.home()
    temp_path = ctx.temp_dir or Path(os.environ.get("TEMP") or (home / "AppData" / "Local" / "Temp"))
    downloads_path = ctx.downloads_dir or (home / "Downloads")
    gradle_cache_path = ctx.gradle_cache_dir or (home / ".gradle" / "caches")

    include_rb = 0 if (ctx.temp_dir is not None and ctx.downloads_dir is not None) else 1
    data = ctx.ps.run_script(
        "cleanup_candidates.ps1",
        params={
            "TempPath": str(temp_path),
            "DownloadsPath": str(downloads_path),
            "GradleCachePath": str(gradle_cache_path),
            "IncludeRecycleBin": include_rb,
        },
        timeout=300,
    )
    rows = as_list(data.get("items"))
    total_bytes = sum(int(r.get("size_bytes") or 0) for r in rows)
    return ActionResult(
        action="cleanup_candidates",
        success=True,
        message=f"Суммарный объём кандидатов на очистку: {format_mb(total_bytes)}.",
        columns=COLUMNS,
        rows=rows,
    )
