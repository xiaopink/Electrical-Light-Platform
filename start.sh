#!/bin/bash
# 一键启动电网轻量化平台：单端口 8010 同时提供前端 + API
cd "$(dirname "$0")"
echo "启动平台: http://127.0.0.1:8010"
exec ./.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8010
