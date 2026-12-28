"""Тёмная и светлая темы (QSS) для PySide6."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

DARK_QSS = """
QWidget {
    background-color: #16181d;
    color: #e6e9ef;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: #16181d;
}
QLabel#AppTitle {
    font-size: 18px;
    font-weight: 700;
    color: #f3f5f8;
}
QLabel#ModeBadge {
    background-color: #232732;
    color: #9dc2ff;
    border: 1px solid #333a4a;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 12px;
}
QLabel#StatusLabel {
    color: #98a2b3;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1px solid #2a2f3a;
    border-radius: 8px;
    background-color: #16181d;
}
QTabBar::tab {
    background-color: #1e222b;
    color: #b0b8c5;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    border: 1px solid #2a2f3a;
    border-bottom: none;
}
QTabBar::tab:selected {
    background-color: #272d3a;
    color: #ffffff;
    font-weight: 600;
}
QFrame#UserBubble {
    background-color: #24406b;
    border: 1px solid #31568f;
    border-radius: 10px;
}
QFrame#AssistantBubble {
    background-color: #1f232c;
    border: 1px solid #2e3442;
    border-radius: 10px;
}
QFrame#ReadCard {
    background-color: #1c2129;
    border: 1px solid #2f4f3c;
    border-radius: 10px;
}
QFrame#ChangeCard {
    background-color: #21201a;
    border: 1px solid #6b5a24;
    border-radius: 10px;
}
QFrame#DeleteCard {
    background-color: #241b1d;
    border: 1px solid #723238;
    border-radius: 10px;
}
QLabel#BadgeRead {
    background-color: #1c3a29;
    color: #7ee7a6;
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#BadgeChange {
    background-color: #423713;
    color: #f9d976;
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#BadgeDelete {
    background-color: #471d22;
    color: #ff8e96;
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: 600;
    font-size: 12px;
}
QLineEdit, QPlainTextEdit, QListWidget, QTableWidget {
    background-color: #111318;
    color: #e6e9ef;
    border: 1px solid #2f3542;
    border-radius: 6px;
    padding: 6px;
    selection-background-color: #2d4e82;
}
QPlainTextEdit#CmdPreview, QPlainTextEdit#TerminalOutput {
    font-family: "Consolas", "Courier New", monospace;
    font-size: 12px;
    color: #b8c4d9;
}
QHeaderView::section {
    background-color: #222631;
    color: #cfd6e3;
    padding: 5px 8px;
    border: none;
    border-bottom: 1px solid #323846;
    font-weight: 600;
}
QTableWidget {
    gridline-color: #262b36;
    alternate-background-color: #171a21;
}
QPushButton {
    background-color: #272c38;
    color: #e6e9ef;
    border: 1px solid #394052;
    border-radius: 6px;
    padding: 6px 14px;
}
QPushButton:hover {
    background-color: #313847;
}
QPushButton:disabled {
    background-color: #1e2128;
    color: #677080;
    border-color: #282d38;
}
QPushButton#PrimaryBtn {
    background-color: #2d62b8;
    border-color: #3d75d1;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #3770cf;
}
QPushButton#WarnBtn {
    background-color: #a67b14;
    border-color: #c9971c;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#WarnBtn:hover {
    background-color: #bf8e18;
}
QPushButton#DangerBtn {
    background-color: #a8323b;
    border-color: #c7424c;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#DangerBtn:hover {
    background-color: #c23c46;
}
QPushButton#ChipBtn {
    background-color: #202530;
    border: 1px solid #313847;
    border-radius: 12px;
    padding: 4px 12px;
    font-size: 12px;
}
QPushButton#ChipBtn:hover {
    background-color: #2a3140;
}
QToolButton#ToggleBtn {
    background-color: transparent;
    color: #9bb8e8;
    border: none;
    font-size: 12px;
    padding: 2px 0;
    text-align: left;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QWidget#ChatContainer {
    background-color: #16181d;
}
"""

LIGHT_QSS = """
QWidget {
    background-color: #f4f6f9;
    color: #1d2430;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: #f4f6f9;
}
QLabel#AppTitle {
    font-size: 18px;
    font-weight: 700;
    color: #121826;
}
QLabel#ModeBadge {
    background-color: #e6eefc;
    color: #1f4f9c;
    border: 1px solid #bfd3f7;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 12px;
}
QLabel#StatusLabel {
    color: #5b6577;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1px solid #d5dbe6;
    border-radius: 8px;
    background-color: #f4f6f9;
}
QTabBar::tab {
    background-color: #e6eaf1;
    color: #424c5f;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    border: 1px solid #d5dbe6;
    border-bottom: none;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #121826;
    font-weight: 600;
}
QFrame#UserBubble {
    background-color: #dbeafe;
    border: 1px solid #93c5fd;
    border-radius: 10px;
}
QFrame#AssistantBubble {
    background-color: #ffffff;
    border: 1px solid #d5dbe6;
    border-radius: 10px;
}
QFrame#ReadCard {
    background-color: #ffffff;
    border: 1px solid #86efac;
    border-radius: 10px;
}
QFrame#ChangeCard {
    background-color: #fffdf5;
    border: 1px solid #eab308;
    border-radius: 10px;
}
QFrame#DeleteCard {
    background-color: #fff8f8;
    border: 1px solid #f87171;
    border-radius: 10px;
}
QLabel#BadgeRead {
    background-color: #dcfce7;
    color: #166534;
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#BadgeChange {
    background-color: #fef3c7;
    color: #92400e;
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#BadgeDelete {
    background-color: #fee2e2;
    color: #991b1b;
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: 600;
    font-size: 12px;
}
QLineEdit, QPlainTextEdit, QListWidget, QTableWidget {
    background-color: #ffffff;
    color: #1d2430;
    border: 1px solid #cbd2df;
    border-radius: 6px;
    padding: 6px;
    selection-background-color: #bfdbfe;
}
QPlainTextEdit#CmdPreview, QPlainTextEdit#TerminalOutput {
    font-family: "Consolas", "Courier New", monospace;
    font-size: 12px;
    color: #334155;
    background-color: #f1f5f9;
}
QHeaderView::section {
    background-color: #eef1f6;
    color: #334155;
    padding: 5px 8px;
    border: none;
    border-bottom: 1px solid #cbd2df;
    font-weight: 600;
}
QTableWidget {
    gridline-color: #e2e8f0;
    alternate-background-color: #f8fafc;
}
QPushButton {
    background-color: #ffffff;
    color: #1d2430;
    border: 1px solid #cbd2df;
    border-radius: 6px;
    padding: 6px 14px;
}
QPushButton:hover {
    background-color: #eef2f7;
}
QPushButton:disabled {
    background-color: #e9edf3;
    color: #8b95a5;
}
QPushButton#PrimaryBtn {
    background-color: #2563eb;
    border-color: #1d4ed8;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#WarnBtn {
    background-color: #d97706;
    border-color: #b45309;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#WarnBtn:hover {
    background-color: #b45309;
}
QPushButton#DangerBtn {
    background-color: #dc2626;
    border-color: #b91c1c;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#DangerBtn:hover {
    background-color: #b91c1c;
}
QPushButton#ChipBtn {
    background-color: #ffffff;
    border: 1px solid #cbd2df;
    border-radius: 12px;
    padding: 4px 12px;
    font-size: 12px;
}
QPushButton#ChipBtn:hover {
    background-color: #e8eef7;
}
QToolButton#ToggleBtn {
    background-color: transparent;
    color: #1d4ed8;
    border: none;
    font-size: 12px;
    padding: 2px 0;
    text-align: left;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QWidget#ChatContainer {
    background-color: #f4f6f9;
}
"""


def apply_theme(widget: QWidget, theme_name: str) -> None:
    if theme_name == "light":
        widget.setStyleSheet(LIGHT_QSS)
    else:
        widget.setStyleSheet(DARK_QSS)
