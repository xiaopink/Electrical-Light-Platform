"""模块库来源解析：支持本地目录与网盘(SMB)等多套模块库切换。

来源定义在 config/sources.json：
  default: 默认来源 id
  sources: 列表，每项含 id/name/type/dir/backup
    dir 与 backup 为绝对路径或相对项目根目录的路径。
"""
import json
import os
import pathlib


ROOT = str(pathlib.Path(__file__).resolve().parents[2])
SOURCES_PATH = os.path.join(ROOT, 'config', 'sources.json')


def _default_config():
    return {
        'default': 'local',
        'sources': [
            {'id': 'local', 'name': '本地模块库', 'type': 'local', 'dir': '模块库_demo', 'backup': '模块库备份'},
        ],
    }


def _abs(base, value):
    value = str(value or '')
    return value if os.path.isabs(value) else os.path.join(base, value)


def load_config():
    """读取 config/sources.json；缺失/损坏时回落为仅本地来源。"""
    try:
        with open(SOURCES_PATH, encoding='utf-8') as f:
            data = json.load(f)
        sources = data.get('sources') if isinstance(data, dict) else None
        if not isinstance(sources, list) or not sources:
            return _default_config()
        return {'default': data.get('default') or sources[0]['id'], 'sources': sources}
    except Exception:
        return _default_config()


def all_sources():
    """返回规范化后的来源列表：绝对路径 + 可达性探测。"""
    cfg = load_config()
    result = []
    seen = set()
    for item in cfg['sources']:
        sid = str(item.get('id') or '').strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        directory = _abs(ROOT, item.get('dir'))
        backup = _abs(ROOT, item.get('backup', ''))
        result.append({
            'id': sid,
            'name': str(item.get('name') or sid),
            'type': str(item.get('type') or 'local'),
            'dir': directory,
            'backup': backup,
            'available': os.path.isdir(directory),
        })
    if not result:
        fallback = _default_config()['sources'][0]
        directory = _abs(ROOT, fallback['dir'])
        result.append({
            'id': fallback['id'],
            'name': fallback['name'],
            'type': 'local',
            'dir': directory,
            'backup': _abs(ROOT, fallback['backup']),
            'available': os.path.isdir(directory),
        })
    return result


def default_source_id():
    return load_config().get('default') or 'local'


def resolve(source_id):
    """按来源 id 查找来源；找不到返回 None。"""
    if source_id:
        for item in all_sources():
            if item['id'] == source_id:
                return item
    return None


def resolve_or_default(source_id):
    """按来源 id 查找，缺省返回默认来源。"""
    item = resolve(source_id) if source_id else None
    if item is None:
        for entry in all_sources():
            if entry['id'] == default_source_id():
                return entry
        item = all_sources()[0]
    return item
