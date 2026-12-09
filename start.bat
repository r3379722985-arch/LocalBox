@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"

echo [1/3] 检查 Python 3.10+ 与隔离环境...
if not exist "!VENV_PY!" (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if errorlevel 1 (
        echo [错误] 未检测到 Python 3.10 或更高版本，请先安装并勾选 Add to PATH。
        pause
        exit /b 1
    )
    echo 首次运行，正在创建隔离虚拟环境 .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建 .venv 失败。
        pause
        exit /b 1
    )
)

"!VENV_PY!" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [错误] 当前 .venv 的 Python 版本低于 3.10，请删除 .venv 后用 Python 3.10+ 重试。
    pause
    exit /b 1
)

"!VENV_PY!" -c "import httpx, feedparser, yaml" >nul 2>&1
if errorlevel 1 (
    echo 正在向 .venv 安装 3 个轻量核心依赖...
    "!VENV_PY!" -m pip install -r requirements.txt -q
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络连接后重试。
        pause
        exit /b 1
    )
)

echo [2/3] 运行一次情报采集与增量去重...
"!VENV_PY!" -X utf8 pipeline\run.py
if errorlevel 1 (
    echo [警告] 本次采集出现异常（上方有错误详情），仍将继续启动本地工具箱界面...
)

echo [3/3] 启动 LocalBox 本机安全服务...
"!VENV_PY!" -X utf8 server.py --port 8080 --open
pause
