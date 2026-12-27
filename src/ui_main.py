# -*- coding: utf-8 -*-
"""Main application window: clean 2-tab layout (转码 / 抽核 + 声道拼装) with collapsible log."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from engine import detect_aac_backend, find_binary
from ui_assemble import AssembleTab
from ui_transcode import TranscodeTab


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PureAudioTool — 影视音频极简工具箱")
        self.resize(860, 580)
        self.setMinimumSize(740, 480)
        self._build_ui()
        self._check_engines()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 8, 10, 6)
        layout.setSpacing(6)

        self.tabs = QTabWidget()
        self.transcode_tab = TranscodeTab()
        self.assemble_tab = AssembleTab()

        self.tabs.addTab(self.transcode_tab, "  转码 / 抽核  ")
        self.tabs.addTab(self.assemble_tab, "  声道拼装  ")
        layout.addWidget(self.tabs, 1)

        # Collapsible log drawer (hidden by default for maximum cleanliness)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(130)
        self.log_box.setVisible(False)
        self.log_box.setStyleSheet("font-family: Consolas, monospace; font-size: 11px;")
        layout.addWidget(self.log_box)

        self.transcode_tab.log_message.connect(self._append_log)
        self.assemble_tab.log_message.connect(self._append_log)

        # Clean status bar
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.status_label = QLabel()
        sb.addWidget(self.status_label, 1)

        self.btn_log = QPushButton("日志")
        self.btn_log.setCheckable(True)
        self.btn_log.setFlat(True)
        self.btn_log.toggled.connect(self.log_box.setVisible)
        sb.addPermanentWidget(self.btn_log)

    def _check_engines(self) -> None:
        ff = find_binary("ffmpeg")
        fp = find_binary("ffprobe")
        aac_name, _ = detect_aac_backend()
        if ff and fp:
            self.status_label.setText(f"完全离线便携模式  |  引擎就绪 (FFmpeg)  |  AAC: {aac_name}")
        else:
            self.status_label.setText("警告：未检测到 bin/ffmpeg.exe 或 bin/ffprobe.exe")
            self.status_label.setStyleSheet("color: #c62828; font-weight: bold;")

    def _append_log(self, msg: str) -> None:
        self.log_box.appendPlainText(msg)
