"""Общие фикстуры pytest для тестов win-assistant."""

from __future__ import annotations

from pathlib import Path

import pytest

from assistant.config import AppConfig
from assistant.registry import ActionRegistry
from assistant.safety import SafetyPolicy


@pytest.fixture
def tmp_allowed_root(tmp_path: Path) -> Path:
    root = tmp_path / "allowed"
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture
def safety_policy(tmp_allowed_root: Path) -> SafetyPolicy:
    return SafetyPolicy(allowed_roots=[tmp_allowed_root])


@pytest.fixture
def registry() -> ActionRegistry:
    return ActionRegistry()


@pytest.fixture
def test_config(tmp_allowed_root: Path) -> AppConfig:
    temp_dir = tmp_allowed_root / "temp"
    temp_dir.mkdir(exist_ok=True)
    return AppConfig(
        gemini_api_key="",
        allowed_roots=[str(tmp_allowed_root)],
        known_project_dirs=[str(tmp_allowed_root)],
        java_home="",
    )
