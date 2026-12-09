#!/bin/bash
# Step2 后端启动脚本
cd "$(dirname "$0")/.."
exec ./.venv/bin/uvicorn app.main:app --app-dir backend --port 8010 "$@"
