"""入库种子模块库（幂等）：./.venv/bin/python backend/seed.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
ROOT = os.path.dirname(os.path.dirname(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app.database as db
from engine.module_catalog import load_module_manifest
db.init_db()
module_dir = os.path.join(ROOT, '模块库_demo')
template_dir = os.path.join(os.path.dirname(ROOT), '样本', '技术文件初版')
records = load_module_manifest(module_dir, template_dir=template_dir)
result = db.sync_modules(records)
print(f"已同步模块: {len(records)}（新增 {result['added']} / 更新 {result['updated']} / 移除 {result['removed']}）")
