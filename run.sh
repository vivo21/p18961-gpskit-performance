#!/usr/bin/env bash
# gpskit 判分一键入口（32 例）。
# 运行前：
#   export GPSKIT_ADMIN_DSN=postgresql://postgres@127.0.0.1:5433/postgres
#   export PGPASSWORD=...   # 或使用 ~/.pgpass；不要把口令写进仓库
#   Python 3.13 环境已按 README 安装 gpskit/backend/requirements-dev.txt
set -u
cd "$(dirname "$0")"
PYTHON_BIN="${GPSKIT_PYTHON:-python}"
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
exec "$PYTHON_BIN" verifier/run_verifier.py
