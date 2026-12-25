"""SnapCam application entry point."""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure local modules resolve regardless of CWD
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from config import APP_NAME, AppSettings
from main_window import SnapCamMainWindow
from ui_theme import MAIN_STYLESHEET, make_app_icon


def main() -> int:
    # Smooth HiDPI scaling on Windows
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(MAIN_STYLESHEET)
    app.setWindowIcon(make_app_icon(64))

    settings = AppSettings.load()
    window = SnapCamMainWindow(settings)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
