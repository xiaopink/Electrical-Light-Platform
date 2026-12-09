from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table
import re
def heading_level(p):
    m = re.match(r'(?:heading|Heading)\s*(\d)', p.style.name if p.style else '')
    if m: return int(m.group(1))
    pPr=p._p.pPr
    if pPr is not None:
        ol=pPr.find(qn('w:outlineLvl'))
        if ol is not None and ol.get(qn('w:val')) not in (None,'9'):
            return int(ol.get(qn('w:val')))+1
    return 0
def analyze(file):
    doc=Document(file)
    h1count={}; h2_yj=[]; curh1=None; curh2=None; curimg=0; curchar=0
    for child in doc.element.body.iterchildren():
        if child.tag==qn('w:p'):
            p=Paragraph(child,doc); lvl=heading_level(p)
            imgs=len(p._p.findall('.//'+qn('w:drawing')))
            if lvl==1:
                if curh1: h1count[curh1]=[h1count.get(curh1,[0,0])[0], h1count.get(curh1,[0,0])[1]+0]
                curh1=p.text.strip(); curh2=None
                h1count.setdefault(curh1,[0,0])
                h1count[curh1][0]+=1
            elif lvl==2:
                if curh1 and curh1=='业绩文件':
                    h2_yj.append((p.text.strip(), imgs))
                curh2=p.text.strip()
            else:
                if curh1 and curh1=='业绩文件' and curh2:
                    pass
            if imgs:
                if curh1: h1count[curh1][1]+=imgs
        elif child.tag==qn('w:tbl'):
            imgs=len(child.findall('.//'+qn('w:drawing')))
            if curh1: h1count.setdefault(curh1,[0,0]); h1count[curh1][1]+=imgs
    return h1count, h2_yj
base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
for tag,f in [('模板',base+'/模板解压/技术模板/010-辅助监控平台+包1.docx'),('完成版',base+'/技术文件完成版/010-辅助监控平台+包1.docx')]:
    h1, yj = analyze(f)
    print(f'===== {tag} =====')
    print('H1章节个数/图片数:')
    for k,v in h1.items():
        print(f'   {k[:30]:32s} H1出现{v[0]}  图片{v[1]}')
    print(f'业绩文件下H2条目数: {len(yj)}')
