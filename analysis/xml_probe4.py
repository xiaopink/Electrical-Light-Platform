from docx.oxml.ns import qn
from docx import Document
dn='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本/技术文件完成版/010-辅助监控平台+包1.docx'
W=qn
doc=Document(dn)
inline=anchor=0; embeds=[]
for child in doc.element.body.iterchildren():
    if child.tag==W('w:p'):
        il=child.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline')
        an=child.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}anchor')
        blips=child.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip')
        for b in blips:
            embeds.append(b.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed'))
        inline+=len(il); anchor+=len(an)
print('完成版: inline图片',inline,'anchored图片',anchor)
print('r:embed 样例:', embeds[:3])
# 检查 rels 里 embed 指向 media 还是 link
import zipfile
zf=zipfile.ZipFile(dn)
rels=zf.read('word/_rels/document.xml.rels').decode('utf-8','ignore')
if embeds:
    rid=embeds[0]
    import re
    m=re.search(r'Id="'+rid+r'"[^>]*Target="([^"]+)"', rels)
    print('首个图片 Target:', m.group(1) if m else '?')
print('media 文件数:', len([n for n in zf.namelist() if n.startswith('word/media/')]))
