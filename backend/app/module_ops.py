"""模块管理操作：手动新增/删除、重命名、上传覆盖、单步回滚和文档首页缩略图。"""
import json
import os
import re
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
from engine.module_catalog import load_module_manifest, patch_manifest_record, remove_manifest_record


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


def _clean_short_text(value, label, max_len):
    text = str(value or '').strip()
    if len(text) > max_len:
        raise ValueError(f'{label}不能超过 {max_len} 个字')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError(f'{label}包含不支持的字符')
    return text


def _clean_summary(value):
    text = str(value or '').replace('\r\n', '\n').replace('\r', '\n').strip()
    if len(text) > 1000:
        raise ValueError('概要不能超过 1000 个字')
    if any((ord(ch) < 32 and ch not in '\n\t') or ord(ch) == 127 for ch in text):
        raise ValueError('概要包含不支持的字符')
    return text


def _clean_filename(original_name):
    name = Path(str(original_name or '').replace('\\', '/')).name.strip()
    if not name.lower().endswith('.docx'):
        raise ValueError('仅支持上传 .docx 模块文件')
    if name.startswith(('~$', '.')):
        raise ValueError('模块文件名不能以 . 或 ~$ 开头')
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name[:-5]).strip(' .')
    if not stem:
        raise ValueError('模块文件名不能为空')
    return f'{stem}.docx'


def add_module(module_dir, backup_root, template_dir, name, category, keeper, summary,
               incoming_path, original_name, source='local'):
    """手动新增模块：上传 .docx 到当前模块库并写入 manifest / SQLite。"""
    try:
        name = _clean_name(name)
        filename = _clean_filename(original_name)
        category = _clean_short_text(category, '分类', 40) or '待分类'
        keeper = _clean_short_text(keeper, '维护人', 40) or '待指定'
        summary = _clean_summary(summary)
    except ValueError as exc:
        return 'invalid', str(exc), None
    error = _validated_docx(incoming_path, original_name)
    if error:
        return 'invalid', error, None

    with ADMIN_LOCK:
        directory = Path(module_dir)
        if not directory.is_dir():
            return 'missing_file', '模块库目录不存在', None
        if not os.access(directory, os.W_OK):
            return 'missing_file', '当前模块库目录不可写（网盘未连接或无写入权限）', None
        manifest_path = directory / 'manifest.json'
        try:
            old_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
        except OSError as exc:
            return 'error', f'无法读取模块清单：{exc}', None

        records = load_module_manifest(module_dir, template_dir=template_dir)
        if any(record.get('模块名称') == name for record in records) or db.module_detail(name, source):
            return 'exists', f'已存在同名模块：{name}', None
        target = directory / filename
        if target.exists():
            return 'exists', f'已存在同名模块文件：{filename}', None

        temp_target = directory / f'.{target.stem}.{uuid.uuid4().hex[:8]}.upload'
        try:
            shutil.copyfile(incoming_path, temp_target)
            os.chmod(temp_target, 0o644)
            os.replace(temp_target, target)
            load_module_manifest(module_dir, template_dir=template_dir)
            updates = {
                '模块名称': name,
                '分类': category,
                '维护人': keeper,
                '更新日期': _today(),
            }
            if summary:
                updates['概要'] = summary
            patch_manifest_record(module_dir, filename, updates)
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
            db.mark_module_created(name, source, keeper, filename)
        except Exception as exc:
            if temp_target.exists():
                try:
                    temp_target.unlink()
                except OSError:
                    pass
            if target.exists():
                try:
                    target.unlink()
                except OSError:
                    pass
            try:
                if old_manifest is None:
                    manifest_path.unlink(missing_ok=True)
                else:
                    manifest_path.write_bytes(old_manifest)
                restored = load_module_manifest(module_dir, template_dir=template_dir)
                if restored:
                    db.sync_modules(restored, source)
                db.delete_module(name, source)
            except Exception:
                pass
            return 'error', f'新增模块失败：{exc}', None
        return 'ok', '', detail_payload(name, backup_root, source)


def update_module_meta(module_dir, backup_root, template_dir, name, updates, source='local'):
    """修改模块分类、维护人、概要和匹配标题，同步 manifest 与 SQLite。"""
    cleaned = {}
    try:
        if 'category' in updates:
            cleaned['category'] = _clean_short_text(updates.get('category'), '分类', 40) or '待分类'
        if 'keeper' in updates:
            cleaned['keeper'] = _clean_short_text(updates.get('keeper'), '维护人', 40) or '待指定'
        if 'summary' in updates:
            cleaned['summary'] = _clean_summary(updates.get('summary'))
        if 'match_title' in updates:
            cleaned['match_title'] = _clean_short_text(updates.get('match_title'), '匹配标题', 120)
    except ValueError as exc:
        return 'invalid', str(exc), None

    manifest_map = {
        'category': '分类', 'keeper': '维护人', 'summary': '概要', 'match_title': '匹配标题',
    }
    with ADMIN_LOCK:
        detail = db.module_detail(name, source)
        if not detail:
            return 'not_found', '模块不存在', None
        module = detail['module']
        manifest_updates = {}
        for field, manifest_key in manifest_map.items():
            if field not in cleaned:
                continue
            if cleaned[field] != str(module.get(field) or ''):
                manifest_updates[manifest_key] = cleaned[field]
        if not manifest_updates:
            return 'unchanged', '', detail_payload(name, backup_root, source)
        manifest_updates['更新日期'] = _today()
        try:
            _, old_record = patch_manifest_record(module_dir, module['file'], manifest_updates)
        except KeyError:
            return 'missing_file', '模块文件不存在，无法修改信息', None
        try:
            status = db.update_module_meta(name, source, {k: cleaned[k] for k in cleaned if k in manifest_map})
            if status == 'not_found':
                raise RuntimeError('模块记录不存在')
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
        except Exception as exc:
            revert = {k: old_record.get(k, '') for k in manifest_updates if k != '更新日期'}
            revert['更新日期'] = old_record.get('更新日期', '')
            try:
                patch_manifest_record(module_dir, module['file'], revert)
                records = load_module_manifest(module_dir, template_dir=template_dir)
                db.sync_modules(records, source)
            except Exception:
                pass
            return 'error', f'保存模块信息失败：{exc}', None
        return 'ok', '', detail_payload(name, backup_root, source)


