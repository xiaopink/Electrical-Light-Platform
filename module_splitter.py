#!/usr/bin/env python3
"""从完成版技术文件拆分模块 -> 种子模块库(docx + manifest)"""
import zipfile, os, re, json, shutil
from docx.oxml.ns import qn

W = qn
R_NS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
A = '{http://schemas.openxmlformats.org/package/2006/relationships}'

def doc_body_children(docx_path):
    from docx import Document
    from docx.text.paragraph import Paragraph
    doc = Document(docx_path)
    items=[]  # (type, lvl, text, element_index_in_body)
    n=0
    for child in doc.element.body.iterchildren():
        if child.tag==W('w:p'):
            p=Paragraph(child,doc)
            lvl=0
            m=re.match(r'(?:heading|Heading)\s*(\d)', (p.style.name or ''))
            if m: lvl=int(m.group(1))
            else:
                pPr=p._p.pPr
                if pPr is not None:
                    ol=pPr.find(qn('w:outlineLvl'))
                    if ol is not None and ol.get(qn('w:val')) not in (None,'9'):
                        lvl=int(ol.get(qn('w:val')))+1
            items.append(('p',lvl,p.text.strip(),n,child))
        elif child.tag==W('w:tbl'):
            items.append(('tbl',0,'',n,child))
        else:
            items.append(('x',0,'',n,child))
        n+=1
    return doc, items

def collect_rids(elements):
    rids=set()
    for el in elements:
        for e in el.iter():
            for k,v in e.attrib.items():
                if k.startswith(R_NS):
                    # r:embed / r:id / r:link / r:dm
                    rids.add(v)
    return rids

def build_module_pkg(src_path, body_elements, out_path, keep_parts_prefix=('word/','[Content_Types].xml')):
    """从 src docx 抽取指定 body 子元素到一个新 docx：保留原生 styles/numbering/媒体，仅保留被引用的 rel 与媒体。"""
    with zipfile.ZipFile(src_path) as zf:
        all_parts = {n for n in zf.namelist() if not n.endswith('/')}
        # 内容
        docxml = zf.read('word/document.xml')
        tree = __import__('lxml.etree', fromlist=['etree'])
        root = tree.fromstring(docxml)
        body = root.find(W('w:body'))
        # 收集请保留的rid
        rids = collect_rids(body_elements)
        # 读 rels
        rels_path='word/_rels/document.xml.rels'
        relsroot = tree.fromstring(zf.read(rels_path))
        kept_rels=[]; kept_targets=[]
        for rel in relsroot:
            rid=rel.get('Id')
            target=rel.get('Target')
            if rid in rids or rel.get('Type','').endswith('/officeDocument') or target in ('styles.xml','settings.xml','fontTable.xml','theme/theme1.xml','numbering.xml','webSettings.xml','stylesWithEffects.xml'):
                kept_rels.append(rel)
                kept_targets.append(target.lstrip('/'))
        # 重建 body：清空现有，放入分块元素 + 保留最后 sectPr
        sectPr = body.find(W('w:sectPr'))
        new_body = tree.Element(W('w:body'))
        for el in body_elements:
            new_body.append(el)
        if sectPr is not None:
            new_body.append(sectPr)
        root.replace(body, new_body)
        new_docxml = tree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
        # 新 rels xml
        new_rels = tree.tostring(relsroot, xml_declaration=True, encoding='UTF-8', standalone=True)
        # 写新包
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with zipfile.ZipFile(out_path,'w',zipfile.ZIP_DEFLATED) as out:
            for n in all_parts:
                if n=='word/document.xml':
                    out.writestr('word/document.xml', new_docxml); continue
                if n==rels_path:
                    out.writestr(rels_path, new_rels); continue
                # 只拷贝被引用的 media
                if n.startswith('word/media/'):
                    keep=False
                    for t in kept_targets:
                        if n.replace('word/','')==t or f'word/media/{os.path.basename(t)}'==n or n.endswith(t):
                            keep=True; break
                    if not keep: continue
                data = zf.read(n)
                out.writestr(n, data)

def stats_of_elements(doc, elements):
    from docx.text.paragraph import Paragraph
    from docx.table import Table
    chars=imgs=0; nptbl=0
    for el in elements:
        if el.tag==W('w:p'):
            chars+=len(''.join(t.text or '' for t in el.iter(qn('w:t'))))
        imgs += len(el.findall('.//'+W('w:drawing')))
        if el.tag==W('w:tbl'): nptbl+=1
    size = elements[0] if False else 0
    return chars, imgs, nptbl

def main():
    src = '/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本/技术文件完成版/010-辅助监控平台+包1.docx'
    outdir='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/平台开发/模块库_demo'
    doc, items = doc_body_children(src)
    # 以 H1 为分类/模块边界，生成章节模块
    groups=[]; cur=None
    for it in items:
        if it[0]=='p' and it[1]==1:
            if cur: groups.append(cur)
            cur={'H1':it[0], 'title':it[2], 'els':[it[4]]}
        elif cur:
            cur['els'].append(it[4])
    if cur: groups.append(cur)
    manifest=[]
    for g in groups:
        if not g['els']: continue
        chars, imgs, nptbl = stats_of_elements(doc, g['els'])
        if chars==0 and imgs==0 and nptbl==0:
            continue  # 跳过完全空白章节（不作为种子模块）
        safe = re.sub(r'[\\/:*?"<>|]','_', g['title'])[:40]
        out=f"{outdir}/{g['title'][:20]}.docx"
        build_module_pkg(src, g['els'], out)
        manifest.append({'模块名称':g['title'],'层级':'H1','字数':chars,'图片':imgs,'表格':nptbl,'文件':os.path.basename(out),'大小KB':round(os.path.getsize(out)/1024,1),'分类':g['title'],'维护人':'(待指派)','更新日期':'2026-11-27','概要':'(待提炼)'})
        print(f"生成模块: {g['title'][:30]:32s} 字数{chars} 图{imgs} 表{nptbl} -> {os.path.basename(out)}")
    with open(outdir+'/manifest.json','w',encoding='utf-8') as f:
        json.dump(manifest,f,ensure_ascii=False,indent=2)
    print(f"\n模块总数: {len(manifest)} -> {outdir}")

if __name__=='__main__':
    main()
