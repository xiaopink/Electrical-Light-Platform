#!/usr/bin/env python3
"""模块抽取 v2：一次性载入源包 + 正确剪枝 rels，仅保留被引用媒体。"""
import zipfile, os, re, json, shutil
from docx.oxml.ns import qn
from lxml import etree
W=qn
R_NS='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'

def load_pkg(path):
    zf=zipfile.ZipFile(path)
    parts={n:zf.read(n) for n in zf.namelist() if not n.endswith('/')}
    import io
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as oz:
        for n,d in parts.items(): oz.writestr(n,d)
    buf.seek(0)
    return zf, parts, buf

def doc_body_items(parts, buf):
    from docx import Document
    doc=Document(buf)
    items=[]
    for child in doc.element.body.iterchildren():
        if child.tag==W('w:p'):
            from docx.text.paragraph import Paragraph
            p=Paragraph(child,doc)
            lvl=0
            m=re.match(r'(?:heading|Heading)\s*(\d)',(p.style.name or ''))
            if m: lvl=int(m.group(1))
            else:
                pPr=p._p.pPr
                if pPr is not None:
                    ol=pPr.find(W('w:outlineLvl'))
                    if ol is not None and ol.get(W('w:val')) not in (None,'9'):
                        lvl=int(ol.get(W('w:val')))+1
            items.append((lvl,p.text.strip(),child))
        elif child.tag==W('w:tbl'):
            items.append((0,'',child))
        else:
            items.append((-1,'',child))
    return doc, items

def build_module(src_parts, body_elements, out_path):
    root=etree.fromstring(src_parts['word/document.xml'])
    body=root.find(W('w:body'))
    rids=set()
    for el in body_elements:
        for e in el.iter():
            for k,v in e.attrib.items():
                if k.startswith(R_NS):
                    rids.add(v)
    rels_path='word/_rels/document.xml.rels'
    relsroot=etree.fromstring(src_parts[rels_path])
    special=('/officeDocument','settings.xml','fontTable.xml','theme/theme1.xml','numbering.xml','webSettings.xml','stylesWithEffects.xml','core-properties')
    kept_targets=set()
    for rel in list(relsroot):
        rid=rel.get('Id'); target=rel.get('Target',''); rtype=rel.get('Type','')
        if rid in rids or any(s in rtype for s in special):
            kept_targets.add(target.lstrip('/'))
        else:
            relsroot.remove(rel)
    new_body=etree.Element(W('w:body'))
    for el in body_elements:
        new_body.append(el)
    sect=body.find(W('w:sectPr'))
    if sect is not None: new_body.append(sect)
    root.replace(body,new_body)
    docxml=etree.tostring(root,xml_declaration=True,encoding='UTF-8',standalone=True)
    newrels=etree.tostring(relsroot,xml_declaration=True,encoding='UTF-8',standalone=True)
    os.makedirs(os.path.dirname(out_path),exist_ok=True)
    with zipfile.ZipFile(out_path,'w',zipfile.ZIP_DEFLATED) as out:
        for n,data in src_parts.items():
            if n=='word/document.xml': out.writestr('word/document.xml',docxml); continue
            if n==rels_path: out.writestr(rels_path,newrels); continue
            if n.startswith('word/media/'):
                if not any(n.endswith(t) or n.lstrip('word/')==t for t in kept_targets):
                    continue
            out.writestr(n,data)
    return docxml, kept_targets

def stats(doc, els):
    chars=0; imgs=0; tbls=0
    for el in els:
        if el.tag==W('w:p'):
            chars+=len(''.join((t.text or '') for t in el.iter(W('w:t'))))
        imgs+=len(el.findall('.//'+W('w:drawing')))
        if el.tag==W('w:tbl'): tbls+=1
    return chars,imgs,tbls

def main():
    src='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本/技术文件完成版/010-辅助监控平台+包1.docx'
    outdir='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/平台开发/模块库_demo'
    zf,parts,buf=load_pkg(src)
    doc,items=doc_body_items(parts,buf)
    groups=[]; cur=None
    for lvl,text,el in items:
        if lvl==1:
            if cur: groups.append(cur)
            cur={'title':text,'els':[el]}
        elif cur is not None:
            cur['els'].append(el)
    if cur: groups.append(cur)
    manifest=[]
    import time
    t0=time.time()
    for g in groups:
        if not g['els']: continue
        chars,imgs,tbls=stats(doc,g['els'])
        if chars==0 and imgs==0 and tbls==0: continue
        safe=re.sub(r'[\\/:*?"<>|]','_',g['title'])[:40]
        out=f"{outdir}/{g['title'][:20]}.docx"
        build_module(parts,g['els'],out)
        manifest.append({'模块名称':g['title'],'层级':'H1','字数':chars,'图片':imgs,'表格':tbls,'文件':os.path.basename(out),'大小KB':round(os.path.getsize(out)/1024,1),'分类':g['title'],'维护人':'(待指派)','更新日期':'2026-11-27','概要':'(待提炼)'})
        print(f"生成: {g['title'][:26]:28s} 字{chars} 图{imgs} 表{tbls}  {round(time.time()-t0,1)}s")
    with open(outdir+'/manifest.json','w',encoding='utf-8') as f:
        json.dump(manifest,f,ensure_ascii=False,indent=2)
    print('完成，模块数:',len(manifest))

if __name__=='__main__': main()
