# -*- coding: utf-8 -*-
"""Tab 2: 声道拼装 (Mono WAVs -> AC3 / EAC3 / WAV / RF64 / FLAC / AAC / DTS / TrueHD)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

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
    ASSEMBLE_FORMATS,
    AssembleOptions,
    AudioJobRunner,
    BITRATE_RANGES,
    CHANNEL_LAYOUTS,
    load_config,
    match_channel_from_filename,
    probe_media,
    save_config,
)

FORMAT_EXTENSIONS = {
    "AC3": ".ac3",
    "EAC3": ".eac3",
    "WAV": ".wav",
    "WAV(RF64)": ".wav",
    "FLAC": ".flac",
    "AAC": ".aac",
    "DTS": ".dts",
    "TrueHD": ".thd",
}


class AssembleWorker(QThread):
    progress = Signal(int)
    log_line = Signal(str)
    done = Signal(bool, str)

    def __init__(self, opts: AssembleOptions, duration: float) -> None:
        super().__init__()
        self.opts = opts
        self.duration = duration
        self.runner = AudioJobRunner()

    def cancel(self) -> None:
        self.runner.cancel()

    def run(self) -> None:
        try:
            out = self.runner.run_assemble(
                self.opts,
                duration=self.duration,
                on_progress=lambda p: self.progress.emit(int(p)),
                on_log=self.log_line.emit,
            )
            self.progress.emit(100)
            self.log_line.emit(f"[拼装完成] {out}")
            self.done.emit(True, out)
        except InterruptedError:
            self.log_line.emit("[取消] 用户终止拼装任务")
            self.done.emit(False, "已取消")
        except Exception as e:
            self.log_line.emit(f"[拼装失败] {e}")
            self.done.emit(False, str(e))


class DropSlotTable(QTableWidget):
    files_dropped = Signal(list, int)  # paths, target_row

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
            pos = event.position().toPoint()
            target_row = self.rowAt(pos.y())
            if paths:
                self.files_dropped.emit(paths, target_row)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class AssembleTab(QWidget):
    log_message = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.slot_files: Dict[str, str] = {}
        self.slot_durations: Dict[str, float] = {}
        self.slot_buttons: Dict[str, QPushButton] = {}
        self.worker: Optional[AssembleWorker] = None
        self._build_ui()
        self._rebuild_slots()
        self._on_format_changed(self.fmt_combo.currentText())

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        # Row 1: Target format + Bitrate slider
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        top_row.addWidget(QLabel("输出格式:"))
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(ASSEMBLE_FORMATS)
        self.fmt_combo.setCurrentText("AC3")
        self.fmt_combo.setMinimumWidth(130)
        self.fmt_combo.currentTextChanged.connect(self._on_format_changed)
        top_row.addWidget(self.fmt_combo)

        self.lbl_br = QLabel("码率:")
        top_row.addWidget(self.lbl_br)

        self.br_slider = QSlider(Qt.Horizontal)
        self.br_slider.setRange(192, 640)
        self.br_slider.setSingleStep(64)
        self.br_slider.setValue(448)
        self.br_slider.valueChanged.connect(lambda v: self.lbl_br_val.setText(f"{v} kbps"))
        top_row.addWidget(self.br_slider, 1)

        self.lbl_br_val = QLabel("448 kbps")
        self.lbl_br_val.setMinimumWidth(72)
        self.lbl_br_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top_row.addWidget(self.lbl_br_val)

        root.addLayout(top_row)

        # Row 2: Channel table
        self.table = DropSlotTable()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["##", "文件路径", "声道", "采样", "时长"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 48)
        self.table.setColumnWidth(2, 64)
        self.table.setColumnWidth(3, 72)
        self.table.setColumnWidth(4, 72)
        self.table.files_dropped.connect(self._on_files_dropped)
        root.addWidget(self.table, 1)

        # Row 3: Quick slot buttons + auto-clear + clear
        slot_row = QHBoxLayout()
        slot_row.setSpacing(6)
        self.slot_btn_container = QHBoxLayout()
        self.slot_btn_container.setSpacing(6)
        slot_row.addLayout(self.slot_btn_container)
        slot_row.addStretch(1)

        self.chk_auto_clear = QCheckBox("完成后自动清除")
        self.chk_auto_clear.setChecked(True)
        slot_row.addWidget(self.chk_auto_clear)

        self.btn_clear = QPushButton("清除")
        self.btn_clear.setMinimumWidth(70)
        self.btn_clear.clicked.connect(self.clear_slots)
        slot_row.addWidget(self.btn_clear)
        root.addLayout(slot_row)

        # Row 4: Layout, Sample rate, Bit depth
        param_grid = QGridLayout()
        param_grid.setHorizontalSpacing(12)
        param_grid.setVerticalSpacing(6)

        param_grid.addWidget(QLabel("声道布局:"), 0, 0)
        self.layout_combo = QComboBox()
        self.layout_combo.addItems(list(CHANNEL_LAYOUTS.keys()))
        self.layout_combo.setMinimumWidth(180)
        self.layout_combo.currentTextChanged.connect(self._rebuild_slots)
        param_grid.addWidget(self.layout_combo, 0, 1)

        param_grid.addWidget(QLabel("采样率:"), 0, 2)
        self.sr_combo = QComboBox()
        self.sr_combo.addItems(["48000", "44100", "96000"])
        self.sr_combo.setMinimumWidth(100)
        param_grid.addWidget(self.sr_combo, 0, 3)

        self.lbl_bd = QLabel("位深:")
        param_grid.addWidget(self.lbl_bd, 0, 4)
        self.bd_combo = QComboBox()
        self.bd_combo.addItems(["24-bit", "16-bit", "32-bit float"])
        self.bd_combo.setMinimumWidth(100)
        param_grid.addWidget(self.bd_combo, 0, 5)
        param_grid.setColumnStretch(6, 1)

        hint = QLabel("提示：可将多个单声道 WAV 一次性拖入表格，自动按 _L / _R / _C / _LFE / _SL / _SR 后缀归位")
        hint.setStyleSheet("color: #666666; font-size: 12px;")
        param_grid.addWidget(hint, 1, 0, 1, 7)

        root.addLayout(param_grid)

        # Row 5: Output path + Cancel / Start
        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        out_row.addWidget(QLabel("输出文件:"))
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("拖入声道文件后自动生成输出路径，也可手动修改")
        out_row.addWidget(self.out_edit, 1)

        self.btn_browse_out = QPushButton("...")
        self.btn_browse_out.setFixedWidth(36)
        self.btn_browse_out.clicked.connect(self._browse_output)
        out_row.addWidget(self.btn_browse_out)

        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setMinimumWidth(78)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_job)
        out_row.addWidget(self.btn_cancel)

        self.btn_start = QPushButton("开始")
        self.btn_start.setMinimumWidth(90)
        self.btn_start.clicked.connect(self._start_job)
        out_row.addWidget(self.btn_start)

        root.addLayout(out_row)

        # Row 6: Progress bar
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        root.addWidget(self.progress)

    def _current_slots(self) -> List[str]:
        _, slots = CHANNEL_LAYOUTS[self.layout_combo.currentText()]
        return [s for s, _ in slots]

    def _rebuild_slots(self) -> None:
        slots = self._current_slots()
        self.table.setRowCount(len(slots))
        for r, s in enumerate(slots):
            it0 = QTableWidgetItem(s)
            it0.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r, 0, it0)
            for c in range(1, 5):
                self.table.setItem(r, c, QTableWidgetItem(""))

        # Clear old buttons
        while self.slot_btn_container.count():
            item = self.slot_btn_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.slot_buttons.clear()

        for s in slots:
            btn = QPushButton(s)
            btn.setFixedWidth(44)
            btn.clicked.connect(lambda checked=False, slot=s: self._browse_slot(slot))
            self.slot_btn_container.addWidget(btn)
            self.slot_buttons[s] = btn

        # Restore any already-assigned files for matching slots
        for s in slots:
            if s in self.slot_files:
                self._assign_slot_file(s, self.slot_files[s], refresh_output=False)

    def _on_format_changed(self, fmt: str) -> None:
        is_lossy = fmt in BITRATE_RANGES
        self.lbl_br.setEnabled(is_lossy)
        self.br_slider.setEnabled(is_lossy)
        self.lbl_br_val.setEnabled(is_lossy)
        if is_lossy:
            lo, hi, step, default = BITRATE_RANGES[fmt]
            self.br_slider.blockSignals(True)
            self.br_slider.setRange(lo, hi)
            self.br_slider.setSingleStep(step)
            self.br_slider.setValue(default)
            self.br_slider.blockSignals(False)
            self.lbl_br_val.setText(f"{default} kbps")
        else:
            self.lbl_br_val.setText("无损")

        is_pcm_or_flac = fmt in {"WAV", "WAV(RF64)", "FLAC"}
        self.lbl_bd.setEnabled(is_pcm_or_flac)
        self.bd_combo.setEnabled(is_pcm_or_flac)

        # Update output path extension if already set
        cur_out = self.out_edit.text().strip()
        if cur_out:
            p = Path(cur_out)
            ext = FORMAT_EXTENSIONS.get(fmt, ".ac3")
            self.out_edit.setText(str(p.with_suffix(ext)))

    def _browse_slot(self, slot: str) -> None:
        start = load_config().get("input_dir", "")
        fp, _ = QFileDialog.getOpenFileName(
            self, f"选择 {slot} 声道文件", start, "音频文件 (*.wav *.w64 *.flac *.aiff *.aif);;所有文件 (*.*)"
        )
        if fp:
            if not start:
                save_config(input_dir=str(Path(fp).parent))
            self._assign_slot_file(slot, fp)

    def _on_files_dropped(self, paths: List[str], target_row: int) -> None:
        slots = self._current_slots()
        if len(paths) == 1 and 0 <= target_row < len(slots):
            # Single file dropped directly on a specific slot row
            self._assign_slot_file(slots[target_row], paths[0])
            return

        unmatched: List[str] = []
        for fp in paths:
            if not Path(fp).is_file():
                continue
            matched = match_channel_from_filename(fp)
            if matched and matched in slots:
                self._assign_slot_file(matched, fp)
            else:
                unmatched.append(fp)

        # Place any unmatched files into remaining empty slots in order
        for fp in unmatched:
            for s in slots:
                if s not in self.slot_files:
                    self._assign_slot_file(s, fp)
                    break

    def _assign_slot_file(self, slot: str, file_path: str, refresh_output: bool = True) -> None:
        slots = self._current_slots()
        if slot not in slots:
            return
        row = slots.index(slot)
        self.slot_files[slot] = file_path

        ch_txt, sr_txt, dur_txt = "-", "-", "-"
        try:
            tracks = probe_media(file_path)
            if tracks:
                t = tracks[0]
                ch_txt = str(t.channels)
                sr_txt = str(t.sample_rate)
                dur_txt = t.display_duration
                self.slot_durations[slot] = t.duration
        except Exception as e:
            self.log_message.emit(f"[解析提示] {Path(file_path).name}: {e}")

        self.table.setItem(row, 1, QTableWidgetItem(file_path))
        for col, txt in ((2, ch_txt), (3, sr_txt), (4, dur_txt)):
            it = QTableWidgetItem(txt)
            it.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, col, it)

        if refresh_output and not self.out_edit.text().strip():
            p = Path(file_path)
            ext = FORMAT_EXTENSIONS.get(self.fmt_combo.currentText(), ".ac3")
            # Strip trailing _L / _R / etc. for cleaner output stem
            stem = p.stem
            for sfx in ("_L", "_R", "_C", "_LFE", "_SL", "_SR", "_BL", "_BR", "-L", "-R", ".L", ".R"):
                if stem.upper().endswith(sfx):
                    stem = stem[: -len(sfx)]
                    break
            cfg_out = load_config().get("output_dir", "").strip()
            target_dir = Path(cfg_out) if cfg_out else p.parent
            self.out_edit.setText(str(target_dir / f"{stem}_mix{ext}"))

    def clear_slots(self) -> None:
        self.slot_files.clear()
        self.slot_durations.clear()
        self.out_edit.clear()
        self.progress.setValue(0)
        self._rebuild_slots()

    def _browse_output(self) -> None:
        fmt = self.fmt_combo.currentText()
        ext = FORMAT_EXTENSIONS.get(fmt, ".ac3")
        start = self.out_edit.text().strip() or load_config().get("output_dir", "")
        fp, _ = QFileDialog.getSaveFileName(
            self, "选择输出文件", start, f"{fmt} 文件 (*{ext});;所有文件 (*.*)"
        )
        if fp:
            self.out_edit.setText(fp)
            save_config(output_dir=str(Path(fp).parent))

    def _set_running(self, running: bool) -> None:
        self.btn_start.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.btn_clear.setEnabled(not running)
        self.fmt_combo.setEnabled(not running)
        self.layout_combo.setEnabled(not running)

    def _start_job(self) -> None:
        slots = self._current_slots()
        missing = [s for s in slots if s not in self.slot_files]
        if missing:
            QMessageBox.information(self, "缺少声道", f"请先指定以下声道文件: {', '.join(missing)}")
            return
        out_path = self.out_edit.text().strip()
        if not out_path:
            QMessageBox.information(self, "提示", "请指定输出文件路径。")
            return

        opts = AssembleOptions(
            output_format=self.fmt_combo.currentText(),
            layout_key=self.layout_combo.currentText(),
            slot_files={s: self.slot_files[s] for s in slots},
            output_path=out_path,
            bitrate_kbps=self.br_slider.value(),
            sample_rate=int(self.sr_combo.currentText()),
            bit_depth=self.bd_combo.currentText(),
        )
        max_dur = max(self.slot_durations.values(), default=0.0)
        self.progress.setValue(0)
        self._set_running(True)

        self.worker = AssembleWorker(opts, max_dur)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.log_line.connect(self.log_message.emit)
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _cancel_job(self) -> None:
        if self.worker:
            self.worker.cancel()

    def _on_done(self, ok: bool, msg: str) -> None:
        self._set_running(False)
        self.worker = None
        if ok:
            if self.chk_auto_clear.isChecked():
                self.clear_slots()
            QMessageBox.information(self, "完成", f"多声道拼装完成：\n{msg}")
        elif msg != "已取消":
            QMessageBox.warning(self, "失败", f"拼装失败：\n{msg}")
