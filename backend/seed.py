"""入库种子模块库（幂等）：./.venv/bin/python backend/seed.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import app.database as db
db.init_db()
manifest = os.path.join(os.path.dirname(__file__), '..', '模块库_demo', 'manifest.json')
n = db.seed_from_manifest(manifest)
print(f'已入库模块: {len(n)}')
