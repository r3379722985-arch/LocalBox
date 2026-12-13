# LocalBox v8.1

电脑与手机通用的旗舰级纯本地离线工具箱、联邦聚合搜索、局域网快传、音视频工坊与 AI Agent MCP 个人数据底座。支持 **Windows/Linux/macOS 本地运行**、**GitHub Pages 零成本托管** 与 **独立离线安卓 APK**。

## 核心亮点
- **纯本地全能工具箱 + 内存接力**：图片压缩/水印/裁剪/拼图、PDF 双向全家桶（多图合 PDF / PDF 转高清图 / 合并 / 拆分 / 旋转 / 水印 / N-up）、AES-256-GCM 零知识加密箱、文件 SHA-256/512（Web Worker 后台防卡顿）、**零依赖纯本地 ZIP 打包与按需单文件解包**；任意产物自动浮出顶部接力栏一键直送下一工具。
- **安卓端侧真离线 OCR + 系统分享菜单**：独立 APK 内置 Google ML Kit 中英文离线模型（带 EXIF 旋转校正与 ARM ABI 瘦身），断网不连电脑也能离线取字；支持从手机相册/浏览器/文件管理器直接「分享 → LocalBox」导入**文本、链接、图片与 PDF**。
- **局域网扫码免 PIN + SSE 实时同步 + 剪贴板历史**：二维码内嵌 60 秒单次配对码免手输 PIN；SSE 零轮询实时同步剪贴板（保留最近 20 条历史）与文件列表，支持上传百分比进度条与一键打包 ZIP 下载。
- **惰性本机 FFmpeg 音视频工坊**：自动探测本机 `ffmpeg`（或 `.env` 的 `FFMPEG_BIN`），存在即解锁无损裁剪、提取 MP3/WAV/M4A 音频、双通道调色板高清 GIF 与全端兼容 `yuv420p` 视频压缩。
- **标准 MCP Server（8 工具打通 AI Agent）**：运行 `python -X utf8 pipeline/mcp_server.py`，即可让 Antigravity / Cursor / Claude Desktop 直接检索本地情报库、FTS5 本地笔记、离线网页归档库、安全抓取网页、调用本机 OCR 并**双向读写跨端共享剪贴板**。
- **自带自动化回归测试与 CI**：执行 `python -X utf8 -m unittest discover -s tests -v` 一键跑完全栈安全与功能回归，GitHub Actions 每次推送自动跑 CI。

## 1. 本地运行（需 Python 3.10+）
- **Windows 本机模式**：双击 **`start.bat`**（自动建 `.venv`、装 3 个核心依赖、采集并打开 `http://127.0.0.1:8080`）。
- **手机同 Wi-Fi 互传/扫码直连**：双击 **`start-lan.bat`**（电脑免 PIN；手机扫码免密直连或手输 8 位 PIN）。
- **Linux / macOS**：运行 `./start.sh`。

## 2. 接入 AI Agent MCP
在任意支持 MCP 的客户端配置中加入（可在设置页一键复制）：
```json
{
  "mcpServers": {
    "localbox": {
      "command": "python",
      "args": ["-X", "utf8", "<LocalBox目录>/pipeline/mcp_server.py"]
    }
  }
}
```

## 3. GitHub Pages 与安卓独立 APK 云端打包
1. 推送全部文件至 GitHub，开启 `Settings -> Actions -> Read and write permissions` 与 `Settings -> Pages -> GitHub Actions`。
2. `CI Regression Tests` 会自动跑通回归测试；在 **Actions** 运行 `Daily Intel Pipeline`（自动推 Pages）与 `Build Android APK`（或推 `v8.1.0` 标签自动发布 APK 至 Releases）。

## 开源协议
MIT License（见 [LICENSE](LICENSE)）。
