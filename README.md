# LocalBox v6.9

电脑与手机通用的极简全能离线工具箱、联邦聚合搜索与分层情报流水线。无广告、无会员、零构建步骤、纯本地处理文件，支持零服务器成本部署到 GitHub Pages + GitHub Actions。

## 快速开始（需 Python 3.10+）
- **Windows 本机安全模式**：双击 **`start.bat`**（自动创建 `.venv`、装 3 个核心依赖、跑首次采集、打开 `http://127.0.0.1:8080`，端口被占自动顺延）。
- **手机同 Wi-Fi 互传/扫码直连**：双击 **`start-lan.bat`**。电脑端免 PIN，可在「局域网快传」生成扫码直连二维码（默认路由 IP 排第一）；手机端读写操作均受 8 位随机 PIN + 按 IP 指数退避保护。
  > **安全说明**：`--lan` 默认为明文 HTTP，**仅建议在可信的家庭/个人 Wi-Fi 局域网中使用**，勿在公共 Wi-Fi 或不可信网络开启。如需跨不可信网络或远程安全访问，建议保持本机默认模式配合 **Tailscale / WireGuard 隧道**，或通过 `python server.py --lan --tls-cert cert.pem --tls-key key.pem` 启用原生 HTTPS（同时可在局域网解锁 PWA 离线安装与 WebCrypto AES-256-GCM）。
  > 局域网纯 HTTP 环境下，浏览器会禁用 Service Worker 与 WebCrypto（AES-256-GCM 加密箱需在本机 `127.0.0.1`、HTTPS 或 GitHub Pages 下使用）；其余工具（含 SHA-256、UUID、复制、二维码生成）均已做纯 JS 全端兼容。
- **Linux / macOS**：直接运行 `./start.sh`（已带 `0755` 权限）。

## 体积与配额上限
- 跨端共享剪贴板：单次上限 **512KB**（超限返回 HTTP 413；更大文本请使用文件快传）。
- 局域网文件快传：单文件上限 **100MB**，共享目录总配额 **500MB**（存至 `data/lan_share`）。
- 本地离线 OCR：单张图片上限 **15MB**，单次识别超时 45 秒、超时自愈上限 90 秒。

## 可选离线与增强能力
- **完全断网使用 PDF / 二维码识别**：
  1. 首次需在联网环境下执行一次 `python pipeline/fetch_vendor.py`（将 `pdf-lib.min.js` 与 `jsQR.js` 下载至 `public/vendor/`；服务端状态与体检脚本会同时校验文件体积与关键导出符号，损坏/截断将自动识别并重下）。
  2. 若之前已安装 PWA，下载完成后联网刷新一次页面即可自动同步写入 Service Worker 离线缓存。
  3. 若部署到 GitHub Pages，需一并提交并推送 `public/vendor/` 目录，线上 Pages 才会包含离线依赖包。
- **本地离线 OCR**：执行 `.venv/Scripts/python -m pip install -r requirements-ocr.txt`（Linux/macOS 用 `.venv/bin/python`），图片页支持 `Ctrl+V` 直接粘贴截图识别。
- **本地文档/代码笔记检索**：在 `.env` 配置 `LOCAL_DOCS_DIRS=目录1;目录2`，支持 SQLite FTS5 增量索引与脱敏相对路径展示；大目录首次检索自动转后台建库，返回 HTTP 202 与扫描进度并在前端自动重试。
- **自建 SearXNG**：在 `.env` 配置 `SEARXNG_URL`；若指向本机/内网自建地址，需额外显式设置 `SEARXNG_ALLOW_LOCAL=true`。
- **企业强制代理网络**：默认单页抓取与公网 SearXNG 采用直连 IP 钉选防 SSRF；如所处网络只能经代理出网，可在 `.env` 显式配置 `OUTBOUND_PROXY=http://...`（仍会严格拦截本机/内网/保留网段目标与重定向）。

## 开源协议
MIT License（见 [LICENSE](LICENSE)）。
