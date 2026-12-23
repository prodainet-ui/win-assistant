"""Точка входа настольного приложения «Помощник Windows»."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from assistant.config import load_config
from assistant.ui.main_window import MainWindow


def _icon_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assistant" / "assets" / "app.ico"


def main() -> int:
    if sys.platform == "win32":
        # Своя иконка на панели задач, а не значок Python
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("prodainet-ui.WinAssistant")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("Помощник Windows")
    icon = _icon_path()
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    cfg = load_config()
    window = MainWindow(config=cfg)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
