"""Базовые типы для обработчиков действий."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from assistant.config import AppConfig
from assistant.powershell import PowerShellRunner
from assistant.registry import RiskLevel
from assistant.safety import SafetyPolicy


def format_mb(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.2f} МБ"


@dataclass
class CandidateItem:
    id: str
    label: str
    columns: dict[str, Any]
    size_bytes: int = 0
    checked: bool = True
    payload: Any = None


@dataclass
class ActionPlan:
    action: str
    risk: RiskLevel
    title: str
    summary: str
    columns: list[tuple[str, str]]
    items: list[CandidateItem]
    command_preview: str
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ActionResult:
    action: str
    success: bool
    message: str
    columns: list[tuple[str, str]] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    follow_up_plan: ActionPlan | None = None


@dataclass
class ActionContext:
    config: AppConfig
    safety: SafetyPolicy
    ps: PowerShellRunner
    recycle_fn: Callable[[list[Path]], dict[str, Any]] | None = None
    temp_dir: Path | None = None
    downloads_dir: Path | None = None
    gradle_cache_dir: Path | None = None
    home_dir: Path | None = None
