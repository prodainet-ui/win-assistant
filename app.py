"""Точка входа настольного приложения «Помощник Windows»."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from assistant.config import load_config
from assistant.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Помощник Windows")
    cfg = load_config()
    window = MainWindow(config=cfg)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
