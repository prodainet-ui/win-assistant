"""Действие stop_dev_daemons: gradlew --stop, adb kill-server и остановка GradleDaemon."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from assistant.actions.base import ActionContext, ActionPlan, ActionResult, CandidateItem
from assistant.config import resolve_java_home
from assistant.powershell import as_list
from assistant.registry import RiskLevel
from assistant.safety import PathNotAllowedError

_SKIP_DIRS = frozenset({".venv", ".git", "node_modules", "build", "dist", "__pycache__"})

PLAN_COLUMNS = [
    ("kind", "Тип"),
    ("target", "Объект"),
    ("detail", "Подробности"),
]

REPORT_COLUMNS = [
    ("target", "Объект"),
    ("status", "Статус"),
    ("message", "Сообщение"),
]


def discover_gradlew_files(
    project_dirs: list[str],
    ctx: ActionContext,
    max_depth: int = 2,
) -> list[Path]:
    """Ищет gradlew.bat в указанных папках проектов на глубину до max_depth уровней."""
    found: list[Path] = []
    seen: set[str] = set()

    def _walk(folder: Path, depth: int) -> None:
        if not folder.is_dir():
            return
        gw = folder / "gradlew.bat"
        if gw.is_file():
            key = os.path.normcase(str(gw.resolve(strict=False)))
            if key not in seen:
                seen.add(key)
                found.append(gw.resolve(strict=False))
        if depth >= max_depth:
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir():
                continue
            if entry.name.lower() in _SKIP_DIRS:
                continue
            _walk(entry, depth + 1)

    for raw_dir in project_dirs:
        if not raw_dir or not raw_dir.strip():
            continue
        try:
            validated_dir = ctx.safety.validate_path(raw_dir)
        except PathNotAllowedError:
            continue
        _walk(validated_dir, 0)

    return found


def preview(params: dict[str, Any], ctx: ActionContext) -> ActionPlan:
    java_home = resolve_java_home(ctx.config, home_dir=ctx.home_dir)
    java_home_str = str(java_home) if java_home else ""

    gradlew_files = discover_gradlew_files(ctx.config.known_project_dirs, ctx, max_depth=2)
    ps_params = {"JavaHome": java_home_str} if java_home_str else {}
    info = ctx.ps.run_script("list_dev_daemons.ps1", params=ps_params)

    items: list[CandidateItem] = []
    for idx, gw in enumerate(gradlew_files):
        items.append(
            CandidateItem(
                id=f"gw:{idx}",
                label=str(gw.parent),
                columns={
                    "kind": "gradlew --stop",
                    "target": str(gw.parent),
                    "detail": str(gw),
                },
                size_bytes=0,
                checked=True,
                payload={"type": "gradlew", "path": str(gw)},
            )
        )

    adb_available = bool(info.get("adb_available"))
    adb_pids = as_list(info.get("adb_pids"))
    if adb_available or adb_pids:
        pids_note = f"запущен (PID: {', '.join(str(p) for p in adb_pids)})" if adb_pids else "утилита найдена в PATH"
        items.append(
            CandidateItem(
                id="adb:server",
                label="adb kill-server",
                columns={
                    "kind": "ADB",
                    "target": "adb kill-server",
                    "detail": pids_note,
                },
                size_bytes=0,
                checked=True,
                payload={"type": "adb"},
            )
        )

    gradle_daemons = as_list(info.get("gradle_daemons"))
    for gd in gradle_daemons:
        if not isinstance(gd, dict):
            continue
        gpid = int(gd.get("pid") or 0)
        if gpid <= 0:
            continue
        mem_mb = gd.get("memory_mb", 0.0)
        detail = str(gd.get("detail", "GradleDaemon"))
        items.append(
            CandidateItem(
                id=f"gradle:{gpid}",
                label=f"GradleDaemon (PID {gpid})",
                columns={
                    "kind": "GradleDaemon",
                    "target": f"java.exe (PID {gpid})",
                    "detail": f"{float(mem_mb):.1f} МБ — {detail}",
                },
                size_bytes=0,
                checked=True,
                payload={"type": "gradle_pid", "pid": gpid},
            )
        )

    java_note = f"JAVA_HOME: {java_home_str}" if java_home_str else "JAVA_HOME не найден (поиск в config.json и ~/.jdks)"
    summary = (
        f"Найдено проектов с gradlew.bat: {len(gradlew_files)}, "
        f"GradleDaemon: {len(gradle_daemons)}, ADB: {'да' if (adb_available or adb_pids) else 'нет'}. "
        f"{java_note}."
    )
    cmd_preview = ctx.ps.format_command_preview(
        "stop_dev_daemons.ps1",
        params=ps_params,
        stdin_summary=f"JSON (gradlew: {len(gradlew_files)}, adb, gradle_pids: {len(gradle_daemons)})",
    )
    return ActionPlan(
        action="stop_dev_daemons",
        risk=RiskLevel.CHANGE,
        title="Остановка Gradle и ADB",
        summary=summary,
        columns=PLAN_COLUMNS,
        items=items,
        command_preview=cmd_preview,
        extra={"java_home": java_home_str},
    )


def execute(plan: ActionPlan, selected_ids: list[str], ctx: ActionContext) -> ActionResult:
    selected_set = set(selected_ids)
    gradlew_paths: list[str] = []
    stop_adb = False
    gradle_pids: list[int] = []

    for item in plan.items:
        if item.id not in selected_set:
            continue
        payload = item.payload if isinstance(item.payload, dict) else {}
        ptype = payload.get("type")
        if ptype == "gradlew":
            gw_path = ctx.safety.validate_path(str(payload.get("path", "")))
            gradlew_paths.append(str(gw_path))
        elif ptype == "adb":
            stop_adb = True
        elif ptype == "gradle_pid":
            pid = int(payload.get("pid") or 0)
            if pid > 0:
                gradle_pids.append(pid)

    if not gradlew_paths and not stop_adb and not gradle_pids:
        return ActionResult(
            action="stop_dev_daemons",
            success=True,
            message="Ничего не выбрано для остановки.",
            columns=REPORT_COLUMNS,
            rows=[],
        )

    java_home_str = str(plan.extra.get("java_home", "")).strip()
    ps_params = {"JavaHome": java_home_str} if java_home_str else {}
    data = ctx.ps.run_script(
        "stop_dev_daemons.ps1",
        params=ps_params,
        stdin_data={
            "gradlew_paths": gradlew_paths,
            "stop_adb": stop_adb,
            "gradle_pids": gradle_pids,
        },
        timeout=120,
    )
    rows = as_list(data.get("report"))
    ok_count = sum(1 for r in rows if isinstance(r, dict) and r.get("status") == "ok")
    return ActionResult(
        action="stop_dev_daemons",
        success=True,
        message=f"Выполнено шагов: {len(rows)} (успешно: {ok_count}).",
        columns=REPORT_COLUMNS,
        rows=rows,
    )
