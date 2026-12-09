@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"

if not exist "!VENV_PY!" (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if errorlevel 1 (
        echo [错误] 未检测到 Python 3.10 或更高版本。
        pause
        exit /b 1
    )
    python -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建 .venv 失败。
        pause
        exit /b 1
    )
)

"!VENV_PY!" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [错误] 当前 .venv 版本低于 3.10，请删除 .venv 后重试。
    pause
    exit /b 1
)

"!VENV_PY!" -c "import httpx, feedparser, yaml" >nul 2>&1
if errorlevel 1 (
    "!VENV_PY!" -m pip install -r requirements.txt -q
    if errorlevel 1 (
        echo [错误] 依赖安装失败。
        pause
        exit /b 1
    )
)

echo [1/2] 运行一次情报采集与增量去重...
"!VENV_PY!" -X utf8 pipeline\run.py
if errorlevel 1 (
    echo [警告] 本次采集出现异常，仍将继续启动界面...
)

echo [2/2] 启动 LocalBox 局域网模式（非本机访问需输入随机 PIN）...
"!VENV_PY!" -X utf8 server.py --lan --port 8080 --open
pause
