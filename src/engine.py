# -*- coding: utf-8 -*-
"""
Core audio probing, transcoding, core extraction, demuxing, and channel assembly engine.
100% offline, portable, zero external dependencies beyond bundled bin/ffmpeg.exe & ffprobe.exe
(with automatic detection of optional bin/qaac64.exe or bin/fdkaac.exe for AAC).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

# Suppress console windows on Windows
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

TRANSCODE_MODES = [
    "WAVS",
    "WAV",
    "WAV(RF64)",
    "AC3",
    "EAC3",
    "DTS",
    "FLAC",
    "AAC",
    "Demux",
    "Extract core from TrueHD",
    "Extract core from DTS-HD",
    "Extract core from E-AC-3",
]

ASSEMBLE_FORMATS = [
    "AC3",
    "EAC3",
    "WAV",
    "WAV(RF64)",
    "FLAC",
    "AAC",
    "DTS",
    "TrueHD",
]

# Channel layout presets for Tab 2 (声道拼装)
# key: display label -> (ffmpeg_layout, [(slot_name, ffmpeg_ch_id), ...])
CHANNEL_LAYOUTS: Dict[str, Tuple[str, List[Tuple[str, str]]]] = {
    "3/2 + LFE (5.1)": (
        "5.1(side)",
        [("L", "FL"), ("R", "FR"), ("C", "FC"), ("LFE", "LFE"), ("SL", "SL"), ("SR", "SR")],
    ),
    "3/4 + LFE (7.1)": (
        "7.1",
        [
            ("L", "FL"),
            ("R", "FR"),
            ("C", "FC"),
            ("LFE", "LFE"),
            ("BL", "BL"),
            ("BR", "BR"),
            ("SL", "SL"),
            ("SR", "SR"),
        ],
    ),
    "3/2 (5.0)": (
        "5.0(side)",
        [("L", "FL"), ("R", "FR"), ("C", "FC"), ("SL", "SL"), ("SR", "SR")],
    ),
    "2/0 (2.0 Stereo)": (
        "stereo",
        [("L", "FL"), ("R", "FR")],
    ),
    "2/0 + LFE (2.1)": (
        "2.1",
        [("L", "FL"), ("R", "FR"), ("LFE", "LFE")],
    ),
    "3/0 + LFE (3.1)": (
        "3.1",
        [("L", "FL"), ("R", "FR"), ("C", "FC"), ("LFE", "LFE")],
    ),
}

DEFAULT_BITRATES = {
    "AC3": 448,
    "EAC3": 640,
    "DTS": 1509,
    "AAC": 384,
}

BITRATE_RANGES = {
    "AC3": (192, 640, 64, 448),
    "EAC3": (192, 1536, 64, 640),
    "DTS": (384, 1509, 128, 1509),
    "AAC": (96, 640, 32, 384),
}

SUPPORTED_EXTENSIONS = {
    ".wav", ".w64", ".rf64", ".flac", ".ac3", ".eac3", ".ec3", ".dts", ".dtshd",
    ".thd", ".truehd", ".aac", ".m4a", ".mp3", ".ogg", ".opus", ".ape", ".alac",
    ".wma", ".mka", ".mkv", ".m2ts", ".mts", ".ts", ".mp4", ".mov", ".mpg", ".mpeg",
    ".vob", ".avi", ".webm", ".aiff", ".aif", ".caf",
}


def get_app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def find_binary(name: str) -> Optional[str]:
    root = get_app_root()
    candidates = [
        root / "bin" / f"{name}.exe",
        root / f"{name}.exe",
        root / "bin" / name,
        root / name,
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    found = shutil.which(name)
    return found


_AAC_BACKEND_CACHE: Optional[Tuple[str, Optional[str]]] = None


def detect_aac_backend() -> Tuple[str, Optional[str]]:
    """Return (label, binary_path) for best available working AAC encoder."""
    global _AAC_BACKEND_CACHE
    if _AAC_BACKEND_CACHE is not None:
        return _AAC_BACKEND_CACHE

    for qname in ("qaac64", "qaac"):
        p = find_binary(qname)
        if p:
            try:
                chk = subprocess.run(
                    [p, "--check"],
                    capture_output=True,
                    timeout=5,
                    creationflags=CREATE_NO_WINDOW,
                )
                if chk.returncode == 0:
                    _AAC_BACKEND_CACHE = ("QAAC (Apple)", p)
                    return _AAC_BACKEND_CACHE
            except Exception:
                pass
    fdk = find_binary("fdkaac")
    if fdk:
        _AAC_BACKEND_CACHE = ("FDK-AAC", fdk)
        return _AAC_BACKEND_CACHE
    _AAC_BACKEND_CACHE = ("FFmpeg AAC", find_binary("ffmpeg"))
    return _AAC_BACKEND_CACHE


def get_config_path() -> Path:
    return get_app_root() / "config.json"


def load_config() -> Dict[str, str]:
    default_out = str(get_app_root() / "Output")
    cfg = {
        "input_dir": "",
        "output_dir": default_out,
    }
    p = get_config_path()
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if isinstance(data.get("input_dir"), str):
                    cfg["input_dir"] = data["input_dir"]
                if isinstance(data.get("output_dir"), str) and data["output_dir"].strip():
                    cfg["output_dir"] = data["output_dir"]
        except Exception:
            pass
    return cfg


def save_config(input_dir: Optional[str] = None, output_dir: Optional[str] = None) -> Dict[str, str]:
    cfg = load_config()
    if input_dir is not None:
        cfg["input_dir"] = input_dir.strip()
    if output_dir is not None:
        cfg["output_dir"] = output_dir.strip()
    try:
        get_config_path().write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return cfg


@dataclass
class AudioTrackInfo:
    file_path: str
    stream_index: int
    audio_index: int
    codec_name: str
    profile: str
    channels: int
    channel_layout: str
    sample_rate: int
    bit_depth: int
    bit_rate: int
    duration: float
    language: str = ""
    title: str = ""
    is_container: bool = False
    total_audio_tracks: int = 1

    @property
    def display_codec(self) -> str:
        c = self.codec_name.upper()
        if self.profile and self.profile.lower() not in ("unknown", self.codec_name.lower()):
            return f"{c} ({self.profile})"
        return c

    @property
    def display_channels(self) -> str:
        if self.channel_layout:
            return self.channel_layout
        return f"{self.channels}ch" if self.channels else "?"

    @property
    def display_duration(self) -> str:
        if self.duration <= 0:
            return "--:--"
        total = int(round(self.duration))
        h, rem = divmod(total, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

    @property
    def display_bitrate(self) -> str:
        if self.bit_rate > 0:
            return f"{self.bit_rate // 1000} kbps"
        return "-"


@dataclass
class TranscodeOptions:
    mode: str = "AC3"
    bitrate_kbps: int = 448
    sample_rate: Optional[int] = None  # None = keep original
    bit_depth: str = "原样"  # "原样", "16-bit", "24-bit", "32-bit float"
    channels: Optional[int] = None  # None = keep original, else 2 / 6 / 8
    output_dir: Optional[str] = None  # None = same directory as input


@dataclass
class AssembleOptions:
    output_format: str = "AC3"
    layout_key: str = "3/2 + LFE (5.1)"
    slot_files: Dict[str, str] = field(default_factory=dict)
    output_path: str = ""
    bitrate_kbps: int = 448
    sample_rate: int = 48000
    bit_depth: str = "24-bit"


def probe_media(file_path: str) -> List[AudioTrackInfo]:
    ffprobe = find_binary("ffprobe")
    if not ffprobe:
        raise RuntimeError("未找到 ffprobe.exe，请确保 bin 目录下存在 ffprobe.exe。")

    cmd = [
        ffprobe,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        file_path,
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    if res.returncode != 0:
        raise RuntimeError(f"无法解析媒体文件: {Path(file_path).name}")

    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    fmt_duration = float(fmt.get("duration") or 0.0)
    fmt_bitrate = int(fmt.get("bit_rate") or 0)

    has_video = any(s.get("codec_type") == "video" for s in streams)
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    is_container = has_video or len(audio_streams) > 1

    tracks: List[AudioTrackInfo] = []
    for a_idx, s in enumerate(audio_streams):
        tags = s.get("tags") or {}
        dur = float(s.get("duration") or 0.0)
        if dur <= 0:
            dur = fmt_duration
        br = int(s.get("bit_rate") or 0)
        if br <= 0 and not is_container:
            br = fmt_bitrate

        bd = int(s.get("bits_per_raw_sample") or s.get("bits_per_sample") or 0)
        if bd <= 0:
            sf = s.get("sample_fmt", "")
            if "s16" in sf:
                bd = 16
            elif "s32" in sf or "flt" in sf:
                bd = 24

        tracks.append(
            AudioTrackInfo(
                file_path=file_path,
                stream_index=int(s.get("index", a_idx)),
                audio_index=a_idx,
                codec_name=s.get("codec_name", "unknown"),
                profile=s.get("profile", ""),
                channels=int(s.get("channels") or 0),
                channel_layout=s.get("channel_layout", ""),
                sample_rate=int(s.get("sample_rate") or 0),
                bit_depth=bd,
                bit_rate=br,
                duration=dur,
                language=tags.get("language", ""),
                title=tags.get("title", ""),
                is_container=is_container,
                total_audio_tracks=len(audio_streams),
            )
        )
    return tracks


def match_channel_from_filename(file_path: str) -> Optional[str]:
    """Infer standard channel slot name (L, R, C, LFE, SL, SR, BL, BR) from filename."""
    stem = Path(file_path).stem.upper()
    # Tokenize by common separators
    tokens = [t for t in re.split(r"[\s._\-\[\]\(\)]+", stem) if t]
    if not tokens:
        return None

    # Check from rightmost token first (most DAWs/tools put channel suffix at the end)
    mapping = [
        ({"LFE", "SUB", "SW", "LOW"}, "LFE"),
        ({"SL", "LS", "SIDEL", "SURROUNDL", "LEFTSURROUND"}, "SL"),
        ({"SR", "RS", "SIDER", "SURROUNDR", "RIGHTSURROUND"}, "SR"),
        ({"BL", "LB", "LRS", "BACKL", "REARL", "LEFTBACK"}, "BL"),
        ({"BR", "RB", "RRS", "BACKR", "REARR", "RIGHTBACK"}, "BR"),
        ({"C", "FC", "CENTER", "CENTRE"}, "C"),
        ({"L", "FL", "LEFT"}, "L"),
        ({"R", "FR", "RIGHT"}, "R"),
    ]
    for tok in reversed(tokens[-3:]):
        for aliases, slot in mapping:
            if tok in aliases:
                return slot
    return None


def _pcm_codec_for_bit_depth(bit_depth: str, source_bd: int = 24) -> str:
    if bit_depth == "16-bit":
        return "pcm_s16le"
    if bit_depth == "24-bit":
        return "pcm_s24le"
    if bit_depth == "32-bit float":
        return "pcm_f32le"
    # "原样"
    if source_bd <= 16 and source_bd > 0:
        return "pcm_s16le"
    return "pcm_s24le"


def _demux_extension(track: AudioTrackInfo) -> str:
    c = track.codec_name.lower()
    prof = (track.profile or "").lower()
    if c == "ac3":
        return ".ac3"
    if c == "eac3":
        return ".eac3"
    if c == "truehd":
        return ".thd"
    if c == "dts":
        if "hd" in prof or "ma" in prof or "hra" in prof:
            return ".dtshd"
        return ".dts"
    if c == "flac":
        return ".flac"
    if c == "aac":
        return ".aac"
    if c == "opus":
        return ".opus"
    if c == "mp3":
        return ".mp3"
    if c.startswith("pcm_"):
        return ".wav"
    return ".mka"


def _unique_output_path(base_dir: Path, stem: str, ext: str, suffix: str = "") -> Path:
    candidate = base_dir / f"{stem}{suffix}{ext}"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        candidate = base_dir / f"{stem}{suffix}_{idx}{ext}"
        if not candidate.exists():
            return candidate
        idx += 1


def _channels_for_wavs(ch_count: int, layout: str) -> Tuple[str, List[Tuple[str, str]]]:
    """Return (normalized_layout, [(ffmpeg_ch_id, file_suffix), ...])."""
    if ch_count <= 1:
        return ("mono", [("FC", "C")])
    if ch_count == 2:
        return ("stereo", [("FL", "L"), ("FR", "R")])
    if ch_count == 3:
        if "lfe" in layout.lower():
            return ("2.1", [("FL", "L"), ("FR", "R"), ("LFE", "LFE")])
        return ("3.0", [("FL", "L"), ("FR", "R"), ("FC", "C")])
    if ch_count == 4:
        if "lfe" in layout.lower():
            return ("3.1", [("FL", "L"), ("FR", "R"), ("FC", "C"), ("LFE", "LFE")])
        return ("quad", [("FL", "L"), ("FR", "R"), ("BL", "BL"), ("BR", "BR")])
    if ch_count == 5:
        return ("5.0(side)", [("FL", "L"), ("FR", "R"), ("FC", "C"), ("SL", "SL"), ("SR", "SR")])
    if ch_count == 6:
        return (
            "5.1(side)",
            [("FL", "L"), ("FR", "R"), ("FC", "C"), ("LFE", "LFE"), ("SL", "SL"), ("SR", "SR")],
        )
    if ch_count >= 8:
        return (
            "7.1",
            [
                ("FL", "L"),
                ("FR", "R"),
                ("FC", "FC" if False else "C"),
                ("LFE", "LFE"),
                ("BL", "BL"),
                ("BR", "BR"),
                ("SL", "SL"),
                ("SR", "SR"),
            ],
        )
    # Fallback 7ch (6.1)
    return (
        "6.1",
        [
            ("FL", "L"),
            ("FR", "R"),
            ("FC", "C"),
            ("LFE", "LFE"),
            ("BC", "BC"),
            ("SL", "SL"),
            ("SR", "SR"),
        ],
    )


def _channel_layout_arg(channels: int) -> str:
    if channels == 2:
        return "stereo"
    if channels == 6:
        return "5.1(side)"
    if channels == 8:
        return "7.1"
    return f"{channels}c"


class AudioJobRunner:
    """Runs FFmpeg (and optional piped QAAC/FDK-AAC) with live progress and cancellation."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._proc2: Optional[subprocess.Popen] = None
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        for p in (self._proc2, self._proc):
            if p and p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass

    def _run_ffmpeg(
        self,
        cmd: List[str],
        duration: float,
        on_progress: Optional[Callable[[float], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._cancelled = False
        if on_log:
            on_log("执行命令: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))

        # Use -progress pipe:1 -nostats to get reliable machine-readable progress
        full_cmd = [cmd[0], "-hide_banner", "-y", "-progress", "pipe:1", "-nostats"] + cmd[1:]
        self._proc = subprocess.Popen(
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )

        stderr_lines: List[str] = []
        assert self._proc.stdout is not None
        assert self._proc.stderr is not None

        def _drain_stderr(pipe) -> None:
            try:
                for err_line in pipe:
                    stderr_lines.append(err_line)
            except Exception:
                pass

        err_thread = threading.Thread(target=_drain_stderr, args=(self._proc.stderr,), daemon=True)
        err_thread.start()

        for line in self._proc.stdout:
            if self._cancelled:
                break
            line = line.strip()
            if line.startswith("out_time_us=") and duration > 0:
                val = line.split("=", 1)[1]
                if val.isdigit():
                    sec = int(val) / 1_000_000.0
                    pct = min(99.5, max(0.0, (sec / duration) * 100.0))
                    if on_progress:
                        on_progress(pct)
            elif line == "progress=end":
                if on_progress:
                    on_progress(100.0)

        ret = self._proc.wait()
        err_thread.join(timeout=2.0)
        self._proc = None

        err_text = "".join(stderr_lines)
        if self._cancelled:
            raise InterruptedError("任务已取消")
        if ret != 0:
            tail = "\n".join(err_text.strip().splitlines()[-8:]) if err_text else "未知错误"
            raise RuntimeError(f"FFmpeg 处理失败 (退出码 {ret}):\n{tail}")

    def _run_piped_aac(
        self,
        ffmpeg_cmd: List[str],
        ext_cmd: List[str],
        duration: float,
        on_progress: Optional[Callable[[float], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._cancelled = False
        if on_log:
            on_log("管道编码: " + " ".join(ffmpeg_cmd) + " | " + " ".join(ext_cmd))

        self._proc = subprocess.Popen(
            [ffmpeg_cmd[0], "-hide_banner", "-y"] + ffmpeg_cmd[1:],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        self._proc2 = subprocess.Popen(
            ext_cmd,
            stdin=self._proc.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        assert self._proc.stdout is not None
        self._proc.stdout.close()

        # Parse FFmpeg stderr time= for progress
        assert self._proc.stderr is not None
        time_re = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
        ff_err_chunks: List[str] = []
        while True:
            if self._cancelled:
                break
            chunk = self._proc.stderr.read(256)
            if not chunk:
                break
            txt = chunk.decode("utf-8", errors="replace")
            ff_err_chunks.append(txt)
            m = time_re.search(txt)
            if m and duration > 0:
                sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                if on_progress:
                    on_progress(min(99.5, (sec / duration) * 100.0))

        ext_out, ext_err = self._proc2.communicate()
        ret2 = self._proc2.returncode
        ret1 = self._proc.wait()
        self._proc = None
        self._proc2 = None

        if self._cancelled:
            raise InterruptedError("任务已取消")
        if ret1 != 0 or ret2 != 0:
            msg = (ext_err.decode("utf-8", errors="replace") if ext_err else "") or "".join(ff_err_chunks)[-400:]
            raise RuntimeError(f"AAC 管道编码失败:\n{msg.strip()}")
        if on_progress:
            on_progress(100.0)

    def run_transcode(
        self,
        track: AudioTrackInfo,
        opts: TranscodeOptions,
        on_progress: Optional[Callable[[float], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> List[str]:
        ffmpeg = find_binary("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("未找到 ffmpeg.exe，请确保 bin 目录下存在 ffmpeg.exe。")

        src_path = Path(track.file_path)
        out_dir = Path(opts.output_dir) if opts.output_dir else src_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)

        track_suffix = f"_track{track.audio_index + 1}" if track.total_audio_tracks > 1 else ""
        if track.language and track.total_audio_tracks > 1:
            track_suffix += f"_{track.language}"
        stem = f"{src_path.stem}{track_suffix}"
        map_spec = f"0:a:{track.audio_index}"

        mode = opts.mode

        # 1) Pure stream-copy modes (Demux & Extract core)
        if mode == "Demux":
            ext = _demux_extension(track)
            out_path = _unique_output_path(out_dir, stem, ext)
            cmd = [ffmpeg, "-i", str(src_path), "-map", map_spec, "-vn", "-sn", "-dn", "-c:a", "copy", str(out_path)]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "Extract core from TrueHD":
            if track.codec_name.lower() != "truehd":
                raise RuntimeError(f"当前选中音轨编码为 {track.codec_name.upper()}，不是 TrueHD 音轨。")
            out_path = _unique_output_path(out_dir, stem, ".thd", "_core")
            cmd = [
                ffmpeg, "-i", str(src_path), "-map", map_spec,
                "-c:a", "copy", "-bsf:a", "truehd_core", "-f", "truehd", str(out_path),
            ]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "Extract core from DTS-HD":
            if track.codec_name.lower() != "dts":
                raise RuntimeError(f"当前选中音轨编码为 {track.codec_name.upper()}，不是 DTS / DTS-HD 音轨。")
            out_path = _unique_output_path(out_dir, stem, ".dts", "_core")
            cmd = [
                ffmpeg, "-i", str(src_path), "-map", map_spec,
                "-c:a", "copy", "-bsf:a", "dca_core", "-f", "dts", str(out_path),
            ]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "Extract core from E-AC-3":
            if track.codec_name.lower() != "eac3":
                raise RuntimeError(f"当前选中音轨编码为 {track.codec_name.upper()}，不是 E-AC-3 音轨。")
            out_path = _unique_output_path(out_dir, stem, ".eac3", "_core")
            cmd = [
                ffmpeg, "-i", str(src_path), "-map", map_spec,
                "-c:a", "copy", "-bsf:a", "eac3_core", "-f", "eac3", str(out_path),
            ]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        # 2) WAVS (split multi-channel to individual mono WAVs)
        if mode == "WAVS":
            target_ch = opts.channels or track.channels or 2
            norm_layout, ch_list = _channels_for_wavs(target_ch, track.channel_layout)
            pcm = _pcm_codec_for_bit_depth(opts.bit_depth, track.bit_depth)

            filter_parts = []
            if opts.sample_rate:
                filter_parts.append(f"aresample={opts.sample_rate}:resampler=soxr")
            filter_parts.append(f"aformat=channel_layouts={norm_layout}")
            ch_labels = "".join(f"[{cid}]" for cid, _ in ch_list)
            filter_chain = f"[{map_spec}]" + ",".join(filter_parts) + f",channelsplit=channel_layout={norm_layout}{ch_labels}"

            cmd = [ffmpeg, "-i", str(src_path), "-filter_complex", filter_chain]
            outputs: List[str] = []
            for cid, ch_suffix in ch_list:
                out_p = _unique_output_path(out_dir, stem, ".wav", f"_{ch_suffix}")
                outputs.append(str(out_p))
                cmd += ["-map", f"[{cid}]", "-c:a", pcm, "-rf64", "auto", str(out_p)]

            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return outputs

        # 3) Common filter args for transcoding
        af_chain: List[str] = []
        if opts.sample_rate:
            af_chain.append(f"aresample={opts.sample_rate}:resampler=soxr")

        effective_ch = opts.channels or track.channels
        # FFmpeg dca encoder supports at most 5.1 (6ch)
        if mode == "DTS" and effective_ch and effective_ch > 6:
            effective_ch = 6
            af_chain.append("aformat=channel_layouts=5.1(side)")
        elif opts.channels:
            af_chain.append(f"aformat=channel_layouts={_channel_layout_arg(opts.channels)}")

        common_in = [ffmpeg, "-i", str(src_path), "-map", map_spec, "-vn", "-sn", "-dn"]
        if af_chain:
            common_in += ["-af", ",".join(af_chain)]

        if mode == "WAV":
            pcm = _pcm_codec_for_bit_depth(opts.bit_depth, track.bit_depth)
            out_path = _unique_output_path(out_dir, stem, ".wav")
            cmd = common_in + ["-c:a", pcm, "-rf64", "auto", str(out_path)]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "WAV(RF64)":
            pcm = _pcm_codec_for_bit_depth(opts.bit_depth, track.bit_depth)
            out_path = _unique_output_path(out_dir, stem, ".wav", "_rf64")
            cmd = common_in + ["-c:a", pcm, "-rf64", "always", str(out_path)]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "FLAC":
            out_path = _unique_output_path(out_dir, stem, ".flac")
            cmd = common_in + ["-c:a", "flac", "-compression_level", "8"]
            if opts.bit_depth == "16-bit":
                cmd += ["-sample_fmt", "s16"]
            elif opts.bit_depth == "24-bit":
                cmd += ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
            cmd.append(str(out_path))
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "AC3":
            out_path = _unique_output_path(out_dir, stem, ".ac3")
            cmd = common_in + ["-c:a", "ac3", "-b:a", f"{opts.bitrate_kbps}k", str(out_path)]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "EAC3":
            out_path = _unique_output_path(out_dir, stem, ".eac3")
            cmd = common_in + ["-c:a", "eac3", "-b:a", f"{opts.bitrate_kbps}k", str(out_path)]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "DTS":
            out_path = _unique_output_path(out_dir, stem, ".dts")
            cmd = common_in + ["-c:a", "dca", "-strict", "-2", "-b:a", f"{opts.bitrate_kbps}k", str(out_path)]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        if mode == "AAC":
            out_path = _unique_output_path(out_dir, stem, ".aac")
            backend_name, backend_bin = detect_aac_backend()
            if backend_name.startswith("QAAC") and backend_bin:
                ff_pipe = common_in + ["-c:a", "pcm_f32le", "-f", "wav", "-"]
                ext_cmd = [backend_bin, "--ignorelength", "--adts", "-c", str(opts.bitrate_kbps), "-o", str(out_path), "-"]
                self._run_piped_aac(ff_pipe, ext_cmd, track.duration, on_progress, on_log)
                return [str(out_path)]
            if backend_name == "FDK-AAC" and backend_bin:
                ff_pipe = common_in + ["-c:a", "pcm_s24le", "-f", "wav", "-"]
                ext_cmd = [backend_bin, "--ignorelength", "--transport-format", "2", "-b", str(opts.bitrate_kbps * 1000), "-o", str(out_path), "-"]
                self._run_piped_aac(ff_pipe, ext_cmd, track.duration, on_progress, on_log)
                return [str(out_path)]

            cmd = common_in + [
                "-c:a", "aac", "-b:a", f"{opts.bitrate_kbps}k",
                "-f", "adts", str(out_path),
            ]
            self._run_ffmpeg(cmd, track.duration, on_progress, on_log)
            return [str(out_path)]

        raise ValueError(f"不支持的输出模式: {mode}")

    def run_assemble(
        self,
        opts: AssembleOptions,
        duration: float = 0.0,
        on_progress: Optional[Callable[[float], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> str:
        ffmpeg = find_binary("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("未找到 ffmpeg.exe，请确保 bin 目录下存在 ffmpeg.exe。")

        ff_layout, slots = CHANNEL_LAYOUTS[opts.layout_key]
        missing = [name for name, _ in slots if not opts.slot_files.get(name)]
        if missing:
            raise RuntimeError(f"以下声道尚未指定文件: {', '.join(missing)}")
        if not opts.output_path:
            raise RuntimeError("请先指定输出文件路径。")

        out_path = Path(opts.output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = [ffmpeg]
        in_labels = []
        map_entries = []
        for idx, (slot_name, ff_ch) in enumerate(slots):
            cmd += ["-i", opts.slot_files[slot_name]]
            in_labels.append(f"[{idx}:a]")
            map_entries.append(f"{idx}.0-{ff_ch}")

        join_filter = (
            "".join(in_labels)
            + f"join=inputs={len(slots)}:channel_layout={ff_layout}:map={'|'.join(map_entries)}"
        )
        if opts.sample_rate:
            join_filter += f",aresample={opts.sample_rate}:resampler=soxr"
        join_filter += "[out]"

        cmd += ["-filter_complex", join_filter, "-map", "[out]"]

        fmt = opts.output_format
        if fmt == "WAV":
            pcm = _pcm_codec_for_bit_depth(opts.bit_depth, 24)
            cmd += ["-c:a", pcm, "-rf64", "auto", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "WAV(RF64)":
            pcm = _pcm_codec_for_bit_depth(opts.bit_depth, 24)
            cmd += ["-c:a", pcm, "-rf64", "always", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "FLAC":
            cmd += ["-c:a", "flac", "-compression_level", "8"]
            if opts.bit_depth == "16-bit":
                cmd += ["-sample_fmt", "s16"]
            elif opts.bit_depth == "24-bit":
                cmd += ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
            cmd.append(str(out_path))
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "AC3":
            cmd += ["-c:a", "ac3", "-b:a", f"{opts.bitrate_kbps}k", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "EAC3":
            cmd += ["-c:a", "eac3", "-b:a", f"{opts.bitrate_kbps}k", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "DTS":
            if len(slots) > 6:
                raise RuntimeError("开源 FFmpeg DTS 编码器最高支持 5.1 (6声道)，7.1 请选择 EAC3 / FLAC / WAV(RF64) / TrueHD。")
            cmd += ["-c:a", "dca", "-strict", "-2", "-b:a", f"{opts.bitrate_kbps}k", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "TrueHD":
            cmd += ["-c:a", "truehd", "-strict", "-2", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        if fmt == "AAC":
            backend_name, backend_bin = detect_aac_backend()
            if backend_name.startswith("QAAC") and backend_bin:
                ff_pipe = cmd + ["-c:a", "pcm_f32le", "-f", "wav", "-"]
                ext_cmd = [backend_bin, "--ignorelength", "--adts", "-c", str(opts.bitrate_kbps), "-o", str(out_path), "-"]
                self._run_piped_aac(ff_pipe, ext_cmd, duration, on_progress, on_log)
                return str(out_path)
            if backend_name == "FDK-AAC" and backend_bin:
                ff_pipe = cmd + ["-c:a", "pcm_s24le", "-f", "wav", "-"]
                ext_cmd = [backend_bin, "--ignorelength", "--transport-format", "2", "-b", str(opts.bitrate_kbps * 1000), "-o", str(out_path), "-"]
                self._run_piped_aac(ff_pipe, ext_cmd, duration, on_progress, on_log)
                return str(out_path)
            cmd += ["-c:a", "aac", "-b:a", f"{opts.bitrate_kbps}k", "-f", "adts", str(out_path)]
            self._run_ffmpeg(cmd, duration, on_progress, on_log)
            return str(out_path)

        raise ValueError(f"不支持的拼装格式: {fmt}")
