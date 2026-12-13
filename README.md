# LocalBox v6.9.3

电脑与手机通用的极简全能离线工具箱、联邦聚合搜索与分层情报流水线。无广告、无会员、零构建步骤、纯本地处理文件，支持 **Windows/Linux/macOS 本地运行**、**GitHub Pages 零成本托管** 以及 **云端自动打包独立安卓 APK**。

## 1. 本地运行（需 Python 3.10+）
- **Windows 本机安全模式**：双击 **`start.bat`**（自动创建 `.venv`、装 3 个核心依赖、跑首次采集、打开 `http://127.0.0.1:8080`，端口被占自动顺延）。
- **手机同 Wi-Fi 互传/扫码直连**：双击 **`start-lan.bat`**。电脑端免 PIN，可在「局域网快传」生成扫码直连二维码（默认路由 IP 排第一）；手机端读写操作均受 8 位随机 PIN + 按 IP 指数退避保护。
  > **安全说明**：`--lan` 默认为明文 HTTP，**仅建议在可信的家庭/个人 Wi-Fi 局域网中使用**，勿在公共 Wi-Fi 或不可信网络开启。如需跨不可信网络或远程安全访问，建议保持本机默认模式配合 **Tailscale / WireGuard 隧道**，或通过 `python server.py --lan --tls-cert cert.pem --tls-key key.pem` 启用原生 HTTPS（同时可在局域网解锁 PWA 离线安装与 WebCrypto AES-256-GCM）。
  > 局域网纯 HTTP 环境下，浏览器会禁用 Service Worker 与 WebCrypto（AES-256-GCM 加密箱需在本机 `127.0.0.1`、HTTPS、GitHub Pages 或独立安卓 APK 中使用）；其余工具（含 SHA-256、UUID、复制、二维码生成）均已做纯 JS 全端兼容。
- **Linux / macOS**：直接运行 `./start.sh`（已带 `0755` 权限）。

## 2. GitHub Pages 零成本部署（HTTPS PWA + 每日自动更新）
1. 在 GitHub 新建仓库并推送本项目全部文件（如需线上离线 PDF/二维码，先本地跑一次 `python pipeline/fetch_vendor.py` 并一并提交 `public/vendor/`）。
2. 打开仓库 `Settings -> Actions -> General -> Workflow permissions`，勾选 **Read and write permissions** 并保存。
3. 打开仓库 `Settings -> Pages -> Build and deployment`，将 **Source** 改为 **GitHub Actions**。
4. 进入仓库 `Actions` 页面，手动运行一次 `Daily Intel Pipeline`，完成后会自动链式触发 `Deploy Toolbox to GitHub Pages`；以后每天北京时间 08:00 自动更新。
5. 手机浏览器打开 `https://<用户名>.github.io/<仓库名>/` → 点「添加到主屏幕」即可离线使用。

## 3. 安卓独立 APK 云端打包（免装 Android Studio）
项目内置极简原生 Java WebView 工程（`android/`）与云端编译流水线（`.github/workflows/android-apk.yml`），通过 `WebViewAssetLoader` 在离线 `https://appassets.androidplatform.net` 安全上下文运行，编译时自动打包 `pdf-lib` 与 `jsQR`，**AES-256-GCM 加密箱、PDF 全家桶、图片处理、二维码识别、Android 10+ 零权限导出至 `Download/LocalBox/`** 全部离线可用：
1. 推送代码到 GitHub 后，进入仓库 **Actions** → 左侧点击 **Build Android APK** → 点击 **Run workflow**（或推送 `v*` 标签自动发布到 Releases）。
2. 等待约 2 分钟，构建完成后在页面下方 **Artifacts** 下载 `LocalBox-android-apk` 解压安装即可。
3. 装好 APK 后，可在「状态与备份」填入你的 GitHub Pages `https://<用户名>.github.io/<仓库名>/data/briefs.json`，即可让独立 APK 联网同步每日情报、断网自动回退本地缓存；若需连接电脑局域网快传，在「快传」页填入电脑地址一键调系统浏览器打开。
4. **关于长期覆盖升级签名**：未配置签名 Secrets 时默认构建 Debug 签名包（CI 已开启 Debug keystore 缓存以兼容短期覆盖安装，但 GitHub 缓存 7 天无访问会自动回收，失效后覆盖安装会提示签名冲突）。如需长期直接覆盖升级不丢应用内收藏，建议一次性生成个人签名证书并配置 4 个仓库 Secrets：
   - 生成证书：`keytool -genkeypair -v -keystore release.jks -alias localbox -keyalg RSA -keysize 2048 -validity 10000`
   - 转 Base64（PowerShell）：`[Convert]::ToBase64String([IO.File]::ReadAllBytes("release.jks")) | Set-Clipboard`（macOS/Linux：`base64 -w0 release.jks`）
   - 在 GitHub 仓库 `Settings -> Secrets and variables -> Actions` 添加：`ANDROID_KEYSTORE_BASE64`、`ANDROID_KEYSTORE_PASS`、`ANDROID_KEY_ALIAS`、`ANDROID_KEY_PASS`，下次构建会自动切换 Release 正式签名。

## 4. 体积与配额上限（本地服务模式）
- 跨端共享剪贴板：单次上限 **512KB**（超限返回 HTTP 413；更大文本请使用文件快传）。
- 局域网文件快传：单文件上限 **100MB**，共享目录总配额 **500MB**（存至 `data/lan_share`）。
- 本地离线 OCR：单张图片上限 **15MB**，单次识别超时 45 秒、超时自愈上限 90 秒。

## 5. 可选离线与增强能力
- **完全断网使用 PDF / 二维码识别（本地与 Pages）**：
  1. 首次需在联网环境下执行一次 `python pipeline/fetch_vendor.py`（将 `pdf-lib.min.js` 与 `jsQR.js` 下载至 `public/vendor/`；服务端状态与体检脚本会同时校验文件体积与关键导出符号，损坏/截断将自动识别并重下）。
  2. 若之前已安装 PWA，下载完成后联网刷新一次页面即可自动同步写入 Service Worker 离线缓存。
  3. 若部署到 GitHub Pages，需一并提交并推送 `public/vendor/` 目录，线上 Pages 才会包含离线依赖包。
- **本地离线 OCR**：执行 `.venv/Scripts/python -m pip install -r requirements-ocr.txt`（Linux/macOS 用 `.venv/bin/python`），图片页支持 `Ctrl+V` 直接粘贴截图识别。
- **本地文档/代码笔记检索**：在 `.env` 配置 `LOCAL_DOCS_DIRS=目录1;目录2`，支持 SQLite FTS5 增量索引与脱敏相对路径展示；大目录首次检索自动转后台建库，返回 HTTP 202 与扫描进度并在前端自动重试。
- **自建 SearXNG**：在 `.env` 配置 `SEARXNG_URL`；若指向本机/内网自建地址，需额外显式设置 `SEARXNG_ALLOW_LOCAL=true`。
- **企业强制代理网络**：默认单页抓取与公网 SearXNG 采用直连 IP 钉选防 SSRF；如所处网络只能经代理出网或开启了 TUN Fake-IP（`198.18.x.x`），可在 `.env` 显式配置 `OUTBOUND_PROXY=http://...`（仍会严格拦截本机/内网/保留网段目标与重定向）。

## 开源协议
MIT License（见 [LICENSE](LICENSE)）。
