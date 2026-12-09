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

def walk(file):
    doc = Document(file)
    path=[]; seq=[]
    for child in doc.element.body.iterchildren():
        if child.tag==qn('w:p'):
            p=Paragraph(child,doc); lvl=heading_level(p)
            if lvl:
                path=path[:lvl-1]+[p.text.strip()]
                seq.append(('H', tuple(path), lvl, p.text.strip()))
            else:
                seq.append(('P', tuple(path), 0, p.text.strip()))
        elif child.tag==qn('w:tbl'):
            tb=Table(child,doc)
            txts=[c.text.replace('\n','') for r in tb.rows for c in r.cells]
            seq.append(('TBL', tuple(path), 0, ' '.join([t for t in txts[:8]])))
    return seq

def summarize(seq):
    # 按标题路径聚合正文（后续内容归入最近的标题）
    agg={}
    order=[]
    cur=None
    for kind,path,lvl,text in seq:
        key='/'.join(path)
        if kind=='H':
            if key not in agg:
                agg[key]=[0,0,txt:=text]; order.append(key)
            cur=key
        else:
            if cur is None:
                cur=key
                if key not in agg:
                    agg[key]=[0,0,'']
                    order.append(key)
            agg[cur][0]+=1  # 段落行数计数(含表格)
            if kind=='P':
                agg[cur][1]+=len(text)
    return agg, order

base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
t = walk(base+'/模板解压/技术模板/010-辅助监控平台+包1.docx')
f = walk(base+'/技术文件完成版/010-辅助监控平台+包1.docx')
ta,to = summarize(t)
fa,fo = summarize(f)
# 输出模板里"空白"（正文0字）的章节，以及完成版里是否填充
print('模板中空白章节  ->  完成版状态:')
blank_missing=0; blank_filled=0
for key in to:
    tch, tchars, ttext = ta[key]
    if tchars<=2 and '表' not in ttext:  # 接近空白
        fch, fchars, ftext = fa.get(key, (0,0,'(完成版无此章节)'))
        filled = '已填充' if fchars>2 else '仍空白/缺失'
        if fchars>2: blank_filled+=1
        else: blank_missing+=1
        print(f'  [{filled}] {key}  模板字{tchars} -> 完成版字{fchars}')
print(f'\n统计: 模板空白章节 {blank_filled+blank_missing} 个, 其中完成版已填充 {blank_filled}, 仍空白/缺失 {blank_missing}')
