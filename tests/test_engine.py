# -*- coding: utf-8 -*-
"""End-to-end automated test for PureAudioTool engine and UI initialization."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from engine import (
    ASSEMBLE_FORMATS,
    AssembleOptions,
    AudioJobRunner,
    TranscodeOptions,
    find_binary,
    match_channel_from_filename,
    probe_media,
)


def main() -> None:
    ff = find_binary("ffmpeg")
    assert ff, "ffmpeg not found"

    tmp = ROOT / "tests" / "_tmp_run"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)

    # 1. Generate a 1-second 5.1 48kHz 24-bit WAV master
    src_51 = tmp / "sample_51.wav"
    subprocess.run(
        [
            ff, "-hide_banner", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=48000:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=80:sample_rate=48000:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=390:sample_rate=48000:duration=1",
            "-filter_complex",
            "[0:a][1:a][2:a][3:a][4:a][5:a]join=inputs=6:channel_layout=5.1(side):map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-SL|5.0-SR[out]",
            "-map", "[out]", "-c:a", "pcm_s24le", str(src_51),
        ],
        check=True,
        capture_output=True,
    )

    tracks = probe_media(str(src_51))
    assert len(tracks) == 1 and tracks[0].channels == 6 and tracks[0].sample_rate == 48000
    t51 = tracks[0]
    runner = AudioJobRunner()

    # 2. Test WAVS, WAV, WAV(RF64), AC3, EAC3, DTS, FLAC, AAC
    out_dir = tmp / "transcode_out"
    wavs_files = runner.run_transcode(t51, TranscodeOptions(mode="WAVS", output_dir=str(out_dir)))
    assert len(wavs_files) == 6, f"Expected 6 mono wavs, got {wavs_files}"
    print("[PASS] WAVS ->", [Path(p).name for p in wavs_files])

    # Verify smart channel matching on WAVS outputs
    matched_slots = {}
    for wf in wavs_files:
        slot = match_channel_from_filename(wf)
        assert slot is not None, f"Failed to match channel for {wf}"
        matched_slots[slot] = wf
    assert set(matched_slots.keys()) == {"L", "R", "C", "LFE", "SL", "SR"}
    print("[PASS] Channel auto-matching ->", sorted(matched_slots.keys()))

    for mode, br in [
        ("WAV", 0),
        ("WAV(RF64)", 0),
        ("AC3", 448),
        ("EAC3", 640),
        ("DTS", 1509),
        ("FLAC", 0),
        ("AAC", 384),
    ]:
        outs = runner.run_transcode(
            t51,
            TranscodeOptions(mode=mode, bitrate_kbps=br or 448, output_dir=str(out_dir)),
        )
        assert len(outs) == 1 and Path(outs[0]).stat().st_size > 0
        probed = probe_media(outs[0])
        assert len(probed) == 1 and probed[0].channels == 6
        print(f"[PASS] {mode} -> {Path(outs[0]).name} ({probed[0].display_codec}, {probed[0].display_channels})")

    # 3. Test Demux + Extract core (TrueHD, DTS, E-AC-3)
    # Build a multi-track MKV containing AC3 + EAC3 + DTS + TrueHD
    thd_file = tmp / "src.thd"
    subprocess.run(
        [ff, "-hide_banner", "-y", "-i", str(src_51), "-c:a", "truehd", "-strict", "-2", str(thd_file)],
        check=True, capture_output=True,
    )
    mkv_file = tmp / "multi.mkv"
    subprocess.run(
        [
            ff, "-hide_banner", "-y",
            "-i", str(out_dir / "sample_51.ac3"),
            "-i", str(out_dir / "sample_51.eac3"),
            "-i", str(out_dir / "sample_51.dts"),
            "-i", str(thd_file),
            "-map", "0:a", "-map", "1:a", "-map", "2:a", "-map", "3:a",
            "-c:a", "copy", str(mkv_file),
        ],
        check=True, capture_output=True,
    )
    mkv_tracks = probe_media(str(mkv_file))
    assert len(mkv_tracks) == 4, f"Expected 4 tracks in MKV, got {len(mkv_tracks)}"

    demux_out = runner.run_transcode(mkv_tracks[0], TranscodeOptions(mode="Demux", output_dir=str(out_dir)))
    assert Path(demux_out[0]).suffix == ".ac3" and Path(demux_out[0]).stat().st_size > 0
    print(f"[PASS] Demux -> {Path(demux_out[0]).name}")

    eac3_core = runner.run_transcode(mkv_tracks[1], TranscodeOptions(mode="Extract core from E-AC-3", output_dir=str(out_dir)))
    assert Path(eac3_core[0]).stat().st_size > 0
    print(f"[PASS] Extract core from E-AC-3 -> {Path(eac3_core[0]).name}")

    dts_core = runner.run_transcode(mkv_tracks[2], TranscodeOptions(mode="Extract core from DTS-HD", output_dir=str(out_dir)))
    assert Path(dts_core[0]).stat().st_size > 0
    print(f"[PASS] Extract core from DTS-HD -> {Path(dts_core[0]).name}")

    thd_core = runner.run_transcode(mkv_tracks[3], TranscodeOptions(mode="Extract core from TrueHD", output_dir=str(out_dir)))
    assert Path(thd_core[0]).stat().st_size > 0
    print(f"[PASS] Extract core from TrueHD -> {Path(thd_core[0]).name}")

    # 4. Test Tab 2 Channel Assembly for ALL 8 target formats
    asm_dir = tmp / "assemble_out"
    asm_dir.mkdir(exist_ok=True)
    ext_map = {
        "AC3": ".ac3", "EAC3": ".eac3", "WAV": ".wav", "WAV(RF64)": "_rf64.wav",
        "FLAC": ".flac", "AAC": ".aac", "DTS": ".dts", "TrueHD": ".thd",
    }
    for fmt in ASSEMBLE_FORMATS:
        out_p = asm_dir / f"assembled{ext_map[fmt]}"
        res_p = runner.run_assemble(
            AssembleOptions(
                output_format=fmt,
                layout_key="3/2 + LFE (5.1)",
                slot_files=matched_slots,
                output_path=str(out_p),
                bitrate_kbps=448 if fmt == "AC3" else (1509 if fmt == "DTS" else 640 if fmt == "EAC3" else 384),
                sample_rate=48000,
                bit_depth="24-bit",
            ),
            duration=1.0,
        )
        p_info = probe_media(res_p)
        assert len(p_info) == 1 and p_info[0].channels == 6
        print(f"[PASS] Assemble {fmt} -> {Path(res_p).name} ({p_info[0].display_codec}, {p_info[0].display_channels})")

    # 5. Headless UI smoke test
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from ui_main import MainWindow

    app = QApplication([])
    win = MainWindow()
    assert win.tabs.count() == 2
    win.close()
    print("[PASS] PySide6 MainWindow initialized cleanly")

    # Clean up temp test outputs
    shutil.rmtree(tmp)
    print("\nALL TESTS PASSED!")


if __name__ == "__main__":
    main()
