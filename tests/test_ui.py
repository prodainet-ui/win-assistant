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
    assert win.tabs.count() == 3
    assert [win.tabs.tabText(i) for i in range(3)] == ["Чат", "Терминал", "Журнал"]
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


# ------------------------------------------------------------------ вкладка «Терминал»
class _FakeTerminalRunner:
    def __init__(self) -> None:
        self.cwd = "C:\\Users\\me"
        self.timeout = 120
        self.ran: list[str] = []

    def run(self, command: str):  # noqa: ANN201
        from assistant.terminal import TerminalResult

        self.ran.append(command)
        return TerminalResult(command=command, stdout="вывод команды", stderr="", returncode=0,
                              cwd=self.cwd, duration=0.1)

    def stop(self) -> bool:
        return False


def _make_terminal(tmp_path: Path):  # noqa: ANN202
    from assistant.ui.terminal_tab import TerminalTab

    def run_sync(fn, ok, err):  # noqa: ANN001
        try:
            ok(fn())
        except Exception as exc:  # noqa: BLE001
            err(str(exc))

    logger = ActionLogger(log_path=tmp_path / "log.jsonl")
    runner = _FakeTerminalRunner()
    tab = TerminalTab(run_bg=run_sync, logger=logger, runner=runner)  # type: ignore[arg-type]
    return tab, runner, logger


def test_terminal_read_command_asks_then_runs(qapp: QApplication, tmp_path: Path) -> None:
    tab, runner, logger = _make_terminal(tmp_path)
    tab.input_edit.setText("Get-Process | Select-Object -First 3")
    tab.submit()
    assert not tab.confirm_panel.isHidden()
    assert runner.ran == []  # без подтверждения ничего не запускается
    assert tab.risk_check.isHidden()
    assert tab.confirm_exec_btn.isEnabled()
    tab.confirm()
    assert runner.ran == ["Get-Process | Select-Object -First 3"]
    assert tab.confirm_panel.isHidden()
    assert "вывод команды" in tab.output.toPlainText()
    entry = logger.read_recent(limit=1)[-1]
    assert entry["action"] == "terminal" and entry["status"] == "ok"


def test_terminal_danger_needs_risk_checkbox(qapp: QApplication, tmp_path: Path) -> None:
    tab, runner, _ = _make_terminal(tmp_path)
    tab.input_edit.setText("Remove-Item C:\\AI\\old -Recurse")
    tab.submit()
    assert not tab.confirm_panel.isHidden()
    assert not tab.risk_check.isHidden()
    assert "Удаляет" in tab.confirm_reasons.text()
    assert not tab.confirm_exec_btn.isEnabled()
    tab.confirm()
    assert runner.ran == []
    tab.risk_check.setChecked(True)
    assert tab.confirm_exec_btn.isEnabled()
    tab.confirm()
    assert runner.ran == ["Remove-Item C:\\AI\\old -Recurse"]


def test_terminal_cancel_and_blocked(qapp: QApplication, tmp_path: Path) -> None:
    tab, runner, logger = _make_terminal(tmp_path)
    tab.input_edit.setText("Stop-Process -Name notepad")
    tab.submit()
    tab.cancel()
    assert tab.confirm_panel.isHidden()
    assert "Отменено" in tab.output.toPlainText()

    tab.input_edit.setText("Format-Volume -DriveLetter D")
    tab.submit()
    assert tab.confirm_panel.isHidden()
    assert "не выполнена" in tab.output.toPlainText()
    assert runner.ran == []
    statuses = [e["status"] for e in logger.read_recent(limit=10)]
    assert "cancelled" in statuses and "blocked" in statuses


def test_terminal_shows_assistant_scripts(qapp: QApplication, tmp_path: Path) -> None:
    from assistant.powershell import RunRecord

    tab, _, _ = _make_terminal(tmp_path)
    tab.show_assistant_run(RunRecord(
        script_name="disk_usage.ps1",
        command="powershell.exe -NoProfile -File disk_usage.ps1",
        stdout='{"drives": []}', returncode=0, duration=0.3,
    ))
    text = tab.output.toPlainText()
    assert "PS> powershell.exe -NoProfile -File disk_usage.ps1" in text
    assert '{"drives": []}' in text
    tab.note_pending("Очистка %TEMP%", "powershell.exe -File recycle_files.ps1\n# stdin: 3 файла")
    assert "ждёт вашего подтверждения" in tab.output.toPlainText()
