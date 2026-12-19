"""Тесты изменяющих и удаляющих действий (только с подменой, без реального удаления/закрытия)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from assistant.actions import clean_temp, close_apps, stop_dev_daemons
from assistant.actions.base import ActionContext, CandidateItem
from assistant.config import AppConfig, resolve_java_home
from assistant.powershell import PowerShellRunner
from assistant.registry import RiskLevel
from assistant.safety import ProtectedProcessError, SafetyPolicy


class _MockPS:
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
        return f"powershell.exe -File {script_name} ({stdin_summary or ''})"


class TestCleanTemp:
    def test_preview_selects_only_files_older_than_days_and_execute_uses_batch_recycle(
        self, tmp_allowed_root: Path, test_config: AppConfig
    ) -> None:
        temp_dir = tmp_allowed_root / "temp"
        sub = temp_dir / "nested"
        sub.mkdir(parents=True, exist_ok=True)

        old_root = temp_dir / "old_root.tmp"
        old_nested = sub / "old_nested.log"
        fresh_file = temp_dir / "fresh.tmp"

        old_root.write_bytes(b"a" * 2048)
        old_nested.write_bytes(b"b" * 4096)
        fresh_file.write_bytes(b"c" * 1024)

        old_ts = time.time() - 5 * 86400
        os.utime(old_root, (old_ts, old_ts))
        os.utime(old_nested, (old_ts, old_ts))

        recycled_batches: list[list[Path]] = []

        def fake_recycle(paths: list[Path]) -> dict[str, Any]:
            recycled_batches.append(paths)
            return {
                "deleted": [{"path": str(p), "size_bytes": p.stat().st_size} for p in paths],
                "skipped": [],
                "deleted_count": len(paths),
                "skipped_count": 0,
                "deleted_bytes": sum(p.stat().st_size for p in paths),
            }

        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=PowerShellRunner(),  # list_temp_files.ps1 — только чтение
            recycle_fn=fake_recycle,
            temp_dir=temp_dir,
        )

        plan = clean_temp.preview({"older_than_days": 2}, ctx)
        assert plan.risk is RiskLevel.DELETE
        found_names = {Path(str(item.payload)).name for item in plan.items}
        assert found_names == {"old_root.tmp", "old_nested.log"}
        assert "fresh.tmp" not in found_names
        assert "nested" not in found_names

        result = clean_temp.execute(plan, [item.id for item in plan.items], ctx)
        assert result.success
        assert len(recycled_batches) == 1  # один вызов на всю пачку!
        assert {p.name for p in recycled_batches[0]} == {"old_root.tmp", "old_nested.log"}
        # Реальные файлы не тронуты (подмена)
        assert old_root.exists() and fresh_file.exists()

    def test_batch_report_includes_skipped_locked_files(
        self, tmp_allowed_root: Path, test_config: AppConfig
    ) -> None:
        f1 = tmp_allowed_root / "a.tmp"
        f2 = tmp_allowed_root / "locked.tmp"
        f1.write_bytes(b"1" * 100)
        f2.write_bytes(b"2" * 200)

        mock_ps = _MockPS(
            {
                "list_temp_files.ps1": {
                    "items": [
                        {"path": str(f1), "size_bytes": 100, "size_mb": 0.0, "modified": "2026-12-01"},
                        {"path": str(f2), "size_bytes": 200, "size_mb": 0.0, "modified": "2026-12-01"},
                    ],
                    "skipped_locked": 1,
                },
                "recycle_files.ps1": {
                    "deleted": [{"path": str(f1), "size_bytes": 100}],
                    "skipped": [{"path": str(f2), "reason": "Файл занят другим процессом"}],
                    "deleted_count": 1,
                    "skipped_count": 1,
                    "deleted_bytes": 100,
                },
            }
        )
        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=mock_ps,  # type: ignore[arg-type]
            temp_dir=tmp_allowed_root,
        )
        plan = clean_temp.preview({"older_than_days": 2}, ctx)
        assert "Пропущено занятых файлов: 1" in plan.summary

        result = clean_temp.execute(plan, [i.id for i in plan.items], ctx)
        assert "Отправлено в Корзину: 1" in result.message
        assert "Пропущено: 1" in result.message
        assert any("занят" in r["detail"] for r in result.rows)

        recycle_call = [c for c in mock_ps.calls if c[0] == "recycle_files.ps1"][0]
        assert recycle_call[1] == {"AllowedRoot": str(tmp_allowed_root.resolve())}

    def test_tampered_plan_path_outside_temp_is_not_deleted(
        self, tmp_allowed_root: Path, test_config: AppConfig
    ) -> None:
        temp_dir = tmp_allowed_root / "temp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        other_allowed_dir = tmp_allowed_root / "documents"
        other_allowed_dir.mkdir(parents=True, exist_ok=True)

        inside_temp = temp_dir / "old.tmp"
        outside_file = other_allowed_dir / "report.docx"
        inside_temp.write_bytes(b"a" * 512)
        outside_file.write_bytes(b"important")

        old_ts = time.time() - 5 * 86400
        os.utime(inside_temp, (old_ts, old_ts))

        recycled_batches: list[list[Path]] = []

        def fake_recycle(paths: list[Path]) -> dict[str, Any]:
            recycled_batches.append(paths)
            return {
                "deleted": [{"path": str(p), "size_bytes": p.stat().st_size} for p in paths],
                "skipped": [],
                "deleted_count": len(paths),
                "skipped_count": 0,
                "deleted_bytes": sum(p.stat().st_size for p in paths),
            }

        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=PowerShellRunner(),
            recycle_fn=fake_recycle,
            temp_dir=temp_dir,
        )
        plan = clean_temp.preview({"older_than_days": 2}, ctx)
        plan.items.append(
            CandidateItem(
                id="tampered:outside",
                label=str(outside_file),
                columns={"size_mb": "0.00", "modified": "", "path": str(outside_file)},
                size_bytes=outside_file.stat().st_size,
                checked=True,
                payload=str(outside_file),
            )
        )
        plan.items.append(
            CandidateItem(
                id="tampered:windows",
                label=r"C:\Windows\win.ini",
                columns={"size_mb": "0.00", "modified": "", "path": r"C:\Windows\win.ini"},
                size_bytes=10,
                checked=True,
                payload=r"C:\Windows\win.ini",
            )
        )

        # Все пункты выбраны: удаляется только файл внутри TEMP, остальные пропускаются
        result = clean_temp.execute(plan, [i.id for i in plan.items], ctx)
        assert len(recycled_batches) == 1
        assert recycled_batches[0] == [inside_temp.resolve()]
        assert outside_file.exists()
        skipped_rows = [r for r in result.rows if r["status"] == "Пропущен"]
        assert any(
            str(outside_file.resolve()) in r["path"] and "вне папки TEMP" in r["detail"]
            for r in skipped_rows
        )
        assert any(r"C:\Windows\win.ini" in r["path"] for r in skipped_rows)

        # Выбран только подложенный путь вне TEMP: recycle_fn вообще не вызывается
        recycled_batches.clear()
        result_only_outside = clean_temp.execute(plan, ["tampered:outside"], ctx)
        assert recycled_batches == []
        assert outside_file.exists()
        assert "Пропущено: 1" in result_only_outside.message

    def test_recycle_files_ps1_rejects_paths_outside_allowed_root(
        self, tmp_allowed_root: Path
    ) -> None:
        temp_dir = tmp_allowed_root / "temp"
        other_dir = tmp_allowed_root / "other"
        temp_dir.mkdir(parents=True, exist_ok=True)
        other_dir.mkdir(parents=True, exist_ok=True)
        outside = other_dir / "keep.txt"
        outside.write_text("не удалять", encoding="utf-8")

        report = PowerShellRunner().run_script(
            "recycle_files.ps1",
            params={"AllowedRoot": str(temp_dir)},
            stdin_data=[str(outside), str(temp_dir / ".." / "other" / "keep.txt")],
        )
        assert report["deleted_count"] == 0
        assert report["skipped_count"] == 2
        assert outside.exists()
        assert "вне разрешённой папки" in report["skipped"][0]["reason"]


class TestCloseApps:
    def test_refuses_protected_process_request(
        self, tmp_allowed_root: Path, test_config: AppConfig
    ) -> None:
        mock_ps = _MockPS({})
        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=mock_ps,  # type: ignore[arg-type]
        )
        with pytest.raises(ProtectedProcessError):
            close_apps.preview({"names": ["explorer"]}, ctx)
        assert mock_ps.calls == []

    def test_never_closes_system_process_even_if_returned_by_mock_list(
        self, tmp_allowed_root: Path, test_config: AppConfig
    ) -> None:
        mock_ps = _MockPS(
            {
                "list_window_processes.ps1": {
                    "items": [
                        {"pid": 100, "name": "explorer", "title": "Рабочий стол", "memory_mb": 120},
                        {"pid": 200, "name": "svchost", "title": "Service", "memory_mb": 40},
                        {"pid": 300, "name": "notepad", "title": "Безымянный — Блокнот", "memory_mb": 25},
                    ]
                },
                "close_window_processes.ps1": {
                    "closed": [],
                    "still_running": [{"pid": 300, "name": "notepad", "title": "Безымянный — Блокнот"}],
                    "skipped": [],
                },
            }
        )
        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=mock_ps,  # type: ignore[arg-type]
        )
        plan = close_apps.preview({"names": ["notepad"]}, ctx)
        assert len(plan.items) == 1
        assert plan.items[0].payload["name"] == "notepad"

        result = close_apps.execute(plan, [plan.items[0].id], ctx)
        assert result.follow_up_plan is not None
        assert result.follow_up_plan.extra["mode"] == "force"
        assert result.follow_up_plan.items[0].payload["pid"] == 300

        # Убеждаемся, что explorer/svchost не ушли в close_window_processes.ps1
        close_call = [c for c in mock_ps.calls if c[0] == "close_window_processes.ps1"][0]
        sent_names = [t["name"] for t in close_call[2]["targets"]]
        assert sent_names == ["notepad"]


class TestStopDevDaemons:
    def test_discovers_gradlew_up_to_depth_2(
        self, tmp_allowed_root: Path, test_config: AppConfig
    ) -> None:
        d0 = tmp_allowed_root / "gradlew.bat"
        d1 = tmp_allowed_root / "proj1" / "gradlew.bat"
        d2 = tmp_allowed_root / "group" / "proj2" / "gradlew.bat"
        d3 = tmp_allowed_root / "a" / "b" / "c" / "gradlew.bat"
        ignored = tmp_allowed_root / ".venv" / "gradlew.bat"

        for f in (d0, d1, d2, d3, ignored):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("@echo off\n", encoding="utf-8")

        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=_MockPS({}),  # type: ignore[arg-type]
        )
        found = stop_dev_daemons.discover_gradlew_files([str(tmp_allowed_root)], ctx, max_depth=2)
        found_set = {p.resolve() for p in found}
        assert d0.resolve() in found_set
        assert d1.resolve() in found_set
        assert d2.resolve() in found_set
        assert d3.resolve() not in found_set
        assert ignored.resolve() not in found_set

    def test_resolve_java_home_config_then_jdks(self, tmp_path: Path) -> None:
        cfg_jdk = tmp_path / "cfg_jdk"
        (cfg_jdk / "bin").mkdir(parents=True)
        (cfg_jdk / "bin" / "java.exe").write_bytes(b"")

        home_jdk = tmp_path / "home" / ".jdks" / "temurin-21"
        (home_jdk / "bin").mkdir(parents=True)
        (home_jdk / "bin" / "java.exe").write_bytes(b"")

        cfg_with_explicit = AppConfig(java_home=str(cfg_jdk))
        assert resolve_java_home(cfg_with_explicit, home_dir=tmp_path / "home", env_java_home="") == cfg_jdk

        cfg_empty = AppConfig(java_home="")
        assert resolve_java_home(cfg_empty, home_dir=tmp_path / "home", env_java_home="") == home_jdk


@pytest.mark.skipif(sys.platform != "win32", reason="нужен настоящий PowerShell")
class TestListTempFilesFast:
    def _make_old_files(self, folder: Path, count: int) -> None:
        old_ts = time.time() - 10 * 86400
        for i in range(count):
            sub = folder / f"d{i % 20}"
            sub.mkdir(parents=True, exist_ok=True)
            f = sub / f"f{i}.tmp"
            f.write_bytes(b"x" * (i % 50 + 1))
            os.utime(f, (old_ts, old_ts))

    def test_limits_list_and_reports_totals(
        self, tmp_allowed_root: Path, test_config: AppConfig, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        temp_dir = tmp_allowed_root / "temp"
        self._make_old_files(temp_dir, 30)
        monkeypatch.setattr(clean_temp, "MAX_ITEMS", 10)
        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=PowerShellRunner(),
            temp_dir=temp_dir,
        )
        plan = clean_temp.preview({"older_than_days": 2}, ctx)
        assert len(plan.items) == 10
        assert "30" in plan.summary and "Показаны 10" in plan.summary
        sizes = [item.size_bytes for item in plan.items]
        assert sizes == sorted(sizes, reverse=True)  # самые крупные — первыми

    def test_many_files_scanned_quickly(self, tmp_allowed_root: Path, test_config: AppConfig) -> None:
        temp_dir = tmp_allowed_root / "temp"
        self._make_old_files(temp_dir, 3000)
        ctx = ActionContext(
            config=test_config,
            safety=SafetyPolicy(allowed_roots=[tmp_allowed_root]),
            ps=PowerShellRunner(),
            temp_dir=temp_dir,
        )
        started = time.monotonic()
        plan = clean_temp.preview({"older_than_days": 2}, ctx)
        elapsed = time.monotonic() - started
        assert len(plan.items) == 2000
        assert "3000" in plan.summary
        assert elapsed < 30, f"предпросмотр занял {elapsed:.1f} с"
