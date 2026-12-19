"""Smoke-тесты UI (PySide6) в offscreen-режиме."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from assistant.actions.base import ActionPlan, CandidateItem
from assistant.config import AppConfig
from assistant.logger import ActionLogger
from assistant.registry import RiskLevel
from assistant.ui.cards import ConfirmActionCard, MAX_VISIBLE_ITEMS
from assistant.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_confirm_card_caps_rows_at_500_with_summary_row(qapp: QApplication) -> None:
    total_items = 620
    one_mb = 1024 * 1024
    items = [
        CandidateItem(
            id=f"temp:{i}",
            label=f"file_{i}.tmp",
            columns={"size_mb": "1.00", "modified": "2026-12-01", "path": f"C:\\Temp\\file_{i}.tmp"},
            size_bytes=one_mb,
            checked=True,
            payload=f"C:\\Temp\\file_{i}.tmp",
        )
        for i in range(total_items)
    ]
    plan = ActionPlan(
        action="clean_temp",
        risk=RiskLevel.DELETE,
        title="Очистка %TEMP% (в Корзину)",
        summary="Тестовый план на 620 файлов",
        columns=[("size_mb", "Размер (МБ)"), ("modified", "Изменён"), ("path", "Файл")],
        items=items,
        command_preview="powershell.exe -File recycle_files.ps1",
    )

    card = ConfirmActionCard(plan)
    assert card.table is not None
    assert card.table.rowCount() == MAX_VISIBLE_ITEMS + 1

    summary_cell = card.table.item(MAX_VISIBLE_ITEMS, 0)
    assert summary_cell is not None
    assert "…и ещё 120 файлов" in summary_cell.text()
    assert "120.00 МБ" in summary_cell.text()

    # Когда все отмечены — выбраны все 620 ID
    assert len(card.get_selected_ids()) == total_items

    # Если снять галочку со сводной строки — остаются первые 500 ID
    summary_cell.setCheckState(Qt.CheckState.Unchecked)
    assert len(card.get_selected_ids()) == MAX_VISIBLE_ITEMS

    card.close()


def test_main_window_initializes_offscreen(qapp: QApplication, tmp_path: Path) -> None:
    cfg = AppConfig(
        gemini_api_key="",
        allowed_roots=[str(tmp_path)],
        known_project_dirs=[str(tmp_path)],
    )
    logger = ActionLogger(log_path=tmp_path / "log.jsonl")
    win = MainWindow(config=cfg, config_path=tmp_path / "config.json", logger=logger)
    assert win.windowTitle() == "Помощник Windows"
    assert win.tabs.count() == 2
    assert "Офлайн-режим" in win.mode_badge.text()
    win.close()
