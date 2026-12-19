"""Действие clean_temp: поиск файлов %TEMP% старше N дней и удаление пачкой в Корзину."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from assistant.actions.base import (
    ActionContext,
    ActionPlan,
    ActionResult,
    CandidateItem,
    format_mb,
)
from assistant.powershell import as_list
from assistant.registry import RiskLevel
from assistant.safety import SafetyError

MAX_ITEMS = 2000  # за один раз: крупнейшие файлы; остальные — повторным запуском

PLAN_COLUMNS = [
    ("size_mb", "Размер (МБ)"),
    ("modified", "Изменён"),
    ("path", "Файл"),
]

REPORT_COLUMNS = [
    ("status", "Статус"),
    ("path", "Файл"),
    ("detail", "Подробности"),
]


def _is_strictly_inside(child: Path, parent: Path) -> bool:
    child_norm = Path(os.path.normcase(str(child)))
    parent_norm = Path(os.path.normcase(str(parent)))
    return child_norm != parent_norm and child_norm.is_relative_to(parent_norm)


def default_recycle_batch(paths: list[Path], allowed_root: Path, ctx: ActionContext) -> dict[str, Any]:
    """Отправляет всю пачку файлов в Корзину одним вызовом recycle_files.ps1 (JSON через stdin)."""
    str_paths = [str(p) for p in paths]
    return ctx.ps.run_script(
        "recycle_files.ps1",
        params={"AllowedRoot": str(allowed_root)},
        stdin_data=str_paths,
        timeout=900,
    )


def preview(params: dict[str, Any], ctx: ActionContext) -> ActionPlan:
    older_than_days = int(params.get("older_than_days", 2))
    raw_temp = ctx.temp_dir or Path(
        os.environ.get("TEMP") or (Path.home() / "AppData" / "Local" / "Temp")
    )
    temp_path = ctx.safety.validate_path(raw_temp)

    data = ctx.ps.run_script(
        "list_temp_files.ps1",
        params={"TempPath": str(temp_path), "OlderThanDays": older_than_days, "MaxItems": MAX_ITEMS},
        timeout=180,
    )
    raw_items = as_list(data.get("items"))
    skipped_locked = int(data.get("skipped_locked") or 0)
    total_count = int(data.get("total_count") or 0)
    total_all_bytes = int(data.get("total_bytes") or 0)

    items: list[CandidateItem] = []
    total_bytes = 0
    for idx, entry in enumerate(raw_items):
        if not isinstance(entry, dict):
            continue
        p_str = str(entry.get("path", "")).strip()
        if not p_str:
            continue
        size_bytes = int(entry.get("size_bytes") or 0)
        size_mb = entry.get("size_mb", round(size_bytes / (1024 * 1024), 2))
        modified = str(entry.get("modified", ""))
        total_bytes += size_bytes
        items.append(
            CandidateItem(
                id=f"temp:{idx}",
                label=p_str,
                columns={
                    "size_mb": f"{float(size_mb):.2f}",
                    "modified": modified,
                    "path": p_str,
                },
                size_bytes=size_bytes,
                checked=True,
                payload=p_str,
            )
        )

    locked_note = f" Пропущено занятых файлов: {skipped_locked}." if skipped_locked else ""
    if total_count > len(items):
        summary = (
            f"Найдено файлов в {temp_path} старше {older_than_days} дн.: {total_count} "
            f"({format_mb(total_all_bytes)}). Показаны {len(items)} самых крупных ({format_mb(total_bytes)}) — "
            f"после очистки запустите её ещё раз для остальных. Удаление — только в Корзину. "
            f"Занятые файлы будут пропущены.{locked_note}"
        )
    else:
        summary = (
            f"Найдено файлов в {temp_path} старше {older_than_days} дн.: "
            f"{len(items)} ({format_mb(total_bytes)}). Удаление — только в Корзину. "
            f"Занятые файлы будут пропущены.{locked_note}"
        )
    cmd_preview = ctx.ps.format_command_preview(
        "recycle_files.ps1",
        params={"AllowedRoot": str(temp_path)},
        stdin_summary=f"JSON-список из {len(items)} файлов",
    )
    return ActionPlan(
        action="clean_temp",
        risk=RiskLevel.DELETE,
        title="Очистка %TEMP% (в Корзину)",
        summary=summary,
        columns=PLAN_COLUMNS,
        items=items,
        command_preview=cmd_preview,
        extra={"temp_path": str(temp_path), "older_than_days": older_than_days},
    )


def execute(plan: ActionPlan, selected_ids: list[str], ctx: ActionContext) -> ActionResult:
    raw_temp_root = str(plan.extra.get("temp_path", "")).strip()
    if not raw_temp_root:
        raise SafetyError("В плане очистки отсутствует temp_path.")
    temp_root = ctx.safety.validate_path(raw_temp_root)

    selected_set = set(selected_ids)
    validated_paths: list[Path] = []
    pre_skipped: list[dict[str, str]] = []
    for item in plan.items:
        if item.id not in selected_set:
            continue
        raw_path = str(item.payload)
        try:
            validated = ctx.safety.validate_path(raw_path)
        except SafetyError as exc:
            pre_skipped.append({"path": raw_path, "reason": str(exc)})
            continue
        if not _is_strictly_inside(validated, temp_root):
            pre_skipped.append(
                {"path": str(validated), "reason": f"Путь вне папки TEMP ({temp_root})"}
            )
            continue
        validated_paths.append(validated)

    if not validated_paths and not pre_skipped:
        return ActionResult(
            action="clean_temp",
            success=True,
            message="Файлы не выбраны — ничего не удалено.",
            columns=REPORT_COLUMNS,
            rows=[],
        )

    if validated_paths:
        if ctx.recycle_fn is not None:
            report = ctx.recycle_fn(validated_paths)
        else:
            report = default_recycle_batch(validated_paths, temp_root, ctx)
    else:
        report = {"deleted": [], "skipped": [], "deleted_bytes": 0}

    deleted = as_list(report.get("deleted"))
    skipped = pre_skipped + as_list(report.get("skipped"))
    deleted_bytes = int(report.get("deleted_bytes") or 0)
    if deleted_bytes == 0 and deleted:
        deleted_bytes = sum(int(d.get("size_bytes") or 0) for d in deleted if isinstance(d, dict))

    rows: list[dict[str, Any]] = []
    for d in deleted:
        if not isinstance(d, dict):
            continue
        sz = int(d.get("size_bytes") or 0)
        rows.append(
            {
                "status": "В Корзине",
                "path": str(d.get("path", "")),
                "detail": format_mb(sz) if sz else "удалён",
            }
        )
    for s in skipped:
        if not isinstance(s, dict):
            continue
        rows.append(
            {
                "status": "Пропущен",
                "path": str(s.get("path", "")),
                "detail": str(s.get("reason", "неизвестная причина")),
            }
        )

    msg = (
        f"Отправлено в Корзину: {len(deleted)} файлов ({format_mb(deleted_bytes)}). "
        f"Пропущено: {len(skipped)}."
    )
    return ActionResult(
        action="clean_temp",
        success=True,
        message=msg,
        columns=REPORT_COLUMNS,
        rows=rows,
    )
