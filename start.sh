#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

VENV_PY=".venv/bin/python"

if [ ! -x "$VENV_PY" ]; then
  if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
    echo "[错误] 需要 Python 3.10 或更高版本。"
    exit 1
  fi
  echo "[1/3] 创建隔离环境 .venv..."
  python3 -m venv .venv
fi

if ! "$VENV_PY" -c "import httpx, feedparser, yaml" >/dev/null 2>&1; then
  echo "[1/3] 安装轻量依赖到 .venv..."
  "$VENV_PY" -m pip install -r requirements.txt -q
fi

echo "[2/3] 运行一次情报采集与增量去重..."
"$VENV_PY" -X utf8 pipeline/run.py || echo "[警告] 采集出现异常，继续启动界面..."

echo "[3/3] 启动 LocalBox 本地服务..."
"$VENV_PY" -X utf8 server.py --port 8080 "$@"
