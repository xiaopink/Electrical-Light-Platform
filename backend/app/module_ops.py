"""模块管理操作：重命名、上传覆盖、单步回滚和文档首页缩略图。"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from docx import Document

import app.database as db
from engine.module_catalog import load_module_manifest, patch_manifest_record


ADMIN_LOCK = threading.RLock()


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M')


def _today():
    return datetime.now().strftime('%Y-%m-%d')


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def incoming_dir(backup_root):
    path = Path(backup_root) / '.incoming'
    path.mkdir(parents=True, exist_ok=True)
    return path


def rollback_info(backup_root, module_id):
    folder = Path(backup_root) / str(module_id)
    meta_path = folder / 'meta.json'
    previous = folder / 'previous.docx'
    if not meta_path.exists() or not previous.exists():
        return None
    try:
        with open(meta_path, encoding='utf-8') as f:
            meta = json.load(f)
        return {
            'version': meta.get('previous_version', 'v1'),
            'keeper': meta.get('previous_keeper', ''),
            'updated_at': meta.get('previous_updated_at', ''),
            'file': meta.get('file', ''),
            'created_at': meta.get('created_at', ''),
            'new_version': meta.get('new_version', ''),
        }
    except Exception:
        return None


def detail_payload(name, backup_root, source='local'):
    detail = db.module_detail(name, source)
    if detail:
        detail['rollback'] = rollback_info(backup_root, detail['module']['id'])
    return detail


def _clean_name(value):
    name = str(value or '').strip()
    if not name:
        raise ValueError('模块名称不能为空')
    if len(name) > 80:
        raise ValueError('模块名称不能超过 80 个字')
    if any(ch in name for ch in '\r\n\t/\\') or any(ord(ch) < 32 for ch in name):
        raise ValueError('模块名称包含不支持的字符')
    return name


def rename_module(module_dir, backup_root, template_dir, old_name, new_name, source='local'):
    try:
        new_name = _clean_name(new_name)
    except ValueError as exc:
        return 'invalid', str(exc), None
    with ADMIN_LOCK:
        detail = db.module_detail(old_name, source)
        if not detail:
            return 'not_found', '模块不存在', None
        if new_name == old_name:
            return 'unchanged', '', detail_payload(old_name, backup_root, source)
        module = detail['module']
        load_module_manifest(module_dir, template_dir=template_dir)
        updates = {
            '模块名称': new_name,
            '匹配标题': module.get('match_title') or old_name,
            '更新日期': _today(),
        }
        try:
            _, old_record = patch_manifest_record(module_dir, module['file'], updates)
        except KeyError:
            return 'missing_file', '模块文件不存在，无法修改名称', None
        status = db.rename_module(old_name, new_name, source)
        if status not in ('ok', 'unchanged'):
            patch_manifest_record(module_dir, module['file'], {
                '模块名称': old_record.get('模块名称', old_name),
                '匹配标题': old_record.get('匹配标题') or module.get('match_title') or old_name,
                '更新日期': old_record.get('更新日期') or module.get('updated_at') or '',
            })
            message = '已存在同名模块' if status == 'exists' else '模块不存在'
            return status, message, None
        records = load_module_manifest(module_dir, template_dir=template_dir)
        db.sync_modules(records, source)
        return 'ok', '', detail_payload(new_name, backup_root, source)


def _validated_docx(path, original_name):
    if not str(original_name or '').lower().endswith('.docx'):
        return '仅支持上传 .docx 模块文件'
    if not zipfile.is_zipfile(path):
        return '上传文件不是有效的 .docx 文档'
    try:
        with zipfile.ZipFile(path) as zf:
            if 'word/document.xml' not in zf.namelist():
                return '上传文件缺少正文内容'
        Document(path)
    except Exception:
        return '上传文件无法解析，请确认 Word 文档未损坏'
    return ''


def upload_module_file(module_dir, backup_root, template_dir, name, version, keeper, log,
                       incoming_path, original_name, source='local'):
    version = str(version or '').strip()
    keeper = str(keeper or '').strip()
    log = str(log or '').strip()
    if not version:
        return 'invalid', '请填写版本号', None
    error = _validated_docx(incoming_path, original_name)
    if error:
        return 'invalid', error, None

    with ADMIN_LOCK:
        detail = db.module_detail(name, source)
        if not detail:
            return 'not_found', '模块不存在', None
        module = detail['module']
        if any(v['version'] == version for v in detail['versions']):
            return 'duplicate', f'版本号 {version} 已存在', None
        current = Path(module_dir) / module['file']
        if not current.exists():
            return 'missing_file', '当前模块文件不存在', None
        if not os.access(Path(module_dir), os.W_OK):
            return 'missing_file', '当前模块库目录不可写（网盘未连接或无写入权限）', None
        effective_keeper = keeper or module.get('keeper') or ''
        folder = Path(backup_root) / str(module['id'])
        folder.mkdir(parents=True, exist_ok=True)
        previous = folder / 'previous.docx'
        shutil.copy2(current, previous)
        meta = {
            'module_id': module['id'],
            'module_name': name,
            'file': module['file'],
            'previous_version': module.get('active_version') or 'v1',
            'previous_keeper': module.get('keeper') or '',
            'previous_updated_at': module.get('updated_at') or '',
            'new_version': version,
            'created_at': _now(),
        }
        _write_json(folder / 'meta.json', meta)

        os.chmod(incoming_path, 0o644)
        os.replace(incoming_path, current)
        try:
            load_module_manifest(module_dir, template_dir=template_dir)
            patch_manifest_record(module_dir, module['file'], {
                '更新日期': _today(),
                '维护人': effective_keeper,
            })
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
            status = db.record_module_upload(module['id'], version, effective_keeper, log, module['file'])
            if status != 'ok':
                raise RuntimeError('版本记录写入失败')
        except Exception:
            shutil.copy2(previous, current)
            patch_manifest_record(module_dir, module['file'], {
                '更新日期': module.get('updated_at') or '',
                '维护人': module.get('keeper') or '',
            })
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return 'ok', '', detail_payload(name, backup_root, source)


def rollback_module(module_dir, backup_root, template_dir, name, source='local'):
    with ADMIN_LOCK:
        detail = db.module_detail(name, source)
        if not detail:
            return 'not_found', '模块不存在', None
        module = detail['module']
        folder = Path(backup_root) / str(module['id'])
        meta_path = folder / 'meta.json'
        previous = folder / 'previous.docx'
        if not meta_path.exists() or not previous.exists():
            return 'no_backup', '当前没有可回滚的上一版本', None
        with open(meta_path, encoding='utf-8') as f:
            meta = json.load(f)
        current = Path(module_dir) / module['file']
        if not current.exists():
            return 'missing_file', '当前模块文件不存在', None
        keep_current = folder / 'current-before-rollback.docx'
        shutil.copy2(current, keep_current)
        restore_tmp = incoming_dir(backup_root) / f'{uuid.uuid4().hex}.docx'
        shutil.copy2(previous, restore_tmp)
        os.chmod(restore_tmp, 0o644)
        os.replace(restore_tmp, current)
        try:
            load_module_manifest(module_dir, template_dir=template_dir)
            patch_manifest_record(module_dir, module['file'], {
                '更新日期': meta.get('previous_updated_at') or _today(),
                '维护人': meta.get('previous_keeper') or '',
            })
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
            status = db.record_module_rollback(
                module['id'],
                meta.get('previous_version') or 'v1',
                module.get('active_version') or meta.get('new_version') or '',
                meta.get('previous_keeper') or '',
                meta.get('previous_updated_at') or '',
                module['file'],
            )
            if status != 'ok':
                raise RuntimeError('回滚记录写入失败')
        except Exception:
            shutil.copy2(keep_current, restore_tmp)
            os.replace(restore_tmp, current)
            patch_manifest_record(module_dir, module['file'], {
                '更新日期': module.get('updated_at') or '',
                '维护人': module.get('keeper') or '',
            })
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
            raise
        shutil.rmtree(folder, ignore_errors=True)
        return 'ok', '', detail_payload(name, backup_root, source)


def module_thumbnail(module_dir, thumbnail_root, module):
    source = Path(module_dir) / module['file']
    if not source.exists():
        raise FileNotFoundError(source)
    stat = source.stat()
    root = Path(thumbnail_root)
    root.mkdir(parents=True, exist_ok=True)
    cached = root / f"{module['id']}_{stat.st_mtime_ns}_{stat.st_size}.png"
    with ADMIN_LOCK:
        if cached.exists():
            return cached
        tmp = Path(tempfile.mkdtemp(prefix='thumb-', dir=root))
        try:
            qlmanage = shutil.which('qlmanage') or '/usr/bin/qlmanage'
            subprocess.run(
                [qlmanage, '-t', '-s', '900', '-o', str(tmp), str(source)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
            )
            images = list(tmp.glob('*.png'))
            if not images:
                raise RuntimeError('缩略图生成失败')
            os.replace(images[0], cached)
            for old in root.glob(f"{module['id']}_*.png"):
                if old != cached:
                    try:
                        old.unlink()
                    except OSError:
                        pass
            return cached
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
