"""Диалог настроек: ключ Gemini, модели, разрешённые корни, проекты и JAVA_HOME."""

from __future__ import annotations

from pathlib import Path

from typing import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from assistant.config import AppConfig, resolve_java_home
from assistant.safety import PathNotAllowedError, SafetyPolicy


class SettingsDialog(QDialog):
    def __init__(
        self,
        config: AppConfig,
        parent: QWidget | None = None,
        on_check_updates: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки — Помощник Windows")
        self.resize(600, 640)
        self._config = config
        self._policy = SafetyPolicy(allowed_roots=config.allowed_roots)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        # Gemini API key
        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit(config.gemini_api_key)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Оставьте пустым для офлайн-режима или GEMINI_API_KEY")
        self.show_key_btn = QPushButton("Показать")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self.api_key_edit)
        key_row.addWidget(self.show_key_btn)
        form.addRow("Ключ Gemini API:", key_row)

        key_hint = QLabel(
            "Ключ сохраняется только в %APPDATA%\\WinAssistant\\config.json (не в папке проекта)."
        )
        key_hint.setObjectName("StatusLabel")
        key_hint.setWordWrap(True)
        form.addRow("", key_hint)

        self.primary_model_edit = QLineEdit(config.primary_model)
        self.fallback_model_edit = QLineEdit(config.fallback_model)
        form.addRow("Основная модель:", self.primary_model_edit)
        form.addRow("Запасная модель (при 429):", self.fallback_model_edit)

        # JAVA_HOME
        java_row = QHBoxLayout()
        self.java_home_edit = QLineEdit(config.java_home)
        detected = resolve_java_home(AppConfig(java_home=""))
        self.java_home_edit.setPlaceholderText(
            f"Авто: {detected}" if detected else r"Автопоиск в %USERPROFILE%\.jdks"
        )
        java_browse_btn = QPushButton("Обзор…")
        java_browse_btn.clicked.connect(self._browse_java_home)
        java_row.addWidget(self.java_home_edit)
        java_row.addWidget(java_browse_btn)
        form.addRow("JAVA_HOME (для Gradle):", java_row)

        # Голосовой ввод
        self.voice_model_edit = QLineEdit(config.voice_model)
        form.addRow("Модель голосового ввода:", self.voice_model_edit)
        self.voice_auto_send_chk = QCheckBox("Отправлять запрос сразу после голосового ввода")
        self.voice_auto_send_chk.setChecked(config.voice_auto_send)
        form.addRow("", self.voice_auto_send_chk)
        voice_hint = QLabel("🎤 Голос распознаётся через Gemini Live (нужен ключ). Звук не сохраняется.")
        voice_hint.setObjectName("StatusLabel")
        voice_hint.setWordWrap(True)
        form.addRow("", voice_hint)

        # Обновления
        upd_row = QHBoxLayout()
        self.check_updates_chk = QCheckBox("Проверять обновления при запуске")
        self.check_updates_chk.setChecked(config.check_updates)
        upd_row.addWidget(self.check_updates_chk)
        if on_check_updates is not None:
            check_now_btn = QPushButton("Проверить сейчас")
            check_now_btn.clicked.connect(on_check_updates)
            upd_row.addWidget(check_now_btn)
        upd_row.addStretch(1)
        form.addRow("Обновления:", upd_row)

        layout.addLayout(form)

        # Разрешённые корни
        layout.addWidget(QLabel("<b>Разрешённые корневые папки</b> (C:\\Windows, Program Files и корни дисков запрещены):"))
        self.roots_list = QListWidget()
        for r in config.allowed_roots:
            self.roots_list.addItem(r)
        layout.addWidget(self.roots_list)

        roots_btns = QHBoxLayout()
        add_root_btn = QPushButton("Добавить папку…")
        del_root_btn = QPushButton("Удалить выбранную")
        add_root_btn.clicked.connect(self._add_root)
        del_root_btn.clicked.connect(self._remove_root)
        roots_btns.addWidget(add_root_btn)
        roots_btns.addWidget(del_root_btn)
        roots_btns.addStretch(1)
        layout.addLayout(roots_btns)

        # Папки проектов для поиска gradlew.bat
        layout.addWidget(QLabel("<b>Папки проектов для поиска gradlew.bat</b> (до 2 уровней глубины):"))
        self.projects_list = QListWidget()
        for p in config.known_project_dirs:
            self.projects_list.addItem(p)
        layout.addWidget(self.projects_list)

        proj_btns = QHBoxLayout()
        add_proj_btn = QPushButton("Добавить папку проектов…")
        del_proj_btn = QPushButton("Удалить выбранную")
        add_proj_btn.clicked.connect(self._add_project_dir)
        del_proj_btn.clicked.connect(self._remove_project_dir)
        proj_btns.addWidget(add_proj_btn)
        proj_btns.addWidget(del_proj_btn)
        proj_btns.addStretch(1)
        layout.addLayout(proj_btns)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _toggle_key_visibility(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_key_btn.setText("Скрыть" if checked else "Показать")

    def _browse_java_home(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку JDK (JAVA_HOME)")
        if folder:
            self.java_home_edit.setText(str(Path(folder)))

    def _add_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите разрешённую папку")
        if not folder:
            return
        try:
            validated = self._policy.validate_root_for_settings(folder)
        except PathNotAllowedError as exc:
            QMessageBox.warning(self, "Запрещённый путь", str(exc))
            return
        val_str = str(validated)
        existing = [self.roots_list.item(i).text().lower() for i in range(self.roots_list.count())]
        if val_str.lower() not in existing:
            self.roots_list.addItem(val_str)

    def _remove_root(self) -> None:
        row = self.roots_list.currentRow()
        if row >= 0:
            self.roots_list.takeItem(row)

    def _add_project_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с проектами Gradle")
        if not folder:
            return
        try:
            validated = self._policy.validate_root_for_settings(folder)
        except PathNotAllowedError as exc:
            QMessageBox.warning(self, "Запрещённый путь", str(exc))
            return
        val_str = str(validated)
        existing = [
            self.projects_list.item(i).text().lower() for i in range(self.projects_list.count())
        ]
        if val_str.lower() not in existing:
            self.projects_list.addItem(val_str)

    def _remove_project_dir(self) -> None:
        row = self.projects_list.currentRow()
        if row >= 0:
            self.projects_list.takeItem(row)

    def build_updated_config(self) -> AppConfig:
        roots = [self.roots_list.item(i).text() for i in range(self.roots_list.count())]
        proj_dirs = [self.projects_list.item(i).text() for i in range(self.projects_list.count())]
        return AppConfig(
            gemini_api_key=self.api_key_edit.text().strip(),
            primary_model=self.primary_model_edit.text().strip() or "gemini-3.5-flash-lite",
            fallback_model=self.fallback_model_edit.text().strip() or "gemini-3.1-flash-lite",
            theme=self._config.theme,
            allowed_roots=roots or list(self._config.allowed_roots),
            known_project_dirs=proj_dirs,
            java_home=self.java_home_edit.text().strip(),
            voice_model=self.voice_model_edit.text().strip() or "gemini-3.5-transcribe-live",
            voice_auto_send=self.voice_auto_send_chk.isChecked(),
            check_updates=self.check_updates_chk.isChecked(),
            last_update_check=self._config.last_update_check,
            skipped_version=self._config.skipped_version,
        )
