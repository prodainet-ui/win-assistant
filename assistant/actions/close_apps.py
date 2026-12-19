"""Действие close_apps: закрытие пользовательских программ с окном (soft → optional force)."""

from __future__ import annotations

from typing import Any

from assistant.actions.base import ActionContext, ActionPlan, ActionResult, CandidateItem
from assistant.powershell import as_list
from assistant.registry import RiskLevel
from assistant.safety import PROTECTED_PROCESSES, ProtectedProcessError

PLAN_COLUMNS = [
    ("name", "Процесс"),
    ("title", "Заголовок окна"),
    ("memory_mb", "Память (МБ)"),
    ("pid", "PID"),
]

REPORT_COLUMNS = [
    ("status", "Статус"),
    ("name", "Процесс"),
    ("pid", "PID"),
    ("detail", "Подробности"),
]


def preview(params: dict[str, Any], ctx: ActionContext) -> ActionPlan:
    valid_names = ctx.safety.validate_process_names(list(params["names"]))
    stdin_payload = {
        "names": valid_names,
        "protected": sorted(PROTECTED_PROCESSES),
    }
    data = ctx.ps.run_script("list_window_processes.ps1", stdin_data=stdin_payload)
    raw_items = as_list(data.get("items"))

    items: list[CandidateItem] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        pname = str(entry.get("name", "")).strip()
        if not pname or ctx.safety.is_protected_process(pname):
            continue
        pid = int(entry.get("pid") or 0)
        if pid <= 0:
            continue
        title = str(entry.get("title", ""))
        mem_mb = entry.get("memory_mb", 0.0)
        items.append(
            CandidateItem(
                id=f"proc:{pid}",
                label=f"{pname} (PID {pid})",
                columns={
                    "name": pname,
                    "title": title,
                    "memory_mb": f"{float(mem_mb):.1f}",
                    "pid": str(pid),
                },
                size_bytes=0,
                checked=True,
                payload={"pid": pid, "name": pname, "title": title},
            )
        )

    if items:
        summary = (
            f"Найдено открытых окон текущего пользователя: {len(items)}. "
            "Сначала будет выполнено мягкое закрытие (CloseMainWindow)."
        )
    else:
        summary = (
            f"Не найдено открытых окон текущего пользователя для: {', '.join(valid_names)}."
        )

    cmd_preview = ctx.ps.format_command_preview(
        "close_window_processes.ps1",
        params={"Mode": "soft"},
        stdin_summary=f"JSON-список из {len(items)} процессов текущего пользователя",
    )
    return ActionPlan(
        action="close_apps",
        risk=RiskLevel.CHANGE,
        title="Закрытие программ (мягкое)",
        summary=summary,
        columns=PLAN_COLUMNS,
        items=items,
        command_preview=cmd_preview,
        extra={"mode": "soft"},
    )


def execute(plan: ActionPlan, selected_ids: list[str], ctx: ActionContext) -> ActionResult:
    mode = "force" if plan.extra.get("mode") == "force" else "soft"
    selected_set = set(selected_ids)

    targets: list[dict[str, Any]] = []
    blocked_rows: list[dict[str, Any]] = []

    for item in plan.items:
        if item.id not in selected_set:
            continue
        payload = item.payload if isinstance(item.payload, dict) else {}
        pname = str(payload.get("name", "")).strip()
        pid = int(payload.get("pid") or 0)
        if not pname or pid <= 0:
            continue
        if ctx.safety.is_protected_process(pname):
            raise ProtectedProcessError(f"Системный процесс запрещено закрывать: {pname}")
        targets.append({"pid": pid, "name": pname})

    if not targets:
        return ActionResult(
            action="close_apps",
            success=True,
            message="Процессы не выбраны — ничего не закрыто.",
            columns=REPORT_COLUMNS,
            rows=blocked_rows,
        )

    data = ctx.ps.run_script(
        "close_window_processes.ps1",
        params={"Mode": mode},
        stdin_data={"targets": targets, "protected": sorted(PROTECTED_PROCESSES)},
    )

    closed = as_list(data.get("closed"))
    still_running = as_list(data.get("still_running"))
    skipped = as_list(data.get("skipped"))

    rows: list[dict[str, Any]] = list(blocked_rows)
    for c in closed:
        if not isinstance(c, dict):
            continue
        rows.append(
            {
                "status": "Закрыт",
                "name": str(c.get("name", "")),
                "pid": str(c.get("pid", "")),
                "detail": str(c.get("title", "")) or ("принудительно" if mode == "force" else "мягко"),
            }
        )
    for s in skipped:
        if not isinstance(s, dict):
            continue
        rows.append(
            {
                "status": "Пропущен",
                "name": str(s.get("name", "")),
                "pid": str(s.get("pid", "")),
                "detail": str(s.get("reason", "")),
            }
        )

    follow_up: ActionPlan | None = None
    if mode == "soft" and still_running:
        follow_items: list[CandidateItem] = []
        for sr in still_running:
            if not isinstance(sr, dict):
                continue
            pname = str(sr.get("name", "")).strip()
            pid = int(sr.get("pid") or 0)
            if not pname or pid <= 0 or ctx.safety.is_protected_process(pname):
                continue
            title = str(sr.get("title", ""))
            rows.append(
                {
                    "status": "Не закрылся",
                    "name": pname,
                    "pid": str(pid),
                    "detail": "Ожидает подтверждения на принудительное завершение",
                }
            )
            follow_items.append(
                CandidateItem(
                    id=f"force:{pid}",
                    label=f"{pname} (PID {pid})",
                    columns={
                        "name": pname,
                        "title": title,
                        "memory_mb": "-",
                        "pid": str(pid),
                    },
                    size_bytes=0,
                    checked=True,
                    payload={"pid": pid, "name": pname, "title": title},
                )
            )
        if follow_items:
            follow_up = ActionPlan(
                action="close_apps",
                risk=RiskLevel.CHANGE,
                title="Принудительное завершение программ",
                summary=(
                    f"Не закрылись мягко ({len(follow_items)} шт.). "
                    "Несохранённые данные могут быть потеряны. Завершить принудительно?"
                ),
                columns=PLAN_COLUMNS,
                items=follow_items,
                command_preview=ctx.ps.format_command_preview(
                    "close_window_processes.ps1",
                    params={"Mode": "force"},
                    stdin_summary=f"JSON-список из {len(follow_items)} процессов",
                ),
                extra={"mode": "force"},
            )

    mode_label = "принудительно" if mode == "force" else "мягко"
    msg = (
        f"Закрыто ({mode_label}): {len(closed)}. "
        f"Осталось работать: {len(still_running)}. Пропущено: {len(skipped)}."
    )
    return ActionResult(
        action="close_apps",
        success=True,
        message=msg,
        columns=REPORT_COLUMNS,
        rows=rows,
        follow_up_plan=follow_up,
    )
