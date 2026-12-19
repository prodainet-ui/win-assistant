"""Карточки сообщений, результатов чтения (🟢) и подтверждения (🟡/🔴)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from assistant.actions.base import ActionPlan, ActionResult, format_mb
from assistant.registry import RiskLevel

MAX_VISIBLE_ITEMS = 500


class MessageBubble(QFrame):
    def __init__(self, text: str, *, is_user: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("UserBubble" if is_user else "AssistantBubble")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        role_label = QLabel("Вы" if is_user else "Помощник Windows")
        role_label.setObjectName("StatusLabel")
        body = QLabel(text)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(role_label)
        layout.addWidget(body)


class ReadResultCard(QFrame):
    """Карточка результата для read-действий и отчётов о выполнении."""

    def __init__(self, title: str, result: ActionResult, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ReadCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        badge = QLabel("🟢 Результат" if result.success else "🔴 Ошибка")
        badge.setObjectName("BadgeRead" if result.success else "BadgeDelete")
        title_lbl = QLabel(f"<b>{title}</b>")
        header.addWidget(badge)
        header.addWidget(title_lbl)
        header.addStretch(1)
        layout.addLayout(header)

        summary = QLabel(result.message)
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(summary)

        if result.columns and result.rows:
            table = QTableWidget(len(result.rows), len(result.columns))
            table.setHorizontalHeaderLabels([hdr for _, hdr in result.columns])
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setAlternatingRowColors(True)
            table.verticalHeader().setVisible(False)
            table.horizontalHeader().setStretchLastSection(True)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            table.setSortingEnabled(False)

            for r_idx, row in enumerate(result.rows):
                for c_idx, (key, _) in enumerate(result.columns):
                    val = row.get(key, "") if isinstance(row, dict) else ""
                    item = QTableWidgetItem(str(val))
                    table.setItem(r_idx, c_idx, item)

            table.resizeColumnsToContents()
            row_h = 26
            desired_h = min(320, max(90, 32 + len(result.rows) * row_h))
            table.setMinimumHeight(desired_h)
            table.setMaximumHeight(360)
            layout.addWidget(table)


class ConfirmActionCard(QFrame):
    """Карточка подтверждения 🟡/🔴: галочки, сумма размера, лимит 500 строк + сводная строка."""

    confirmed = Signal(object, list)   # (ActionPlan, list[str] selected_ids)
    cancelled = Signal(object)         # (ActionPlan,)

    def __init__(self, plan: ActionPlan, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plan = plan
        self._resolved = False
        self._overflow_items = plan.items[MAX_VISIBLE_ITEMS:]
        self._visible_items = plan.items[:MAX_VISIBLE_ITEMS]
        self._overflow_row_idx: int | None = None
        self._updating_checks = False

        is_delete = plan.risk is RiskLevel.DELETE
        self.setObjectName("DeleteCard" if is_delete else "ChangeCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # Заголовок
        header = QHBoxLayout()
        badge = QLabel(plan.risk.badge)
        badge.setObjectName("BadgeDelete" if is_delete else "BadgeChange")
        title_lbl = QLabel(f"<b>{plan.title}</b>")
        header.addWidget(badge)
        header.addWidget(title_lbl)
        header.addStretch(1)
        layout.addLayout(header)

        summary_lbl = QLabel(plan.summary)
        summary_lbl.setWordWrap(True)
        layout.addWidget(summary_lbl)

        # Панель выбора и живой счётчик
        sel_bar = QHBoxLayout()
        self.select_all_btn = QPushButton("Выбрать все")
        self.select_none_btn = QPushButton("Снять все")
        self.counter_lbl = QLabel("")
        self.counter_lbl.setObjectName("StatusLabel")
        sel_bar.addWidget(self.select_all_btn)
        sel_bar.addWidget(self.select_none_btn)
        sel_bar.addStretch(1)
        sel_bar.addWidget(self.counter_lbl)
        if plan.items:
            layout.addLayout(sel_bar)

        # Таблица объектов с галочками (не более 500 строк + 1 сводная)
        self.table: QTableWidget | None = None
        if plan.items:
            total_rows = len(self._visible_items) + (1 if self._overflow_items else 0)
            col_count = len(plan.columns)
            self.table = QTableWidget(total_rows, col_count)
            self.table.setHorizontalHeaderLabels([hdr for _, hdr in plan.columns])
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setAlternatingRowColors(True)
            self.table.verticalHeader().setVisible(False)
            self.table.horizontalHeader().setStretchLastSection(True)
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

            for r_idx, c_item in enumerate(self._visible_items):
                for c_idx, (key, _) in enumerate(plan.columns):
                    text = str(c_item.columns.get(key, ""))
                    tw_item = QTableWidgetItem(text)
                    if c_idx == 0:
                        tw_item.setFlags(
                            Qt.ItemFlag.ItemIsEnabled
                            | Qt.ItemFlag.ItemIsUserCheckable
                            | Qt.ItemFlag.ItemIsSelectable
                        )
                        tw_item.setCheckState(
                            Qt.CheckState.Checked if c_item.checked else Qt.CheckState.Unchecked
                        )
                    self.table.setItem(r_idx, c_idx, tw_item)

            if self._overflow_items:
                rest_count = len(self._overflow_items)
                rest_bytes = sum(i.size_bytes for i in self._overflow_items)
                rest_text = f"…и ещё {rest_count} файлов, {format_mb(rest_bytes)}"
                self._overflow_row_idx = len(self._visible_items)

                first_item = QTableWidgetItem(rest_text)
                first_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsSelectable
                )
                first_item.setCheckState(Qt.CheckState.Checked)
                font = first_item.font()
                font.setItalic(True)
                first_item.setFont(font)
                self.table.setItem(self._overflow_row_idx, 0, first_item)
                for c_idx in range(1, col_count):
                    empty = QTableWidgetItem("")
                    self.table.setItem(self._overflow_row_idx, c_idx, empty)
                if col_count > 1:
                    self.table.setSpan(self._overflow_row_idx, 0, 1, col_count)

            self.table.resizeColumnsToContents()
            desired_h = min(300, max(90, 32 + min(total_rows, 10) * 26))
            self.table.setMinimumHeight(desired_h)
            self.table.setMaximumHeight(320)
            self.table.itemChanged.connect(self._on_item_changed)
            layout.addWidget(self.table)

        # Свёрнутый блок показа точной команды PowerShell
        self.toggle_cmd_btn = QToolButton()
        self.toggle_cmd_btn.setObjectName("ToggleBtn")
        self.toggle_cmd_btn.setText("Показать команду PowerShell ▸")
        self.toggle_cmd_btn.setCheckable(True)
        self.toggle_cmd_btn.setChecked(False)
        self.cmd_preview = QPlainTextEdit(plan.command_preview)
        self.cmd_preview.setObjectName("CmdPreview")
        self.cmd_preview.setReadOnly(True)
        self.cmd_preview.setMaximumHeight(90)
        self.cmd_preview.setVisible(False)
        self.toggle_cmd_btn.toggled.connect(self._on_toggle_cmd)
        layout.addWidget(self.toggle_cmd_btn)
        layout.addWidget(self.cmd_preview)

        # Кнопки Выполнить / Отмена
        btn_row = QHBoxLayout()
        self.state_lbl = QLabel("")
        self.state_lbl.setObjectName("StatusLabel")
        btn_row.addWidget(self.state_lbl)
        btn_row.addStretch(1)

        self.cancel_btn = QPushButton("Отмена")
        self.exec_btn = QPushButton("Выполнить")
        self.exec_btn.setObjectName("DangerBtn" if is_delete else "WarnBtn")
        if not plan.items:
            self.exec_btn.setEnabled(False)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.exec_btn)
        layout.addLayout(btn_row)

        self.select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        self.select_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        self.exec_btn.clicked.connect(self._on_confirm)
        self.cancel_btn.clicked.connect(self._on_cancel)

        self._update_summary_counter()

    def _on_toggle_cmd(self, checked: bool) -> None:
        self.cmd_preview.setVisible(checked)
        self.toggle_cmd_btn.setText(
            "Скрыть команду PowerShell ▾" if checked else "Показать команду PowerShell ▸"
        )

    def _set_all_checked(self, checked: bool) -> None:
        if self.table is None or self._resolved:
            return
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self._updating_checks = True
        try:
            for r_idx in range(self.table.rowCount()):
                item = self.table.item(r_idx, 0)
                if item is not None and (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                    item.setCheckState(state)
        finally:
            self._updating_checks = False
        self._update_summary_counter()

    def _on_item_changed(self, _item: QTableWidgetItem) -> None:
        if self._updating_checks:
            return
        self._update_summary_counter()

    def get_selected_ids(self) -> list[str]:
        if self.table is None:
            return []
        ids: list[str] = []
        for r_idx, c_item in enumerate(self._visible_items):
            tw = self.table.item(r_idx, 0)
            if tw is not None and tw.checkState() == Qt.CheckState.Checked:
                ids.append(c_item.id)
        if self._overflow_row_idx is not None:
            tw_over = self.table.item(self._overflow_row_idx, 0)
            if tw_over is not None and tw_over.checkState() == Qt.CheckState.Checked:
                ids.extend(c_item.id for c_item in self._overflow_items)
        return ids

    def _selected_bytes(self) -> int:
        if self.table is None:
            return 0
        total = 0
        for r_idx, c_item in enumerate(self._visible_items):
            tw = self.table.item(r_idx, 0)
            if tw is not None and tw.checkState() == Qt.CheckState.Checked:
                total += c_item.size_bytes
        if self._overflow_row_idx is not None:
            tw_over = self.table.item(self._overflow_row_idx, 0)
            if tw_over is not None and tw_over.checkState() == Qt.CheckState.Checked:
                total += sum(c_item.size_bytes for c_item in self._overflow_items)
        return total

    def _update_summary_counter(self) -> None:
        ids = self.get_selected_ids()
        total_bytes = self._selected_bytes()
        if total_bytes > 0:
            self.counter_lbl.setText(f"Выбрано: {len(ids)} ({format_mb(total_bytes)})")
        else:
            self.counter_lbl.setText(f"Выбрано: {len(ids)} из {len(self.plan.items)}")
        if not self._resolved:
            self.exec_btn.setEnabled(bool(ids))

    def set_resolved(self, status_text: str) -> None:
        self._resolved = True
        self.exec_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.select_all_btn.setEnabled(False)
        self.select_none_btn.setEnabled(False)
        if self.table is not None:
            self.table.setEnabled(False)
        self.state_lbl.setText(status_text)

    def _on_confirm(self) -> None:
        if self._resolved:
            return
        ids = self.get_selected_ids()
        if not ids:
            return
        self.set_resolved("Выполняется…")
        self.confirmed.emit(self.plan, ids)

    def _on_cancel(self) -> None:
        if self._resolved:
            return
        self.set_resolved("Отменено пользователем.")
        self.cancelled.emit(self.plan)
