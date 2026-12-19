"""Тесты политики безопасности (пути и процессы)."""

from __future__ import annotations

from pathlib import Path

import pytest

from assistant.safety import (
    PathNotAllowedError,
    ProtectedProcessError,
    SafetyPolicy,
    ValidationError,
)


class TestPathValidation:
    def test_allows_subpath_in_allowed_root(self, safety_policy: SafetyPolicy, tmp_allowed_root: Path) -> None:
        docs = tmp_allowed_root / "docs" / "notes.txt"
        validated = safety_policy.validate_path(str(docs))
        assert validated == docs.resolve(strict=False)

    @pytest.mark.parametrize(
        "bad_path",
        [
            r"C:\Windows",
            r"C:\Windows\System32",
            r"C:\Windows\System32\cmd.exe",
            r"c:\windows\temp",
            r"C:\Program Files",
            r"C:\Program Files\Git\git.exe",
            r"C:\Program Files (x86)\App",
            r"C:\ProgramData\Something",
            r"C:\\",
            r"C:\ ",
            r"D:\\",
            r"C:\$Recycle.Bin\S-1-5-21",
            r"C:\System Volume Information\x",
        ],
    )
    def test_rejects_forbidden_dirs_and_drive_roots(
        self, safety_policy: SafetyPolicy, bad_path: str
    ) -> None:
        with pytest.raises(PathNotAllowedError):
            safety_policy.validate_path(bad_path)

    def test_even_if_drive_root_passed_to_policy_it_is_ignored(self, tmp_path: Path) -> None:
        policy = SafetyPolicy(allowed_roots=[Path(r"C:\\"), Path(r"C:\Windows"), tmp_path])
        assert all(str(r).rstrip("\\").lower() != "c:" for r in policy.allowed_roots)
        with pytest.raises(PathNotAllowedError):
            policy.validate_path(r"C:\Windows\win.ini")

    @pytest.mark.parametrize(
        "traversal_path",
        [
            r"C:\AI\..\Windows",
            r"..\secret",
            r"%USERPROFILE%\..\..\Windows",
            "sub/../other",
        ],
    )
    def test_rejects_dotdot_traversal(
        self, safety_policy: SafetyPolicy, traversal_path: str
    ) -> None:
        with pytest.raises(PathNotAllowedError):
            safety_policy.validate_path(traversal_path)

    def test_rejects_dotdot_even_inside_allowed_root(
        self, safety_policy: SafetyPolicy, tmp_allowed_root: Path
    ) -> None:
        candidate = f"{tmp_allowed_root}\\a\\..\\b"
        with pytest.raises(PathNotAllowedError):
            safety_policy.validate_path(candidate)

    def test_rejects_path_outside_allowed_roots(self, safety_policy: SafetyPolicy) -> None:
        with pytest.raises(PathNotAllowedError):
            safety_policy.validate_path(r"D:\RandomFolder\file.txt")

    @pytest.mark.parametrize("bad", ["", "   ", r"\\server\share\file", "//server/share", "a\x00b"])
    def test_rejects_empty_unc_and_null_byte(self, safety_policy: SafetyPolicy, bad: str) -> None:
        with pytest.raises(PathNotAllowedError):
            safety_policy.validate_path(bad)


class TestProcessValidation:
    @pytest.mark.parametrize(
        "proc_name",
        [
            "explorer",
            "explorer.exe",
            "EXPLORER.EXE",
            "svchost",
            "csrss",
            "winlogon",
            "lsass",
            "dwm",
            "services",
            "System",
            "Registry",
            "powershell",
            "cmd.exe",
        ],
    )
    def test_rejects_protected_processes(self, safety_policy: SafetyPolicy, proc_name: str) -> None:
        with pytest.raises(ProtectedProcessError):
            safety_policy.validate_process_names([proc_name])

    def test_accepts_and_normalizes_normal_apps(self, safety_policy: SafetyPolicy) -> None:
        result = safety_policy.validate_process_names(["Notepad.exe", "chrome", "notepad"])
        assert result == ["Notepad", "chrome"]

    @pytest.mark.parametrize(
        "bad_name",
        [
            "notepad; calc",
            "chrome | del",
            "app$(whoami)",
            'app" --flag',
            "",
        ],
    )
    def test_rejects_injection_in_process_name(self, safety_policy: SafetyPolicy, bad_name: str) -> None:
        with pytest.raises(ValidationError):
            safety_policy.validate_process_names([bad_name])
