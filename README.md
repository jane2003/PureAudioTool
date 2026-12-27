# PureAudioTool — 影视音频极简工具箱

面向影视后期与蓝光音轨处理的极简、纯离线、免登录 Windows 桌面音频工具。

## 核心功能

### 1. 转码 / 抽核
- 支持直接拖入单条音轨或 `.mkv / .m2ts / .mp4 / .ts` 视频容器（自动识别并勾选多音轨）
- 12 种精简模式：
  - `WAVS`（多声道拆分独立单声道 WAV：`L / R / C / LFE / SL / SR / BL / BR`）
  - `WAV` / `WAV(RF64)`（支持 >4GB 多声道 24-bit 母带）
  - `AC3` / `EAC3` / `DTS` / `FLAC` / `AAC`（原生 ADTS `.aac`）
  - `Demux`（无损提取原音轨）
  - `Extract core from TrueHD` / `Extract core from DTS-HD` / `Extract core from E-AC-3`（纯无损抽核）

### 2. 声道拼装
- 支持一次性拖入多个单声道 WAV，自动按 `_L / _R / _C / _LFE / _SL / _SR / _BL / _BR` 后缀归位
- 一键拼装输出为 `AC3 / EAC3 / WAV / WAV(RF64) / FLAC / AAC / DTS / TrueHD`

### 3. 纯绿色便携设计
- 默认自定义输入/输出目录，**默认不写入源目录**，防止污染母带文件夹
- 配置保存在程序同级 `config.json` 中，不写注册表，可随时整体移动到任意盘符或 U 盘运行

## 换机使用说明（开箱即用）

1. 前往本仓库 [Releases](https://github.com/jane2003/PureAudioTool/releases/latest) 页面下载完整绿色整合包 **`PureAudioTool_Portable_v1.0.0_Win64.zip`**（已内置 `PureAudioTool.exe`、`ffmpeg.exe`、`ffprobe.exe`、`qaac64.exe`、`libsoxr64.dll`）。
2. 解压到任意盘符/文件夹，直接双击 **`PureAudioTool.exe`** 即可使用（免安装、免登录、完全离线）。
   - 若目标电脑已装 Apple 运行库，AAC 自动调用 `QAAC (Apple)`；若未装，自动平滑回退到内置 `FFmpeg AAC`，无需任何手动配置。

## 从源码运行或打包

```bash
pip install -r requirements.txt
python src/main.py
```

执行 `build_portable.bat` 即可重新生成 `dist\PureAudioTool.exe`。
