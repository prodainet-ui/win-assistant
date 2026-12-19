"""Главное окно приложения «Помощник Windows» (PySide6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThreadPool, QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from assistant.actions import execute_plan, preview_action, run_read_action
from assistant.actions.base import ActionContext, ActionPlan, ActionResult
from assistant.config import AppConfig, save_config
from assistant.llm import AssistantRouter, RouterResponse
from assistant.logger import ActionLogger
from assistant.powershell import PowerShellRunner
from assistant.registry import ActionRegistry, RiskLevel, UNSUPPORTED_ACTION
from assistant.safety import SafetyPolicy
from assistant.ui.cards import ConfirmActionCard, MessageBubble, ReadResultCard
from assistant.ui.settings_dialog import SettingsDialog
from assistant.ui.theme import apply_theme
from assistant.ui.workers import TaskWorker

QUICK_PROMPTS = [
    "Свободное место на дисках",
    "Что занимает память?",
    "Кандидаты на очистку",
    "Автозагрузка",
]


class MainWindow(QMainWindow):
    def __init__(
        self,
        *,
        config: AppConfig,
        config_path: Path | None = None,
        logger: ActionLogger | None = None,
        ps_runner: PowerShellRunner | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Помощник Windows")
        self.resize(960, 720)

        self.config = config
        self.config_path = config_path
        self.logger = logger or ActionLogger()
        self.registry = ActionRegistry()
        self.ps_runner = ps_runner or PowerShellRunner()
        self.pool = QThreadPool.globalInstance()
        self._active_workers: set[TaskWorker] = set()
        self._pending_queries: dict[int, str] = {}

        self._rebuild_runtime()
        self._build_ui()
        apply_theme(self, self.config.theme)
        self._refresh_mode_badge()
        self._refresh_journal()

        welcome = (
            "Привет! Я безопасный помощник для Windows.\n"
            "Напишите запрос по-русски — я выберу подходящее действие из списка, "
            "покажу план и выполню встроенный PowerShell-скрипт.\n\n"
            + self.registry.capabilities_text()
        )
        self._add_chat_widget(MessageBubble(welcome, is_user=False))

    def _rebuild_runtime(self) -> None:
        self.safety = SafetyPolicy(allowed_roots=[Path(r) for r in self.config.allowed_roots])
        self.router = AssistantRouter(self.config, self.registry, self.safety)
        self.ctx = ActionContext(config=self.config, safety=self.safety, ps=self.ps_runner)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Верхняя панель
        top = QHBoxLayout()
        title = QLabel("Помощник Windows")
        title.setObjectName("AppTitle")
        self.mode_badge = QLabel("")
        self.mode_badge.setObjectName("ModeBadge")
        self.theme_btn = QPushButton("☀ Светлая" if self.config.theme == "dark" else "🌙 Тёмная")
        self.settings_btn = QPushButton("⚙ Настройки")
        top.addWidget(title)
        top.addWidget(self.mode_badge)
        top.addStretch(1)
        top.addWidget(self.theme_btn)
        top.addWidget(self.settings_btn)
        root.addLayout(top)

        # Вкладки: Чат / Журнал
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # --- Вкладка Чат ---
        chat_tab = QWidget()
        chat_layout = QVBoxLayout(chat_tab)
        chat_layout.setContentsMargins(8, 8, 8, 8)
        chat_layout.setSpacing(8)

        chips = QHBoxLayout()
        for prompt in QUICK_PROMPTS:
            btn = QPushButton(prompt)
            btn.setObjectName("ChipBtn")
            btn.clicked.connect(lambda _=False, text=prompt: self._submit_query(text))
            chips.addWidget(btn)
        chips.addStretch(1)
        chat_layout.addLayout(chips)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.chat_container = QWidget()
        self.chat_container.setObjectName("ChatContainer")
        self.chat_vbox = QVBoxLayout(self.chat_container)
        self.chat_vbox.setContentsMargins(4, 4, 4, 4)
        self.chat_vbox.setSpacing(10)
        self.chat_vbox.addStretch(1)
        self.scroll.setWidget(self.chat_container)
        chat_layout.addWidget(self.scroll, 1)

        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("StatusLabel")
        chat_layout.addWidget(self.status_lbl)

        input_row = QHBoxLayout()
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText(
            "Например: «освободи место», «что занимает память», «очисти temp старше 3 дней»…"
        )
        self.send_btn = QPushButton("Отправить")
        self.send_btn.setObjectName("PrimaryBtn")
        input_row.addWidget(self.input_edit, 1)
        input_row.addWidget(self.send_btn)
        chat_layout.addLayout(input_row)

        self.tabs.addTab(chat_tab, "Чат")

        # --- Вкладка Журнал ---
        journal_tab = QWidget()
        j_layout = QVBoxLayout(journal_tab)
        j_layout.setContentsMargins(8, 8, 8, 8)
        j_layout.setSpacing(8)

        j_bar = QHBoxLayout()
        j_info = QLabel(f"Файл журнала: {self.logger.log_path}")
        j_info.setObjectName("StatusLabel")
        refresh_btn = QPushButton("Обновить")
        refresh_btn.clicked.connect(self._refresh_journal)
        j_bar.addWidget(j_info)
        j_bar.addStretch(1)
        j_bar.addWidget(refresh_btn)
        j_layout.addLayout(j_bar)

        self.journal_table = QTableWidget(0, 6)
        self.journal_table.setHorizontalHeaderLabels(
            ["Время", "Запрос", "Действие", "Параметры", "Статус", "Итог"]
        )
        self.journal_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.journal_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.journal_table.setAlternatingRowColors(True)
        self.journal_table.verticalHeader().setVisible(False)
        self.journal_table.horizontalHeader().setStretchLastSection(True)
        self.journal_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        j_layout.addWidget(self.journal_table, 1)

        self.tabs.addTab(journal_tab, "Журнал")

        # Сигналы
        self.theme_btn.clicked.connect(self._toggle_theme)
        self.settings_btn.clicked.connect(self._open_settings)
        self.send_btn.clicked.connect(self._on_send_clicked)
        self.input_edit.returnPressed.connect(self._on_send_clicked)
        self.tabs.currentChanged.connect(lambda idx: self._refresh_journal() if idx == 1 else None)

    def _refresh_mode_badge(self) -> None:
        if self.router.is_online:
            self.mode_badge.setText(f"Gemini API · {self.config.primary_model}")
        else:
            self.mode_badge.setText("Офлайн-режим (без ключа)")

    def _toggle_theme(self) -> None:
        self.config.theme = "light" if self.config.theme == "dark" else "dark"
        self.theme_btn.setText("☀ Светлая" if self.config.theme == "dark" else "🌙 Тёмная")
        apply_theme(self, self.config.theme)
        try:
            save_config(self.config, self.config_path)
        except OSError:
            pass

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self)
        if dlg.exec():
            self.config = dlg.build_updated_config()
            save_config(self.config, self.config_path)
            self._rebuild_runtime()
            self._refresh_mode_badge()
            self._add_chat_widget(
                MessageBubble("Настройки сохранены и применены.", is_user=False)
            )

    def _add_chat_widget(self, widget: QWidget) -> None:
        insert_idx = max(0, self.chat_vbox.count() - 1)
        self.chat_vbox.insertWidget(insert_idx, widget)
        QTimer.singleShot(40, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.send_btn.setEnabled(not busy)
        self.input_edit.setEnabled(not busy)
        self.status_lbl.setText(text)

    def _run_bg(self, fn: Any, on_ok: Any, on_err: Any) -> None:
        worker = TaskWorker(fn)
        self._active_workers.add(worker)

        def _cleanup_ok(val: Any) -> None:
            self._active_workers.discard(worker)
            on_ok(val)

        def _cleanup_err(msg: str) -> None:
            self._active_workers.discard(worker)
            on_err(msg)

        worker.signals.finished.connect(_cleanup_ok)
        worker.signals.failed.connect(_cleanup_err)
        self.pool.start(worker)

    def _on_send_clicked(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            return
        self.input_edit.clear()
        self._submit_query(text)

    def _submit_query(self, query: str) -> None:
        self._add_chat_widget(MessageBubble(query, is_user=True))
        self._set_busy(True, "Обработка запроса…")

        def _work() -> tuple[RouterResponse, ActionResult | None, ActionPlan | None, str | None]:
            resp = self.router.route(query)
            if not resp.accepted or resp.call is None:
                return resp, None, None, None
            call = resp.call
            if call.action == UNSUPPORTED_ACTION or call.spec is None:
                return resp, None, None, None
            try:
                if call.spec.risk is RiskLevel.READ:
                    return resp, run_read_action(call.action, call.params, self.ctx), None, None
                return resp, None, preview_action(call.action, call.params, self.ctx), None
            except Exception as exc:
                return resp, None, None, str(exc)

        def _ok(payload: tuple[RouterResponse, ActionResult | None, ActionPlan | None, str | None]) -> None:
            self._set_busy(False, "")
            resp, read_res, plan, exec_err = payload

            if not resp.accepted or resp.call is None:
                msg = f"{resp.error_message}\n\n{resp.capabilities_hint}".strip()
                self._add_chat_widget(MessageBubble(msg, is_user=False))
                self.logger.log(
                    query=query,
                    action="rejected",
                    status="rejected",
                    summary=resp.error_message,
                )
                return

            call = resp.call
            if call.action == UNSUPPORTED_ACTION or call.spec is None:
                reply = call.reply
                if "disk_usage" not in reply:
                    reply = f"{reply}\n\n{self.registry.capabilities_text()}"
                self._add_chat_widget(MessageBubble(reply, is_user=False))
                self.logger.log(
                    query=query,
                    action=UNSUPPORTED_ACTION,
                    status="ok",
                    summary=call.reply[:160],
                )
                return

            if exec_err is not None:
                self._add_chat_widget(MessageBubble(f"Ошибка при выполнении: {exec_err}", is_user=False))
                self.logger.log(
                    query=query,
                    action=call.action,
                    params=call.params,
                    risk=call.spec.risk.value,
                    status="error",
                    summary=exec_err,
                )
                return

            if call.reply:
                self._add_chat_widget(MessageBubble(call.reply, is_user=False))

            if read_res is not None:
                self._add_chat_widget(ReadResultCard(call.spec.title, read_res))
                self.logger.log(
                    query=query,
                    action=call.action,
                    params=call.params,
                    risk=call.spec.risk.value,
                    status="ok" if read_res.success else "error",
                    summary=read_res.message,
                )
            elif plan is not None:
                self._add_confirm_card(plan, query)

        def _err(msg: str) -> None:
            self._set_busy(False, "")
            self._add_chat_widget(MessageBubble(f"Внутренняя ошибка: {msg}", is_user=False))
            self.logger.log(query=query, action="error", status="error", summary=msg)

        self._run_bg(_work, _ok, _err)

    def _add_confirm_card(self, plan: ActionPlan, query: str) -> None:
        card = ConfirmActionCard(plan)
        self._pending_queries[id(card)] = query

        def _on_confirmed(p: ActionPlan, selected_ids: list[str]) -> None:
            self._set_busy(True, f"Выполняется {p.title}…")

            def _do_exec() -> ActionResult:
                return execute_plan(p, selected_ids, self.ctx)

            def _done(res: ActionResult) -> None:
                self._set_busy(False, "")
                card.set_resolved("Выполнено.")
                self._add_chat_widget(ReadResultCard(p.title, res))
                self.logger.log(
                    query=query,
                    action=p.action,
                    params={"selected_count": len(selected_ids), **p.extra},
                    risk=p.risk.value,
                    status="ok" if res.success else "error",
                    summary=res.message,
                )
                if res.follow_up_plan is not None:
                    self._add_confirm_card(res.follow_up_plan, query)

            def _fail(msg: str) -> None:
                self._set_busy(False, "")
                card.set_resolved(f"Ошибка: {msg}")
                self._add_chat_widget(MessageBubble(f"Ошибка выполнения: {msg}", is_user=False))
                self.logger.log(
                    query=query,
                    action=p.action,
                    params={"selected_count": len(selected_ids), **p.extra},
                    risk=p.risk.value,
                    status="error",
                    summary=msg,
                )

            self._run_bg(_do_exec, _done, _fail)

        def _on_cancelled(p: ActionPlan) -> None:
            self.logger.log(
                query=query,
                action=p.action,
                params=dict(p.extra),
                risk=p.risk.value,
                status="cancelled",
                summary="Отменено пользователем",
            )

        card.confirmed.connect(_on_confirmed)
        card.cancelled.connect(_on_cancelled)
        self._add_chat_widget(card)

    def _refresh_journal(self) -> None:
        entries = self.logger.read_recent(limit=200)
        self.journal_table.setRowCount(len(entries))
        for r_idx, e in enumerate(entries):
            vals = [
                str(e.get("timestamp", "")),
                str(e.get("query", "")),
                str(e.get("action", "")),
                json.dumps(e.get("params", {}), ensure_ascii=False),
                str(e.get("status", "")),
                str(e.get("summary", "")),
            ]
            for c_idx, val in enumerate(vals):
                self.journal_table.setItem(r_idx, c_idx, QTableWidgetItem(val))
        self.journal_table.resizeColumnsToContents()
