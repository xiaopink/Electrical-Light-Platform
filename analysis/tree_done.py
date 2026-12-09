import sys
from docx import Document
from docx.oxml.ns import qn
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
doc=Document('/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本/技术文件完成版/010-辅助监控平台+包1.docx')
print('=== 完成版 包1 大纲(前200个标题) ===')
n=0
for child in doc.element.body.iterchildren():
    if child.tag==qn('w:p'):
        from docx.text.paragraph import Paragraph
        p=Paragraph(child,doc)
        lvl=heading_level(p)
        if lvl:
            n+=1
            print('  '*(lvl-1)+f'[H{lvl}] {p.text.strip()[:50]}')
            if n>=200: break
