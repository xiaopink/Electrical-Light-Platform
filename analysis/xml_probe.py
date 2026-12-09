from docx import Document
from docx.oxml.ns import qn
from lxml import etree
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
def show_heading_xml(path, match, limit=3):
    doc=Document(path)
    print(f'\n=== {path.split("/")[-1]} 查找标题包含「{match}」===')
    c=0
    for child in doc.element.body.iterchildren():
        if child.tag==qn('w:p'):
            p=type('P',(),{})() if False else __import__('docx.text.paragraph',fromlist=['Paragraph']).Paragraph(child,doc)
            lvl=heading_level(p)
            if lvl and match in p.text:
                print(f'[H{lvl}] {p.text.strip()[:40]}')
                pPr=p._p.pPr
                if pPr is not None:
                    numpr=pPr.find(qn('w:numPr'))
                    style=p.style.name if p.style else '?'
                    print('   样式:', style, '| numPr:', '有(numId='+numpr.find(qn('w:numId')).get(qn('w:val'))+')' if numpr is not None and numpr.find(qn('w:numId')) is not None else '无', '| ilvl:', numpr.find(qn('w:ilvl')).get(qn('w:val')) if numpr is not None and numpr.find(qn('w:ilvl')) is not None else '-')
                c+=1
                if c>=limit: break
base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
show_heading_xml(base+'/模板解压/技术模板/010-辅助监控平台+包1.docx','业绩文件')
show_heading_xml(base+'/模板解压/技术模板/010-辅助监控平台+包1.docx','售后服务方案')
show_heading_xml(base+'/技术文件完成版/010-辅助监控平台+包1.docx','乌鲁木齐')
