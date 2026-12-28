"""Вкладка «Терминал»: команды PowerShell помощника с выводом и свои команды с подтверждением."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from assistant.logger import ActionLogger
from assistant.powershell import RunRecord
from assistant.terminal import CommandCheck, CommandLevel, TerminalResult, TerminalRunner, classify_command

MAX_ASSISTANT_OUTPUT = 4000
RunInBackground = Callable[[Callable[[], Any], Callable[[Any], None], Callable[[str], None]], None]


class HistoryLineEdit(QLineEdit):
    """Поле ввода с историей команд по стрелкам ↑/↓."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.history: list[str] = []
        self._pos = 0

    def remember(self, text: str) -> None:
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self._pos = len(self.history)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 — имя метода Qt
        if event.key() == Qt.Key.Key_Up and self.history:
            self._pos = max(0, self._pos - 1)
            self.setText(self.history[self._pos])
            return
        if event.key() == Qt.Key.Key_Down and self.history:
            self._pos = min(len(self.history), self._pos + 1)
            self.setText(self.history[self._pos] if self._pos < len(self.history) else "")
            return
        super().keyPressEvent(event)


class TerminalTab(QWidget):
    # Мост из фонового потока PowerShellRunner в поток интерфейса.
    assistant_event = Signal(object)

    def __init__(
        self,
        *,
        run_bg: RunInBackground,
        logger: ActionLogger,
        runner: TerminalRunner | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._run_bg = run_bg
        self.logger = logger
        self.runner = runner or TerminalRunner()
        self._pending: CommandCheck | None = None
        self._running = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        hint = QLabel(
            "Здесь видно, какие команды PowerShell запускает помощник, и что они вернули. "
            "Можно ввести свою команду: перед запуском я покажу, что она может сделать, "
            "и попрошу подтверждение."
        )
        hint.setWordWrap(True)
        hint.setObjectName("StatusLabel")
        layout.addWidget(hint)

        self.output = QPlainTextEdit()
        self.output.setObjectName("TerminalOutput")
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(5000)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.output.setFont(mono)
        layout.addWidget(self.output, 1)

        # --- Панель подтверждения своей команды (скрыта, пока нечего подтверждать)
        self.confirm_panel = QFrame()
        self.confirm_panel.setObjectName("ReadCard")
        cp = QVBoxLayout(self.confirm_panel)
        cp.setContentsMargins(12, 10, 12, 10)
        cp.setSpacing(6)
        head = QHBoxLayout()
        self.confirm_badge = QLabel("")
        self.confirm_title = QLabel("<b>Выполнить свою команду?</b>")
        head.addWidget(self.confirm_badge)
        head.addWidget(self.confirm_title)
        head.addStretch(1)
        cp.addLayout(head)
        self.confirm_cmd = QPlainTextEdit()
        self.confirm_cmd.setObjectName("CmdPreview")
        self.confirm_cmd.setReadOnly(True)
        self.confirm_cmd.setMaximumHeight(80)
        cp.addWidget(self.confirm_cmd)
        self.confirm_reasons = QLabel("")
        self.confirm_reasons.setWordWrap(True)
        cp.addWidget(self.confirm_reasons)
        self.risk_check = QCheckBox("Я понимаю риск и хочу выполнить эту команду")
        cp.addWidget(self.risk_check)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.confirm_cancel_btn = QPushButton("Отмена")
        self.confirm_exec_btn = QPushButton("Выполнить")
        btns.addWidget(self.confirm_cancel_btn)
        btns.addWidget(self.confirm_exec_btn)
        cp.addLayout(btns)
        self.confirm_panel.hide()
        layout.addWidget(self.confirm_panel)

        # --- Строка ввода
        row = QHBoxLayout()
        self.prompt_lbl = QLabel("")
        self.prompt_lbl.setFont(mono)
        self.input_edit = HistoryLineEdit()
        self.input_edit.setPlaceholderText(
            "Своя команда PowerShell, например: Get-Process | Sort-Object CPU -Descending | Select-Object -First 5"
        )
        self.input_edit.setFont(mono)
        self.run_btn = QPushButton("Выполнить")
        self.run_btn.setObjectName("PrimaryBtn")
        self.stop_btn = QPushButton("Стоп")
        self.stop_btn.setEnabled(False)
        self.clear_btn = QPushButton("Очистить")
        row.addWidget(self.prompt_lbl)
        row.addWidget(self.input_edit, 1)
        row.addWidget(self.run_btn)
        row.addWidget(self.stop_btn)
        row.addWidget(self.clear_btn)
        layout.addLayout(row)

        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("StatusLabel")
        layout.addWidget(self.status_lbl)

        self.assistant_event.connect(self.show_assistant_run)
        self.run_btn.clicked.connect(self.submit)
        self.input_edit.returnPressed.connect(self.submit)
        self.stop_btn.clicked.connect(self.stop)
        self.clear_btn.clicked.connect(self.output.clear)
        self.confirm_exec_btn.clicked.connect(self.confirm)
        self.confirm_cancel_btn.clicked.connect(self.cancel)
        self.risk_check.toggled.connect(self._update_exec_enabled)

        self._refresh_prompt()
        self.append("# Терминал готов. Команды помощника и ваши команды появятся здесь.")

    # ------------------------------------------------------------ вывод
    def append(self, text: str) -> None:
        self.output.appendPlainText(text)
        bar = self.output.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _refresh_prompt(self) -> None:
        self.prompt_lbl.setText(f"PS {self.runner.cwd}>")

    def show_assistant_run(self, record: RunRecord) -> None:
        """Показывает запуск встроенного скрипта помощника и его вывод."""
        self.append("")
        self.append("# Помощник выполняет встроенный скрипт:")
        self.append(f"PS> {record.command}")
        out = (record.stdout or "").strip()
        if out:
            if len(out) > MAX_ASSISTANT_OUTPUT:
                out = out[:MAX_ASSISTANT_OUTPUT] + f"\n… (вывод обрезан, всего {len(record.stdout)} символов)"
            self.append(out)
        err = (record.stderr or "").strip()
        if record.error:
            self.append(f"# Ошибка: {record.error}")
        elif err:
            self.append(err)
        code = "—" if record.returncode is None else str(record.returncode)
        self.append(f"# Код завершения: {code}, время: {record.duration:.1f} с")

    def note_pending(self, title: str, command_preview: str) -> None:
        self.append("")
        self.append(f"# Помощник ждёт вашего подтверждения в чате: {title}")
        for line in command_preview.splitlines():
            self.append(f"PS> {line}" if not line.startswith("#") else line)

    def note_cancelled(self, title: str) -> None:
        self.append(f"# Отменено в чате: {title}")

    # ------------------------------------------------------------ свои команды
    def submit(self) -> None:
        if self._running or self._pending is not None:
            return
        text = self.input_edit.text().strip()
        if not text:
            return
        self.input_edit.remember(text)
        self.input_edit.clear()
        check = classify_command(text)
        if not check.allowed:
            self.append("")
            self.append(f"PS {self.runner.cwd}> {text}")
            self.append("# ⛔ Команда не выполнена: " + "; ".join(check.reasons) + ".")
            self.append("# Такие действия лучше делать вручную и только если вы точно уверены.")
            self.logger.log(
                query=text, action="terminal", params={"cwd": self.runner.cwd}, risk=check.level.value,
                status="blocked", summary="; ".join(check.reasons),
            )
            return
        self._show_confirm(check)

    def _show_confirm(self, check: CommandCheck) -> None:
        self._pending = check
        frame_name = {
            CommandLevel.READ: "ReadCard",
            CommandLevel.CHANGE: "ChangeCard",
            CommandLevel.DANGER: "DeleteCard",
        }[check.level]
        badge_name = {
            CommandLevel.READ: "BadgeRead",
            CommandLevel.CHANGE: "BadgeChange",
            CommandLevel.DANGER: "BadgeDelete",
        }[check.level]
        self.confirm_panel.setObjectName(frame_name)
        self.confirm_badge.setObjectName(badge_name)
        self.confirm_badge.setText(check.level.badge)
        for w in (self.confirm_panel, self.confirm_badge):
            w.style().unpolish(w)
            w.style().polish(w)
        if check.level is CommandLevel.DANGER:
            self.confirm_title.setText("<b>Внимание: команда может навредить системе или данным</b>")
        elif check.level is CommandLevel.CHANGE:
            self.confirm_title.setText("<b>Команда что-то изменит. Выполнить?</b>")
        else:
            self.confirm_title.setText("<b>Выполнить свою команду?</b>")
        self.confirm_cmd.setPlainText(check.command)
        self.confirm_reasons.setText("\n".join(f"• {r}" for r in check.reasons)
                                     + f"\nПапка: {self.runner.cwd}")
        self.confirm_exec_btn.setObjectName(
            "DangerBtn" if check.level is CommandLevel.DANGER
            else ("WarnBtn" if check.level is CommandLevel.CHANGE else "PrimaryBtn")
        )
        self.confirm_exec_btn.style().unpolish(self.confirm_exec_btn)
        self.confirm_exec_btn.style().polish(self.confirm_exec_btn)
        self.risk_check.setChecked(False)
        self.risk_check.setVisible(check.needs_risk_ack)
        self._update_exec_enabled()
        self.confirm_panel.show()
        self._set_input_enabled(False)

    def _update_exec_enabled(self, *_: Any) -> None:
        check = self._pending
        if check is None:
            self.confirm_exec_btn.setEnabled(False)
            return
        self.confirm_exec_btn.setEnabled(not check.needs_risk_ack or self.risk_check.isChecked())

    def _set_input_enabled(self, enabled: bool) -> None:
        self.input_edit.setEnabled(enabled)
        self.run_btn.setEnabled(enabled)

    def cancel(self) -> None:
        check = self._pending
        if check is None:
            return
        self._pending = None
        self.confirm_panel.hide()
        self._set_input_enabled(True)
        self.append("")
        self.append(f"# Отменено: {check.command}")
        self.logger.log(
            query=check.command, action="terminal", params={"cwd": self.runner.cwd}, risk=check.level.value,
            status="cancelled", summary="Отменено пользователем",
        )
        self.input_edit.setFocus()

    def confirm(self) -> None:
        check = self._pending
        if check is None or self._running:
            return
        if check.needs_risk_ack and not self.risk_check.isChecked():
            return
        self._pending = None
        self.confirm_panel.hide()
        self._running = True
        self.stop_btn.setEnabled(True)
        self.status_lbl.setText("Команда выполняется… «Стоп» прервёт её.")
        cwd = self.runner.cwd
        self.append("")
        self.append(f"PS {cwd}> {check.command}")

        def _work() -> TerminalResult:
            return self.runner.run(check.command)

        def _ok(res: TerminalResult) -> None:
            self._finish()
            if res.stdout:
                self.append(res.stdout)
            if res.stderr:
                self.append(res.stderr)
            if res.truncated:
                self.append("# … вывод обрезан (слишком длинный)")
            if res.timed_out:
                summary = f"Прервано: дольше {self.runner.timeout} с"
            elif res.stopped:
                summary = "Остановлено кнопкой «Стоп»"
            else:
                summary = f"Код завершения: {res.returncode}"
            self.append(f"# {summary}, время: {res.duration:.1f} с")
            self._refresh_prompt()
            first_line = next((ln for ln in (res.stdout or res.stderr).splitlines() if ln.strip()), "")
            self.logger.log(
                query=check.command, action="terminal", params={"cwd": cwd}, risk=check.level.value,
                status="ok" if res.success else "error",
                summary=(summary + (f" · {first_line.strip()[:120]}" if first_line else "")),
            )

        def _err(msg: str) -> None:
            self._finish()
            self.append(f"# Ошибка запуска: {msg}")
            self.logger.log(
                query=check.command, action="terminal", params={"cwd": cwd}, risk=check.level.value,
                status="error", summary=msg,
            )

        self._run_bg(_work, _ok, _err)

    def _finish(self) -> None:
        self._running = False
        self.stop_btn.setEnabled(False)
        self.status_lbl.setText("")
        self._set_input_enabled(True)
        self.input_edit.setFocus()

    def stop(self) -> None:
        if self.runner.stop():
            self.status_lbl.setText("Останавливаю команду…")
