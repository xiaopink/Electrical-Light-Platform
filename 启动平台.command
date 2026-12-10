#!/bin/bash
cd "$(dirname "$0")"
echo "启动电网轻量化平台… 关闭此窗口即停止服务"
echo "浏览器打开: http://127.0.0.1:8010"
exec ./.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8010
