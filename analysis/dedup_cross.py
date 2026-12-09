"""跨模块媒体去重分析：把所有模块 docx 内的 word/media/* 按内容哈希分组，
统计相同图片在多个模块间重复出现的情况，量化"若存储一份"可节省空间；
同时按当前实际文件大小更新 manifest.json 的 大小KB。
用法: ./.venv/bin/python analysis/dedup_cross.py [模块目录]
"""
import os, sys, json, hashlib, zipfile
from collections import defaultdict

def media_items(docx_path):
    """yield (media_path, bytes) for each media in docx"""
    with zipfile.ZipFile(docx_path) as z:
        for n in z.namelist():
            if n.startswith('word/media/'):
                yield n, z.read(n)

def main():
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', '模块库_demo')
    manifest_path = os.path.join(d, 'manifest.json')
    by_hash = defaultdict(list)   # md5 -> [(module, media_path, size)]
    per_file = {}
    total_uniq = 0
    total_cells = 0
    for fn in sorted(os.listdir(d)):
        if not fn.endswith('.docx'):
            continue
        p = os.path.join(d, fn)
        cells = []
        for media, data in media_items(p):
            h = hashlib.md5(data).hexdigest()
            by_hash[h].append((fn, media, len(data)))
            cells.append(h)
            total_cells += 1
        per_file[fn] = cells
    # 统计
    dup_hashes = {h: v for h, v in by_hash.items() if len(v) > 1}
    mod_files = len(by_hash)
    mod_total = total_cells
    saved = sum(v[0][2] * (len(v) - 1) for v in dup_hashes.values())
    print(f'媒体单元总数(去重前按文件计): {mod_total}  唯一内容数: {mod_files}  可省: {saved/1e6:.1f}MB')
    print(f'跨模块重复的图片内容组: {len(dup_hashes)}')
    # 跨模块(top 15, 出现在 >=2 个模块)
    cross = [(h, v) for h, v in dup_hashes.items() if len(set(x[0] for x in v)) >= 2]
    cross.sort(key=lambda kv: -sum(x[2]*(len(kv[1])-1) for x in kv[1]))
    print(f'其中跨模块重复(同图出现在≥2个模块): {len(cross)} 组 / 可省 {sum(x[1][0][2]*(len(x[1])-1) for x in cross)/1e6:.1f}MB')
    print()
    print('跨模块重复 top15:')
    for h, v in cross[:15]:
        mods = sorted(set(x[0] for x in v))
        n = len(v); sz = v[0][2]
        print(f'  md5={h[:12]}  x{n}  {sz//1024}KB  {mods[0][:12]}… +{len(mods)-1} 模块')
    report = {
        '媒体单元总数': mod_total, '唯一内容数': mod_files,
        '可节省(存储一份)MB': round(saved/1e6, 1),
        '跨模块重复组': len(cross),
        '跨模块可节省MB': round(sum(x[1][0][2]*(len(x[1])-1) for x in cross)/1e6, 1),
        '模块内重复组(仅同模块内)': len(dup_hashes) - len(cross),
    }
    # 更新 manifest 大小KB
    if os.path.exists(manifest_path):
        man = json.load(open(manifest_path, encoding='utf-8'))
        changed = 0
        for m in man:
            f = os.path.join(d, m['文件'])
            if os.path.exists(f):
                kb = round(os.path.getsize(f)/1024, 1)
                if m.get('大小KB') != kb:
                    m['大小KB'] = kb; changed += 1
        json.dump(man, open(manifest_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        real_kb = sum(os.path.getsize(os.path.join(d, m['文件'])) for m in man if os.path.exists(os.path.join(d, m['文件'])))
    print(f'\nmanifest.json 已按实际大小更新 {changed} 条 (模块目录当前共 {real_kb/1024/1024:.1f} MB)')
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'outputs', '媒体去重分析.json')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(report, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('报告: ', out)

if __name__ == '__main__':
    main()
