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
    win = MainWindow(config=cfg, config_path=tmp_path / "config.json", logger=logger, auto_update_check=False)
    assert win.windowTitle().startswith("Помощник Windows")
    assert win.tabs.count() == 2
    assert "Офлайн-режим" in win.mode_badge.text()
    win.close()


def test_mic_button_and_update_banner(qapp: QApplication, tmp_path: Path) -> None:
    from assistant.updater import UpdateInfo

    cfg = AppConfig(gemini_api_key="", allowed_roots=[str(tmp_path)], known_project_dirs=[str(tmp_path)])
    logger = ActionLogger(log_path=tmp_path / "log.jsonl")
    win = MainWindow(config=cfg, config_path=tmp_path / "config.json", logger=logger, auto_update_check=False)
    assert win.mic_btn.text() == "🎤"
    assert win.update_banner.isHidden()

    # без ключа голосовой ввод не стартует, а объясняет, что нужен ключ
    errors: list[str] = []
    win.voice.failed.connect(errors.append)
    win._toggle_voice()
    assert errors and "ключ" in errors[0]
    assert not win.voice.is_active

    win.show_update(UpdateInfo(
        version="9.9.9", tag="v9.9.9-1", page_url="https://github.com/prodainet-ui/win-assistant/releases",
        setup_url="https://github.com/prodainet-ui/win-assistant/releases/download/v9.9.9-1/WinAssistant-Setup.exe",
        setup_size=1, setup_sha256="",
    ))
    assert not win.update_banner.isHidden()
    assert "9.9.9" in win.update_label.text()
    win._skip_update()
    assert win.config.skipped_version == "9.9.9"
    assert win.update_banner.isHidden()
    win.close()


def test_voice_controller_live_flow(qapp: QApplication) -> None:
    """Контроллер передаёт промежуточный и итоговый текст в интерфейс (микрофон подменён)."""
    from assistant.ui.voice_input import VoiceInputController

    class FakeTranscriber:
        def __init__(self, api_key, *, model, on_interim, on_final, on_error, on_closed):  # noqa: ANN001
            self.cb = (on_interim, on_final, on_closed)
            self.fed: list[bytes] = []

        def start(self) -> None:
            self.cb[0]("что занимает")
            self.cb[1]("Что занимает память?")

        def feed(self, data: bytes) -> None:
            self.fed.append(data)

        def stop(self) -> None:
            self.cb[2]()

    ctrl = VoiceInputController(transcriber_factory=FakeTranscriber)
    ctrl._open_microphone = lambda: None  # type: ignore[method-assign]
    texts: list[str] = []
    finished: list[str] = []
    ctrl.text_changed.connect(texts.append)
    ctrl.finished.connect(finished.append)
    ctrl.start("key", "gemini-3.5-transcribe-live")
    qapp.processEvents()
    ctrl.stop()
    qapp.processEvents()
    assert texts[-1] == "Что занимает память?"
    assert finished == ["Что занимает память?"]
    assert not ctrl.is_active
