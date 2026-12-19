"""Журнал действий в формате JSONL (%APPDATA%\\WinAssistant\\log.jsonl)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from assistant.config import get_app_data_dir


def get_default_log_path() -> Path:
    return get_app_data_dir() / "log.jsonl"


class ActionLogger:
    def __init__(self, log_path: Path | None = None) -> None:
        self.log_path: Path = log_path or get_default_log_path()

    def log(
        self,
        *,
        query: str,
        action: str,
        params: dict[str, Any] | None = None,
        risk: str = "",
        status: str = "ok",
        summary: str = "",
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "query": query,
            "action": action,
            "params": params or {},
            "risk": risk,
            "status": status,
            "summary": summary,
        }
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return entry

    def read_recent(self, limit: int = 200) -> list[dict[str, Any]]:
        if not self.log_path.is_file():
            return []
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        entries: list[dict[str, Any]] = []
        for line in reversed(lines):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                entries.append(obj)
                if len(entries) >= limit:
                    break
        return entries
