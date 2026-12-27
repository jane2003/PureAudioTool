# -*- coding: utf-8 -*-
"""Tab 1: 转码 / 抽核 (12 modes, drag-and-drop audio & video containers, track selection)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from engine import (
    AudioJobRunner,
    AudioTrackInfo,
    BITRATE_RANGES,
    SUPPORTED_EXTENSIONS,
    TRANSCODE_MODES,
    TranscodeOptions,
    load_config,
    probe_media,
    save_config,
)

COPY_ONLY_MODES = {
    "Demux",
    "Extract core from TrueHD",
    "Extract core from DTS-HD",
    "Extract core from E-AC-3",
}
LOSSY_MODES = {"AC3", "EAC3", "DTS", "AAC"}
PCM_OR_FLAC_MODES = {"WAVS", "WAV", "WAV(RF64)", "FLAC"}


class TranscodeWorker(QThread):
    row_status = Signal(int, str)
    row_progress = Signal(int, float)
    overall_progress = Signal(int)
    log_line = Signal(str)
    finished_all = Signal(int, int, bool)  # ok_count, fail_count, was_cancelled

    def __init__(self, tasks: List[tuple[int, AudioTrackInfo]], opts: TranscodeOptions) -> None:
        super().__init__()
        self.tasks = tasks
        self.opts = opts
        self.runner = AudioJobRunner()
        self._cancel_flag = False

    def cancel(self) -> None:
        self._cancel_flag = True
        self.runner.cancel()

    def run(self) -> None:
        ok = 0
        fail = 0
        total = len(self.tasks)
        for idx, (row, track) in enumerate(self.tasks):
            if self._cancel_flag:
                break
            self.row_status.emit(row, "处理中...")
            try:
                def on_prog(pct: float, r: int = row, i: int = idx) -> None:
                    self.row_progress.emit(r, pct)
                    overall = int(((i + pct / 100.0) / max(1, total)) * 100)
                    self.overall_progress.emit(overall)

                outputs = self.runner.run_transcode(
                    track,
                    self.opts,
                    on_progress=on_prog,
                    on_log=self.log_line.emit,
                )
                self.row_status.emit(row, "完成")
                self.log_line.emit(f"[完成] {Path(track.file_path).name} -> {', '.join(Path(o).name for o in outputs)}")
                ok += 1
            except InterruptedError:
                self.row_status.emit(row, "已取消")
                self.log_line.emit("[取消] 用户终止任务")
                break
            except Exception as e:
                self.row_status.emit(row, "失败")
                self.log_line.emit(f"[失败] {Path(track.file_path).name}: {e}")
                fail += 1

        if not self._cancel_flag:
            self.overall_progress.emit(100)
        self.finished_all.emit(ok, fail, self._cancel_flag)


class DropTrackTable(QTableWidget):
    files_dropped = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class TranscodeTab(QWidget):
    log_message = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.tracks: List[AudioTrackInfo] = []
        self.worker: Optional[TranscodeWorker] = None
        self._build_ui()
        self._on_mode_changed(self.mode_combo.currentText())

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        # Row 1: Mode + Bitrate slider
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        top_row.addWidget(QLabel("输出模式:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(TRANSCODE_MODES)
        self.mode_combo.setCurrentText("AC3")
        self.mode_combo.setMinimumWidth(210)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)
        top_row.addWidget(self.mode_combo)

        self.bitrate_label_title = QLabel("码率:")
        top_row.addWidget(self.bitrate_label_title)

        self.bitrate_slider = QSlider(Qt.Horizontal)
        self.bitrate_slider.setMinimum(192)
        self.bitrate_slider.setMaximum(640)
        self.bitrate_slider.setSingleStep(64)
        self.bitrate_slider.setValue(448)
        self.bitrate_slider.valueChanged.connect(self._on_bitrate_changed)
        top_row.addWidget(self.bitrate_slider, 1)

        self.bitrate_value_label = QLabel("448 kbps")
        self.bitrate_value_label.setMinimumWidth(72)
        self.bitrate_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top_row.addWidget(self.bitrate_value_label)

        root.addLayout(top_row)

        # Row 2: Track list table (drag-and-drop)
        self.table = DropTrackTable()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(["文件 / 音轨", "编码", "声道", "采样率", "码率", "时长", "状态"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, w in ((1, 130), (2, 85), (3, 72), (4, 80), (5, 68), (6, 86)):
            hdr.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.files_dropped.connect(self.add_paths)
        root.addWidget(self.table, 1)

        # Row 3: Quick action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_add = QPushButton("添加文件...")
        self.btn_add.clicked.connect(self._browse_files)
        self.btn_remove = QPushButton("移除选中")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear = QPushButton("清空列表")
        self.btn_clear.clicked.connect(self.clear_list)

        self.chk_auto_clear = QCheckBox("完成后自动清除")
        self.chk_auto_clear.setChecked(False)

        hint = QLabel("支持拖入音频或 MKV / M2TS / MP4 视频文件（自动识别多音轨）")
        hint.setStyleSheet("color: #666666; font-size: 12px;")

        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_remove)
        btn_row.addWidget(self.btn_clear)
        btn_row.addSpacing(8)
        btn_row.addWidget(hint, 1)
        btn_row.addWidget(self.chk_auto_clear)
        root.addLayout(btn_row)

        # Row 4: Dynamic audio parameters
        param_grid = QGridLayout()
        param_grid.setHorizontalSpacing(12)
        param_grid.setVerticalSpacing(6)

        self.lbl_sr = QLabel("采样率:")
        self.sr_combo = QComboBox()
        self.sr_combo.addItems(["保持原样", "48000", "44100", "96000"])
        self.sr_combo.setMinimumWidth(110)

        self.lbl_ch = QLabel("声道数:")
        self.ch_combo = QComboBox()
        self.ch_combo.addItems(["保持原样", "2.0 Stereo", "5.1", "7.1"])
        self.ch_combo.setMinimumWidth(110)

        self.lbl_bd = QLabel("位深:")
        self.bd_combo = QComboBox()
        self.bd_combo.addItems(["原样", "16-bit", "24-bit", "32-bit float"])
        self.bd_combo.setMinimumWidth(110)

        param_grid.addWidget(self.lbl_sr, 0, 0)
        param_grid.addWidget(self.sr_combo, 0, 1)
        param_grid.addWidget(self.lbl_ch, 0, 2)
        param_grid.addWidget(self.ch_combo, 0, 3)
        param_grid.addWidget(self.lbl_bd, 0, 4)
        param_grid.addWidget(self.bd_combo, 0, 5)
        param_grid.setColumnStretch(6, 1)
        root.addLayout(param_grid)

        # Row 5: Custom input & output directories (persisted to portable config.json)
        cfg = load_config()
        dir_grid = QGridLayout()
        dir_grid.setHorizontalSpacing(8)
        dir_grid.setVerticalSpacing(6)

        dir_grid.addWidget(QLabel("默认输入目录:"), 0, 0)
        self.in_dir_edit = QLineEdit(cfg.get("input_dir", ""))
        self.in_dir_edit.setPlaceholderText("自定义默认打开目录（可留空或点击右侧选择）")
        self.in_dir_edit.editingFinished.connect(self._save_dirs)
        dir_grid.addWidget(self.in_dir_edit, 0, 1)

        self.btn_in_dir = QPushButton("...")
        self.btn_in_dir.setFixedWidth(36)
        self.btn_in_dir.clicked.connect(self._browse_in_dir)
        dir_grid.addWidget(self.btn_in_dir, 0, 2)

        dir_grid.addWidget(QLabel("默认输出目录:"), 1, 0)
        self.out_dir_edit = QLineEdit(cfg.get("output_dir", ""))
        self.out_dir_edit.setPlaceholderText("请指定自定义输出目录（默认不写入源目录）")
        self.out_dir_edit.editingFinished.connect(self._save_dirs)
        dir_grid.addWidget(self.out_dir_edit, 1, 1)

        self.btn_out_dir = QPushButton("...")
        self.btn_out_dir.setFixedWidth(36)
        self.btn_out_dir.clicked.connect(self._browse_out_dir)
        dir_grid.addWidget(self.btn_out_dir, 1, 2)

        self.chk_same_dir = QCheckBox("改为输出到原目录")
        self.chk_same_dir.setChecked(False)
        self.chk_same_dir.setToolTip("默认关闭，防止误改或污染源文件目录")
        self.chk_same_dir.toggled.connect(self._on_same_dir_toggled)
        dir_grid.addWidget(self.chk_same_dir, 1, 3)

        root.addLayout(dir_grid)

        # Row 6: Progress + Start / Cancel
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)

        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setMinimumWidth(80)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_job)

        self.btn_start = QPushButton("开始")
        self.btn_start.setMinimumWidth(96)
        self.btn_start.setDefault(True)
        self.btn_start.clicked.connect(self._start_job)

        bottom_row.addWidget(self.progress, 1)
        bottom_row.addWidget(self.btn_cancel)
        bottom_row.addWidget(self.btn_start)
        root.addLayout(bottom_row)

    def _on_mode_changed(self, mode: str) -> None:
        is_lossy = mode in LOSSY_MODES
        is_copy = mode in COPY_ONLY_MODES
        is_pcm = mode in PCM_OR_FLAC_MODES

        self.bitrate_label_title.setVisible(is_lossy)
        self.bitrate_slider.setVisible(is_lossy)
        self.bitrate_value_label.setVisible(is_lossy)
        if is_lossy and mode in BITRATE_RANGES:
            lo, hi, step, default = BITRATE_RANGES[mode]
            self.bitrate_slider.blockSignals(True)
            self.bitrate_slider.setRange(lo, hi)
            self.bitrate_slider.setSingleStep(step)
            self.bitrate_slider.setValue(default)
            self.bitrate_slider.blockSignals(False)
            self.bitrate_value_label.setText(f"{default} kbps")

        self.lbl_sr.setEnabled(not is_copy)
        self.sr_combo.setEnabled(not is_copy)
        self.lbl_ch.setEnabled(not is_copy)
        self.ch_combo.setEnabled(not is_copy)
        self.lbl_bd.setEnabled(is_pcm)
        self.bd_combo.setEnabled(is_pcm)

    def _on_bitrate_changed(self, val: int) -> None:
        self.bitrate_value_label.setText(f"{val} kbps")

    def _on_same_dir_toggled(self, checked: bool) -> None:
        self.out_dir_edit.setEnabled(not checked)
        self.btn_out_dir.setEnabled(not checked)

    def _save_dirs(self) -> None:
        save_config(
            input_dir=self.in_dir_edit.text().strip(),
            output_dir=self.out_dir_edit.text().strip(),
        )

    def _browse_in_dir(self) -> None:
        start = self.in_dir_edit.text().strip() or ""
        d = QFileDialog.getExistingDirectory(self, "选择默认输入目录", start)
        if d:
            self.in_dir_edit.setText(d)
            self._save_dirs()

    def _browse_out_dir(self) -> None:
        start = self.out_dir_edit.text().strip() or ""
        d = QFileDialog.getExistingDirectory(self, "选择默认输出目录", start)
        if d:
            self.out_dir_edit.setText(d)
            self._save_dirs()

    def _browse_files(self) -> None:
        start = self.in_dir_edit.text().strip() or load_config().get("input_dir", "")
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择音频或视频文件",
            start,
            "媒体文件 (*.wav *.w64 *.flac *.ac3 *.eac3 *.dts *.dtshd *.thd *.aac *.m4a *.mp3 *.opus *.mkv *.m2ts *.mp4 *.ts *.mov *.mka);;所有文件 (*.*)",
        )
        if files:
            if not self.in_dir_edit.text().strip():
                parent_dir = str(Path(files[0]).parent)
                self.in_dir_edit.setText(parent_dir)
                self._save_dirs()
            self.add_paths(files)

    def add_paths(self, paths: List[str]) -> None:
        expanded: List[str] = []
        for p in paths:
            path_obj = Path(p)
            if path_obj.is_dir():
                for child in sorted(path_obj.iterdir()):
                    if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                        expanded.append(str(child))
            elif path_obj.is_file():
                expanded.append(str(path_obj))

        for fp in expanded:
            try:
                found = probe_media(fp)
            except Exception as e:
                self.log_message.emit(f"[解析失败] {Path(fp).name}: {e}")
                continue
            if not found:
                self.log_message.emit(f"[跳过] 未检测到音轨: {Path(fp).name}")
                continue
            for tr in found:
                self._append_track_row(tr)

    def _append_track_row(self, tr: AudioTrackInfo) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.tracks.append(tr)

        name = Path(tr.file_path).name
        if tr.total_audio_tracks > 1:
            extra = f"#{tr.audio_index + 1}"
            if tr.language:
                extra += f" [{tr.language}]"
            if tr.title:
                extra += f" {tr.title}"
            label = f"{name}  ({extra})"
        else:
            label = name

        item0 = QTableWidgetItem(label)
        item0.setFlags(item0.flags() | Qt.ItemIsUserCheckable)
        item0.setCheckState(Qt.Checked)
        item0.setToolTip(tr.file_path)

        sr_text = f"{tr.sample_rate}" if tr.sample_rate else "-"
        cols = [
            item0,
            QTableWidgetItem(tr.display_codec),
            QTableWidgetItem(tr.display_channels),
            QTableWidgetItem(sr_text),
            QTableWidgetItem(tr.display_bitrate),
            QTableWidgetItem(tr.display_duration),
            QTableWidgetItem("就绪"),
        ]
        for c_idx, it in enumerate(cols):
            if c_idx > 0:
                it.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, c_idx, it)

    def _remove_selected(self) -> None:
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
            if 0 <= r < len(self.tracks):
                self.tracks.pop(r)

    def clear_list(self) -> None:
        self.table.setRowCount(0)
        self.tracks.clear()
        self.progress.setValue(0)

    def _collect_options(self) -> TranscodeOptions:
        sr_text = self.sr_combo.currentText()
        sr = int(sr_text) if sr_text.isdigit() else None

        ch_map = {"保持原样": None, "2.0 Stereo": 2, "5.1": 6, "7.1": 8}
        ch = ch_map.get(self.ch_combo.currentText())

        out_dir = None if self.chk_same_dir.isChecked() else (self.out_dir_edit.text().strip() or None)

        return TranscodeOptions(
            mode=self.mode_combo.currentText(),
            bitrate_kbps=self.bitrate_slider.value(),
            sample_rate=sr,
            bit_depth=self.bd_combo.currentText(),
            channels=ch,
            output_dir=out_dir,
        )

    def _set_running(self, running: bool) -> None:
        self.btn_start.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.btn_add.setEnabled(not running)
        self.btn_remove.setEnabled(not running)
        self.btn_clear.setEnabled(not running)
        self.mode_combo.setEnabled(not running)

    def _start_job(self) -> None:
        selected: List[tuple[int, AudioTrackInfo]] = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                selected.append((r, self.tracks[r]))

        if not selected:
            QMessageBox.information(self, "提示", "请先拖入或添加至少一个音轨文件。")
            return

        opts = self._collect_options()
        if not self.chk_same_dir.isChecked() and not opts.output_dir:
            QMessageBox.information(self, "提示", "请先设置自定义输出目录。")
            return
        self._save_dirs()

        self.progress.setValue(0)
        self._set_running(True)

        self.worker = TranscodeWorker(selected, opts)
        self.worker.row_status.connect(self._on_row_status)
        self.worker.row_progress.connect(self._on_row_progress)
        self.worker.overall_progress.connect(self.progress.setValue)
        self.worker.log_line.connect(self.log_message.emit)
        self.worker.finished_all.connect(self._on_finished)
        self.worker.start()

    def _cancel_job(self) -> None:
        if self.worker:
            self.worker.cancel()

    def _on_row_status(self, row: int, text: str) -> None:
        it = self.table.item(row, 6)
        if it:
            it.setText(text)

    def _on_row_progress(self, row: int, pct: float) -> None:
        it = self.table.item(row, 6)
        if it:
            it.setText(f"{pct:.0f}%")

    def _on_finished(self, ok: int, fail: int, cancelled: bool) -> None:
        self._set_running(False)
        self.worker = None
        if cancelled:
            QMessageBox.information(self, "已取消", f"任务已终止（已完成 {ok} 项）。")
            return
        if fail == 0:
            if self.chk_auto_clear.isChecked():
                self.clear_list()
            QMessageBox.information(self, "完成", f"全部处理完成，共成功 {ok} 项。")
        else:
            QMessageBox.warning(self, "完成（含错误）", f"成功 {ok} 项，失败 {fail} 项。可展开底部日志查看详情。")