def transfer_modules(module_dir, backup_root, template_dir, module_names, target_keeper, source='local', operator_name='超级管理员'):
    """批量转交模块归属（维护人），原子同步 manifest 与 SQLite 并记录变更日志。"""
    try:
        target = _clean_short_text(target_keeper, '目标维护人', 40)
        if not target:
            raise ValueError('请选择目标维护人')
    except ValueError as exc:
        return 'invalid', str(exc), None
    names = list(dict.fromkeys(str(n or '').strip() for n in (module_names or []) if str(n or '').strip()))
    if not names:
        return 'invalid', '请至少选择一个需要转交的模块', None

    with ADMIN_LOCK:
        directory = Path(module_dir)
        manifest_path = directory / 'manifest.json'
        if not directory.is_dir():
            return 'missing_file', '模块库目录不存在', None
        if not os.access(directory, os.W_OK):
            return 'missing_file', '当前模块库目录不可写（网盘未连接或无写入权限）', None
        try:
            old_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
        except OSError as exc:
            return 'error', f'无法读取模块清单：{exc}', None

        load_module_manifest(module_dir, template_dir=template_dir)
        all_rows = {row['name']: row for row in db.all_modules(source)}
        missing = [n for n in names if n not in all_rows]
        if missing:
            return 'not_found', f"模块不存在：{'、'.join(missing[:5])}", None

        transferred = []
        try:
            for name in names:
                row = all_rows[name]
                old_keeper = str(row.get('keeper') or '')
                if old_keeper == target:
                    continue
                patch_manifest_record(module_dir, row['file'], {
                    '维护人': target,
                    '更新日期': _today(),
                })
                db.update_module_meta(name, source, {'keeper': target})
                transferred.append({'name': name, 'from': old_keeper, 'to': target})
            records = load_module_manifest(module_dir, template_dir=template_dir)
            db.sync_modules(records, source)
        except Exception as exc:
            try:
                if old_manifest is not None:
                    manifest_path.write_bytes(old_manifest)
                restored = load_module_manifest(module_dir, template_dir=template_dir)
                if restored:
                    db.sync_modules(restored, source)
            except Exception:
                pass
            return 'error', f'转交模块失败：{exc}', None
        return 'ok', '', {'transferred': transferred, 'count': len(transferred), 'target_keeper': target, 'operator': operator_name}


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


def delete_module(module_dir, backup_root, template_dir, thumbnail_root, name, source='local'):
    """删除模块：归档文件到备份目录，并移除目录文件、manifest 记录与 SQLite 数据。"""
    with ADMIN_LOCK:
        detail = db.module_detail(name, source)
        if not detail:
            return 'not_found', '模块不存在', None
        module = detail['module']
        filename = str(module.get('file') or '')
        if not filename:
            return 'missing_file', '模块缺少文件记录，无法删除', None
        directory = Path(module_dir)
        target = directory / filename
        manifest_path = directory / 'manifest.json'
        if not target.exists():
            return 'missing_file', '模块文件不存在，请刷新后重试', None
        if not os.access(directory, os.W_OK):
            return 'missing_file', '当前模块库目录不可写（网盘未连接或无写入权限）', None
        try:
            old_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
        except OSError as exc:
            return 'error', f'无法读取模块清单：{exc}', None

        deleted_dir = Path(backup_root) / 'deleted'
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        archive = deleted_dir / f"{module['id']}_{stamp}_{filename}"
        if archive.exists():
            archive = deleted_dir / f"{module['id']}_{stamp}_{uuid.uuid4().hex[:4]}_{filename}"
        try:
            deleted_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, archive)
            _write_json(archive.with_suffix('.meta.json'), {
                'module': module,
                'versions': detail['versions'],
                'logs': detail['logs'],
                'deleted_at': _now(),
            })
            os.unlink(target)
            remove_manifest_record(module_dir, filename)
            removed = db.delete_module(name, source)
            if not removed:
                raise RuntimeError('模块记录删除失败')
        except Exception as exc:
            try:
                if not target.exists() and archive.exists():
                    shutil.copy2(archive, target)
                if old_manifest is None:
                    manifest_path.unlink(missing_ok=True)
                else:
                    manifest_path.write_bytes(old_manifest)
                restored = load_module_manifest(module_dir, template_dir=template_dir)
                if restored:
                    db.sync_modules(restored, source)
            except Exception:
                pass
            return 'error', f'删除模块失败：{exc}', None

        if thumbnail_root:
            for old in Path(thumbnail_root).glob(f"{module['id']}_*.png"):
                try:
                    old.unlink()
                except OSError:
                    pass
        return 'ok', '', {
            'id': module['id'], 'name': name, 'file': filename, 'archived': str(archive),
        }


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
            qlmanage = shutil.which('qlmanage')
            if not qlmanage:
                raise RuntimeError('当前系统未提供 Quick Look（仅支持 macOS 缩略图）')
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
