import zipfile, re
from docx.oxml.ns import qn
base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
tpl=base+'/模板解压/技术模板/010-辅助监控平台+包1.docx'
dn=base+'/技术文件完成版/010-辅助监控平台+包1.docx'
from docx import Document
from docx.text.paragraph import Paragraph
# 1) 模板：认证证书/ISO9001 之后的空白叶节点长什么样
doc=Document(tpl)
print('=== 模板 认证证书/ISO9001 区域片段(找标题行后5个body子元素) ===')
started=False; c=0
for child in doc.element.body.iterchildren():
    tag=child.tag.split('}')[-1]
    if child.tag==qn('w:p'):
        p=Paragraph(child,doc)
        if p.text.strip()=='ISO9001质量管理体系认证证书': started=True
    if not started: continue
    if tag=='w:p':
        p=Paragraph(child,doc)
        marks=child.findall('.//'+qn('w:drawing'))
        sdt='sdt' in child.tag
        print(f'  P: text={p.text.strip()[:20]!r} 图{len(marks)} sdt={sdt} style={p.style.name if p.style else "?"}')
    else:
        print(f'  {tag}  子元素:{[x.tag.split("}")[-1] for x in child][:6]}')
    c+=1
    if c>=8: break
# 2) 完成版 图片 run 的嵌入方式
dn_zip=zipfile.ZipFile(dn)
import lxml.etree as ET
doc2=Document(dn)
# 找第一个含 drawing 的段落
for child in doc2.element.body.iterchildren():
    if child.tag==qn('w:p'):
        ds=child.findall('.//qn("wp:inline")'.replace('qn("','{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'))
        inline=child.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline')
        anchor=child.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}anchor')
        if inline or anchor:
            blip=child.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip')
            embeds=[b.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed') for b in blip]
            print('完成版首个图片段落: inline',len(inline),'anchor',len(anchor),'r:embed',embeds[:4])
            break
# 3) sectPr / 页面设置确认一次
sect = doc2.element.body.find(qn('w:sectPr'))
if sect is not None:
    pg=sect.find(qn('w:pgSz'))
    print('页面:', pg.get(qn('w:w')), 'x', pg.get(qn('w:h')) if pg is not None else '?', '字符单位A4=>11906x16838')
