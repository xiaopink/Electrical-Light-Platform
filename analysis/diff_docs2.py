from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table
import re

def heading_level(p):
    m = re.match(r'(?:heading|Heading)\s*(\d)', p.style.name if p.style else '')
    if m: return int(m.group(1))
    pPr = p._p.pPr
    if pPr is not None:
        ol = pPr.find(qn('w:outlineLvl'))
        if ol is not None and ol.get(qn('w:val')) not in (None,'9'):
            return int(ol.get(qn('w:val')))+1
    return 0

def count_drawings(p_element):
    return len(p_element.findall('.//'+qn('w:drawing')))

def walk(file):
    doc = Document(file)
    path=[]; seq=[]
    for child in doc.element.body.iterchildren():
        if child.tag==qn('w:p'):
            p=Paragraph(child,doc); lvl=heading_level(p)
            if lvl:
                path=path[:lvl-1]+[p.text.strip()]
                seq.append(('H', tuple(path), lvl, p.text.strip(), count_drawings(p._p)))
            else:
                seq.append(('P', tuple(path), 0, p.text.strip(), count_drawings(p._p)))
        elif child.tag==qn('w:tbl'):
            tb=Table(child,doc)
            dr = len(child.findall('.//'+qn('w:drawing')))
            txts=[c.text.replace('\n','') for r in tb.rows for c in r.cells]
            seq.append(('TBL', tuple(path), 0, ' '.join([t for t in txts[:6]]), dr))
    return seq

def summarize(seq):
    agg={}; order=[]
    cur=None
    for kind,path,lvl,text,dr in seq:
        key='/'.join(path)
        if kind=='H':
            if key not in agg:
                agg[key]=[0,0,0,txt:=text]; order.append(key)
            cur=key
        else:
            if cur is None:
                cur=key
                if key not in agg:
                    agg[key]=[0,0,0,'']; order.append(key)
            agg[cur][0]+=1
            if kind=='P': agg[cur][1]+=len(text)
            agg[cur][2]+=dr
    return agg, order

base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
t = walk(base+'/模板解压/技术模板/010-辅助监控平台+包1.docx')
f = walk(base+'/技术文件完成版/010-辅助监控平台+包1.docx')
ta,to = summarize(t); fa,fo = summarize(f)

print('格式: [状态] 路径 | 模板(字/图/段) -> 完成版(字/图/段)')
nb=nf=part=0
for key in to:
    tchars,timg,tcnt,_ = ta[key]; fchars,fimg,fcnt,_ = fa.get(key,(0,0,0,''))
    if tchars==0 and timg==0 and tcnt<=1:  # 模板空白
        if fchars>0 or fimg>0 or fcnt>1:
            st='已填充'; nf+=1
        else:
            st='仍空白'; nb+=1
        print(f'[{st}] {key} | {tchars}字/{timg}图 -> {fchars}字/{fimg}图')
print(f'\n==> 模板空白共: {nb+nf}, 完成版已填充: {nf}, 仍空白: {nb}')
