# -*- coding: utf-8 -*-
"""Entry point for PureAudioTool."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from ui_main import MainWindow

STYLESHEET = """
QMainWindow, QWidget {
    background-color: #f6f7f9;
    color: #1f2328;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #d0d7de;
    background: #ffffff;
    border-radius: 4px;
}
QTabBar::tab {
    background: #eaeef2;
    border: 1px solid #d0d7de;
    border-bottom: none;
    padding: 7px 18px;
    margin-right: 4px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}
QTabBar::tab:selected {
    background: #ffffff;
    color: #0969da;
    font-weight: bold;
}
QTableWidget {
    background: #ffffff;
    alternate-background-color: #f9fafb;
    border: 1px solid #d0d7de;
    gridline-color: #eaeef2;
    selection-background-color: #dbeafe;
    selection-color: #1f2328;
}
QHeaderView::section {
    background-color: #f3f4f6;
    border: none;
    border-right: 1px solid #e5e7eb;
    border-bottom: 1px solid #d0d7de;
    padding: 5px;
    font-weight: bold;
}
QPushButton {
    background-color: #ffffff;
    border: 1px solid #c7cfd8;
    border-radius: 4px;
    padding: 5px 12px;
}
QPushButton:hover {
    background-color: #f0f4f8;
    border-color: #0969da;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QPushButton:disabled {
    color: #9aa2ac;
    background-color: #f3f4f6;
}
QComboBox, QLineEdit {
    background: #ffffff;
    border: 1px solid #c7cfd8;
    border-radius: 4px;
    padding: 4px 8px;
}
QProgressBar {
    border: 1px solid #c7cfd8;
    border-radius: 4px;
    background: #ffffff;
    text-align: center;
    height: 20px;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 3px;
}
"""


def _find_icon() -> str:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            p = Path(meipass) / "assets" / "app.ico"
            if p.is_file():
                return str(p)
    p = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
    return str(p) if p.is_file() else ""


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(STYLESHEET)

    icon_path = _find_icon()
    if icon_path:
        app.setWindowIcon(QIcon(icon_path))

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
