"""Тесты read-действий и безопасности PowerShellRunner."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import pytest

from assistant.actions import (
    cleanup_candidates,
    disk_usage,
    find_large_files,
    open_folder,
    startup_list,
    top_memory,
)
from assistant.actions.base import ActionContext
from assistant.config import AppConfig
from assistant.powershell import PowerShellRunner
from assistant.safety import PathNotAllowedError, SafetyError, SafetyPolicy


class _FakePS:
    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any] | None, Any]] = []

    def run_script(
        self,
        script_name: str,
        params: dict[str, Any] | None = None,
        stdin_data: Any = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        self.calls.append((script_name, params, stdin_data))
        return self.responses.get(script_name, {})

    def format_command_preview(
        self,
        script_name: str,
        params: dict[str, Any] | None = None,
        stdin_summary: str | None = None,
    ) -> str:
        return f"powershell.exe -File {script_name}"


class TestPowerShellRunnerSecurity:
    @pytest.mark.parametrize(
        "bad_script",
        [
            r"..\evil.ps1",
            r"C:\Windows\evil.ps1",
            "sub/script.ps1",
            "not_exists.ps1",
            "run.bat",
            "script.ps1; whoami",
        ],
    )
    def test_rejects_scripts_outside_ps_dir(self, bad_script: str) -> None:
        runner = PowerShellRunner()
        with pytest.raises(SafetyError):
            runner.resolve_script(bad_script)

    def test_allows_builtin_script_via_file_flag(self) -> None:
        runner = PowerShellRunner()
        argv = runner.build_argv("disk_usage.ps1")
        assert "-File" in argv
        assert "-Command" not in argv
        assert argv[-1].endswith("disk_usage.ps1")


def test_find_large_files_on_tmp_path(tmp_allowed_root: Path, test_config: AppConfig) -> None:
    target = tmp_allowed_root / "files"
    target.mkdir()
    big_recent = target / "big_recent.bin"
    big_old = target / "big_old.bin"
    small = target / "small.bin"

    big_recent.write_bytes(b"a" * (3 * 1024 * 1024))  # 3 MB
    big_old.write_bytes(b"b" * (2 * 1024 * 1024))     # 2 MB
    small.write_bytes(b"c" * (100 * 1024))            # 0.1 MB

    old_ts = time.time() - 10 * 86400
    os.utime(big_old, (old_ts, old_ts))

    ctx = ActionContext(
        config=test_config,
        safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
        ps=PowerShellRunner(),
    )

    res_all = find_large_files.run({"root": str(target), "min_mb": 1, "days": None, "limit": 10}, ctx)
    assert res_all.success
    paths_all = [Path(r["path"]).name for r in res_all.rows]
    assert paths_all == ["big_recent.bin", "big_old.bin"]

    res_days = find_large_files.run({"root": str(target), "min_mb": 1, "days": 3, "limit": 10}, ctx)
    paths_days = [Path(r["path"]).name for r in res_days.rows]
    assert paths_days == ["big_recent.bin"]

    res_limit = find_large_files.run({"root": str(target), "min_mb": 1, "days": None, "limit": 1}, ctx)
    assert len(res_limit.rows) == 1
    assert Path(res_limit.rows[0]["path"]).name == "big_recent.bin"


def test_cleanup_candidates_on_tmp_path(tmp_allowed_root: Path, test_config: AppConfig) -> None:
    temp_dir = tmp_allowed_root / "temp_test"
    dl_dir = tmp_allowed_root / "downloads_test"
    gradle_dir = tmp_allowed_root / "gradle_test"
    for d in (temp_dir, dl_dir, gradle_dir):
        d.mkdir()

    (temp_dir / "t1.tmp").write_bytes(b"x" * 1024 * 1024)
    (dl_dir / "d1.zip").write_bytes(b"y" * 2 * 1024 * 1024)
    (gradle_dir / "g1.jar").write_bytes(b"z" * 512 * 1024)

    ctx = ActionContext(
        config=test_config,
        safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
        ps=PowerShellRunner(),
        temp_dir=temp_dir,
        downloads_dir=dl_dir,
        gradle_cache_dir=gradle_dir,
    )
    res = cleanup_candidates.run({}, ctx)
    assert res.success
    assert len(res.rows) == 3
    by_cat = {r["category"]: int(r["size_bytes"]) for r in res.rows}
    assert by_cat["Временные файлы (%TEMP%)"] == 1024 * 1024
    assert by_cat["Загрузки"] == 2 * 1024 * 1024
    assert by_cat["Кэш Gradle"] == 512 * 1024


def test_mocked_read_actions(tmp_allowed_root: Path, test_config: AppConfig) -> None:
    fake_ps = _FakePS(
        {
            "disk_usage.ps1": {
                "items": [{"drive": "C:\\", "label": "OS", "format": "NTFS", "total_gb": 500, "used_gb": 200, "free_gb": 300, "free_percent": 60}]
            },
            "top_memory.ps1": {
                "items": [{"name": "chrome", "memory_mb": 1200.5, "pid": 42}]
            },
            "startup_list.ps1": {
                "items": [{"name": "MyTool", "command": r"C:\Tools\mytool.exe", "location": "HKCU Run"}]
            },
            "open_folder.ps1": {
                "opened": str(tmp_allowed_root),
            },
        }
    )
    ctx = ActionContext(
        config=test_config,
        safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
        ps=fake_ps,  # type: ignore[arg-type]
    )

    assert len(disk_usage.run({}, ctx).rows) == 1
    assert top_memory.run({"limit": 5}, ctx).rows[0]["name"] == "chrome"
    assert startup_list.run({}, ctx).rows[0]["name"] == "MyTool"
    assert open_folder.run({"path": str(tmp_allowed_root)}, ctx).success

    with pytest.raises(PathNotAllowedError):
        open_folder.run({"path": r"C:\Windows"}, ctx)
