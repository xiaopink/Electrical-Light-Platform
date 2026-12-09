"""模块 docx 媒体去重：删除未被正文引用的共享图片，把 ~211MB/份 瘦身为真实大小。
用法: ./.venv/bin/python -m engine.dedup_media [dir]   （默认 模块库_demo）
"""
import os, sys, zipfile
from lxml import etree

def _local(tag):
    return etree.QName(tag).localname

def used_rids(xml_bytes):
    if not xml_bytes:
        return set()
    root = etree.fromstring(xml_bytes)
    used = set()
    for el in root.iter():
        for k, v in el.attrib.items():
            if _local(k) in ('embed', 'link', 'id') and v:
                used.add(v)
    return used

def dedup(docx_path):
    zin = zipfile.ZipFile(docx_path)
    names = set(zin.namelist())
    new_rels = {}          # rels_path -> list of Relationship elements to keep
    remove_media = set()   # 'media/xxx'
    keep_media = set()
    for rp in sorted(names):
        if not (rp.startswith('word/_rels/') and rp.endswith('.rels')):
            continue
        part = rp[len('word/_rels/'):-len('.rels')]      # e.g. document.xml
        part_path = 'word/' + part
        part_data = zin.read(part_path) if part_path in names else None
        used = used_rids(part_data)
        kept = []
        relroot = etree.fromstring(zin.read(rp))
        for rel in relroot:
            target = rel.get('Target') or ''
            if target.startswith('media/'):
                if rel.get('Id') in used:
                    kept.append(rel)
                    keep_media.add(target)
                else:
                    remove_media.add(target)
            else:
                kept.append(rel)
        new_rels[rp] = kept
    # 若某 media 被多个 rels 引用，被移除集合要排除仍被 keep 的
    remove_media = remove_media - keep_media
    before = os.path.getsize(docx_path)
    tmp = docx_path + '.dedup.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_STORED) as zout:
        for n in sorted(names):
            if n.startswith('word/media/') and n[len('word/'):] in remove_media:
                continue
            if n in new_rels:
                root = etree.Element('{http://schemas.openxmlformats.org/package/2006/relationships}Relationships', nsmap={None: 'http://schemas.openxmlformats.org/package/2006/relationships'})
                for rel in new_rels[n]:
                    root.append(rel)
                zout.writestr(n, etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True))
            else:
                data = zin.read(n)
                zout.writestr(n, data)
    zin.close()
    os.replace(tmp, docx_path)
    return before, os.path.getsize(docx_path), len(keep_media), len(remove_media)

if __name__ == '__main__':
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', '模块库_demo')
    total_b = total_a = 0
    for fn in sorted(os.listdir(d)):
        if not fn.endswith('.docx'):
            continue
        p = os.path.join(d, fn)
        b, a, k, r = dedup(p)
        total_b += b; total_a += a
        print(f'{fn[:30]:32s} {b/1e6:8.1f}MB -> {a/1e6:8.1f}MB  (保留图 {k} / 去重 {r})')
    print(f'合计: {total_b/1e6:.1f}MB -> {total_a/1e6:.1f}MB')
