"""模块目录扫描与 manifest 自动同步：以文件夹中的 .docx 为模块库源数据。"""
import json
import os
import re
import threading
from datetime import datetime
from difflib import SequenceMatcher

from docx import Document
from docx.oxml.ns import qn

from .core import heading_level, el_text


_scan_lock = threading.RLock()
_metrics_cache = {}
_template_order_cache = {}


def _norm_title(value):
    value = str(value or '').replace('（', '(').replace('）', ')')
    return re.sub(r'\s+', '', value)


def _file_metrics(path):
    stat = os.stat(path)
    cache_key = (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
    cached = _metrics_cache.get(cache_key)
    if cached is not None:
        return cached

    doc = Document(path)
    headings = []
    for para in doc.paragraphs:
        level = heading_level(para)
        text = (para.text or '').strip()
        if level >= 1 and text:
            headings.append((level, text))
    first_h1 = next((text for level, text in headings if level == 1), '')
    h2_titles = [text for level, text in headings if level == 2][:5]
    body = doc.element.body
    metrics = {
        'h1': first_h1 or os.path.splitext(os.path.basename(path))[0],
        'h2': h2_titles,
        'words': len(el_text(body).strip()),
        'images': len(body.findall('.//' + qn('w:drawing'))) + len(body.findall('.//' + qn('w:pict'))),
        'tables': len(doc.tables),
    }
    _metrics_cache[cache_key] = metrics
    return metrics


def _auto_summary(metrics):
    if metrics['h2']:
        return '主要子章节：' + '、'.join(metrics['h2']) + '；由模块库文件夹自动识别'
    return f"模块文件：{metrics['file']}；由模块库文件夹自动识别"


def _template_titles(template_dir):
    if not template_dir or not os.path.isdir(template_dir):
        return []
    candidates = [
        os.path.join(template_dir, f) for f in os.listdir(template_dir)
        if f.lower().endswith('.docx') and not f.startswith(('~$', '.'))
    ]
    if not candidates:
        return []
    path = max(candidates, key=lambda p: (os.stat(p).st_mtime_ns, os.path.basename(p)))
    stat = os.stat(path)
    cache_key = (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
    cached = _template_order_cache.get(cache_key)
    if cached is not None:
        return cached
    doc = Document(path)
    titles = []
    for para in doc.paragraphs:
        text = (para.text or '').strip()
        if text and heading_level(para) >= 1:
            titles.append(text)
    _template_order_cache[cache_key] = titles
    return titles


def _template_rank(record, titles):
    try:
        from .matcher import normalize_title as _canonical_title
    except Exception:
        _canonical_title = _norm_title
    target = _canonical_title(record.get('匹配标题') or record.get('模块名称'))
    best_index, best_score = 9999, 0.0
    for index, title in enumerate(titles):
        normalized = _canonical_title(title)
        score = 1.0 if normalized == target else SequenceMatcher(None, normalized, target).ratio()
        if score > best_score:
            best_index, best_score = index, score
    return best_index if best_score >= 0.78 else 9999


def load_module_manifest(module_dir, template_dir=None):
    """扫描目录并返回与当前 .docx 文件一致的 manifest；有变化时原子写回。"""
    module_dir = os.path.abspath(module_dir)
    manifest_path = os.path.join(module_dir, 'manifest.json')
    with _scan_lock:
        try:
            with open(manifest_path, encoding='utf-8') as f:
                existing = json.load(f)
            if not isinstance(existing, list):
                existing = []
        except Exception:
            existing = []

        if not os.path.isdir(module_dir):
            return existing
        files = sorted(
            f for f in os.listdir(module_dir)
            if f.lower().endswith('.docx') and not f.startswith(('~$', '.'))
            and os.path.isfile(os.path.join(module_dir, f))
        )
        # 目录暂时为空/不可读时不清空已有模块库
        if not files:
            return existing

        actual_files = set(files)
        by_file = {str(item.get('文件')): item for item in existing if item.get('文件')}
        legacy = [item for item in existing if item.get('文件') not in actual_files]
        legacy_by_title = {}
        for item in legacy:
            name = item.get('模块名称')
            if name:
                legacy_by_title[_norm_title(name)] = item

        # 保留原 manifest 顺序，新文件按文件名追加
        ordered_files = []
        seen_files = set()
        for item in existing:
            filename = item.get('文件')
            if filename in actual_files and filename not in seen_files:
                ordered_files.append(filename)
                seen_files.add(filename)
        ordered_files.extend(f for f in files if f not in seen_files)

        result = []
        for filename in ordered_files:
            path = os.path.join(module_dir, filename)
            stat = os.stat(path)
            metrics = _file_metrics(path)
            metrics['file'] = filename
            original = by_file.get(filename)
            if original is not None:
                rec = dict(original)
                rec['层级'] = rec.get('层级') or 'H1'
                rec['字数'] = metrics['words']
                rec['图片'] = metrics['images']
                rec['表格'] = metrics['tables']
                rec['大小KB'] = round(stat.st_size / 1024, 1)
                result.append(rec)
                continue

            parent = legacy_by_title.get(_norm_title(metrics['h1']), {})
            summary = parent.get('概要', '')
            if not summary or summary == '(待提炼)':
                summary = _auto_summary(metrics)
            result.append({
                '模块名称': os.path.splitext(filename)[0],
                '匹配标题': metrics['h1'],
                '层级': 'H1',
                '字数': metrics['words'],
                '图片': metrics['images'],
                '表格': metrics['tables'],
                '文件': filename,
                '大小KB': round(stat.st_size / 1024, 1),
                '分类': parent.get('分类') or '待分类',
                '维护人': parent.get('维护人') or '待指定',
                '更新日期': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d'),
                '概要': summary,
            })

        if template_dir:
            titles = _template_titles(template_dir)
            if titles:
                raw_ranks = [_template_rank(rec, titles) for rec in result]
                ordered = sorted({rank for rank in raw_ranks if rank < 9999})
                rank_map = {rank: index + 1 for index, rank in enumerate(ordered)}
                for rec, rank in zip(result, raw_ranks):
                    rec['排序'] = rank_map.get(rank, 9999)

        if result != existing:
            tmp = manifest_path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            os.replace(tmp, manifest_path)
        return result


def patch_manifest_record(module_dir, filename, updates):
    """原子修改 manifest 中指定文件的记录，返回 (新记录, 旧记录)。"""
    module_dir = os.path.abspath(module_dir)
    manifest_path = os.path.join(module_dir, 'manifest.json')
    with _scan_lock:
        with open(manifest_path, encoding='utf-8') as f:
            records = json.load(f)
        for index, record in enumerate(records):
            if record.get('文件') != filename:
                continue
            old = dict(record)
            updated = dict(record)
            updated.update(updates)
            records[index] = updated
            tmp = manifest_path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
            os.replace(tmp, manifest_path)
            return dict(updated), old
    raise KeyError(filename)


def remove_manifest_record(module_dir, filename):
    """从 manifest 中原子移除指定文件记录，返回被移除的记录；不存在返回 None。"""
    module_dir = os.path.abspath(module_dir)
    manifest_path = os.path.join(module_dir, 'manifest.json')
    with _scan_lock:
        try:
            with open(manifest_path, encoding='utf-8') as f:
                records = json.load(f)
        except Exception:
            return None
        if not isinstance(records, list):
            return None
        removed = None
        remaining = []
        for record in records:
            if removed is None and record.get('文件') == filename:
                removed = dict(record)
            else:
                remaining.append(record)
        if removed is None:
            return None
        tmp = manifest_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(remaining, f, ensure_ascii=False, indent=2)
        os.replace(tmp, manifest_path)
        return removed
