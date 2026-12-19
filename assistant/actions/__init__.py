"""Регистрация и диспетчеризация 9 действий помощника."""

from __future__ import annotations

from typing import Any

from assistant.actions import (
    clean_temp,
    cleanup_candidates,
    close_apps,
    disk_usage,
    find_large_files,
    open_folder,
    startup_list,
    stop_dev_daemons,
    top_memory,
)
from assistant.actions.base import ActionContext, ActionPlan, ActionResult
from assistant.safety import ValidationError

READ_HANDLERS = {
    "disk_usage": disk_usage.run,
    "find_large_files": find_large_files.run,
    "top_memory": top_memory.run,
    "cleanup_candidates": cleanup_candidates.run,
    "open_folder": open_folder.run,
    "startup_list": startup_list.run,
}

PREVIEW_HANDLERS = {
    "clean_temp": clean_temp.preview,
    "close_apps": close_apps.preview,
    "stop_dev_daemons": stop_dev_daemons.preview,
}

EXECUTE_HANDLERS = {
    "clean_temp": clean_temp.execute,
    "close_apps": close_apps.execute,
    "stop_dev_daemons": stop_dev_daemons.execute,
}


def run_read_action(action_name: str, params: dict[str, Any], ctx: ActionContext) -> ActionResult:
    handler = READ_HANDLERS.get(action_name)
    if handler is None:
        raise ValidationError(f"Действие '{action_name}' не является действием чтения.")
    return handler(params, ctx)


def preview_action(action_name: str, params: dict[str, Any], ctx: ActionContext) -> ActionPlan:
    handler = PREVIEW_HANDLERS.get(action_name)
    if handler is None:
        raise ValidationError(f"Действие '{action_name}' не поддерживает предпросмотр.")
    return handler(params, ctx)


def execute_plan(plan: ActionPlan, selected_ids: list[str], ctx: ActionContext) -> ActionResult:
    handler = EXECUTE_HANDLERS.get(plan.action)
    if handler is None:
        raise ValidationError(f"Действие '{plan.action}' не поддерживает выполнение плана.")
    return handler(plan, selected_ids, ctx)
