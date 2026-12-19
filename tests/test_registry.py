"""Тесты реестра действий и валидации JSON-ответа ИИ."""

from __future__ import annotations

from pathlib import Path

import pytest

from assistant.registry import ActionRegistry, RiskLevel, UNSUPPORTED_ACTION
from assistant.safety import PathNotAllowedError, ProtectedProcessError, SafetyPolicy, ValidationError


def test_registry_has_exact_nine_actions(registry: ActionRegistry) -> None:
    expected = {
        "disk_usage",
        "find_large_files",
        "top_memory",
        "cleanup_candidates",
        "clean_temp",
        "close_apps",
        "stop_dev_daemons",
        "open_folder",
        "startup_list",
    }
    assert set(registry.specs.keys()) == expected
    assert registry.specs["clean_temp"].risk is RiskLevel.DELETE
    assert registry.specs["close_apps"].risk is RiskLevel.CHANGE
    assert registry.specs["stop_dev_daemons"].risk is RiskLevel.CHANGE
    assert registry.specs["disk_usage"].risk is RiskLevel.READ


def test_valid_find_large_files_applies_defaults(
    registry: ActionRegistry, safety_policy: SafetyPolicy, tmp_allowed_root: Path
) -> None:
    call = registry.validate_llm_payload(
        {"action": "find_large_files", "params": {}, "reply": "Ищу крупные файлы"},
        safety_policy,
    )
    assert call.action == "find_large_files"
    assert call.params["root"] == str(tmp_allowed_root.resolve(strict=False))
    assert call.params["min_mb"] == 100
    assert call.params["days"] is None
    assert call.params["limit"] == 20


def test_unknown_action_rejected(registry: ActionRegistry, safety_policy: SafetyPolicy) -> None:
    with pytest.raises(ValidationError, match="Неизвестное действие"):
        registry.validate_llm_payload(
            {"action": "Remove-Item", "params": {}, "reply": ""},
            safety_policy,
        )


def test_extra_param_rejected(registry: ActionRegistry, safety_policy: SafetyPolicy) -> None:
    with pytest.raises(ValidationError, match="Лишние параметры"):
        registry.validate_llm_payload(
            {"action": "disk_usage", "params": {"command": "whoami"}, "reply": ""},
            safety_policy,
        )


def test_extra_top_level_key_rejected(registry: ActionRegistry, safety_policy: SafetyPolicy) -> None:
    with pytest.raises(ValidationError, match="Лишние поля"):
        registry.validate_llm_payload(
            {"action": "disk_usage", "params": {}, "reply": "", "script": "del *"},
            safety_policy,
        )


def test_bool_rejected_where_int_expected(
    registry: ActionRegistry, safety_policy: SafetyPolicy
) -> None:
    with pytest.raises(ValidationError, match="целым числом"):
        registry.validate_llm_payload(
            {"action": "top_memory", "params": {"limit": True}, "reply": ""},
            safety_policy,
        )


def test_out_of_range_int_rejected(registry: ActionRegistry, safety_policy: SafetyPolicy) -> None:
    with pytest.raises(ValidationError):
        registry.validate_llm_payload(
            {"action": "find_large_files", "params": {"min_mb": -5}, "reply": ""},
            safety_policy,
        )


def test_open_folder_rejects_windows_and_traversal(
    registry: ActionRegistry, safety_policy: SafetyPolicy
) -> None:
    with pytest.raises(PathNotAllowedError):
        registry.validate_llm_payload(
            {"action": "open_folder", "params": {"path": r"C:\Windows"}, "reply": ""},
            safety_policy,
        )
    with pytest.raises(PathNotAllowedError):
        registry.validate_llm_payload(
            {"action": "open_folder", "params": {"path": r"C:\AI\..\Windows"}, "reply": ""},
            safety_policy,
        )


def test_close_apps_rejects_explorer(
    registry: ActionRegistry, safety_policy: SafetyPolicy
) -> None:
    with pytest.raises(ProtectedProcessError):
        registry.validate_llm_payload(
            {"action": "close_apps", "params": {"names": ["explorer"]}, "reply": ""},
            safety_policy,
        )


def test_unsupported_action_returns_capabilities(
    registry: ActionRegistry, safety_policy: SafetyPolicy
) -> None:
    call = registry.validate_llm_payload(
        {"action": UNSUPPORTED_ACTION, "params": {}, "reply": ""},
        safety_policy,
    )
    assert call.action == UNSUPPORTED_ACTION
    assert call.spec is None
    assert "disk_usage" in call.reply
