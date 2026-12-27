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

## 换机使用说明

1. 从本仓库 **Releases** 下载 `PureAudioTool.exe`，放入任意文件夹。
2. 在同级新建 `bin/` 文件夹，放入开源引擎：
   - **必需**：`ffmpeg.exe`、`ffprobe.exe`
   - **可选（提升 AAC 音质）**：`qaac64.exe`（+ `libsoxr64.dll`）或 `fdkaac.exe`，程序启动时自动检测优先调用，无可用环境时自动回退 FFmpeg AAC。

## 从源码运行或打包

```bash
pip install -r requirements.txt
python src/main.py
```

执行 `build_portable.bat` 即可重新生成 `dist\PureAudioTool.exe`。
