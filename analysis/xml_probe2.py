import zipfile, re
from docx.oxml.ns import qn
base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
path=base+'/技术文件完成版/010-辅助监控平台+包1.docx'
zf=zipfile.ZipFile(path)
# 1) numbering
nxm = zf.read('word/numbering.xml').decode('utf-8','ignore')
# 找 numId=2 对应的 abstractNumId
m = re.search(r'<w:num w:numId="2"[^>]*>\s*<w:abstractNumId w:val="(\d+)"', nxm)
print('numId=2 -> abstractNumId =', m.group(1) if m else '?')
for am in re.finditer(r'<w:abstractNum w:abstractNumId="'+ (m.group(1) if m else '') +r'"([\s\S]*?)</w:abstractNum>', nxm):
    block=am.group(1)
    for lvl in re.finditer(r'<w:lvl w:ilvl="(\d)"([\s\S]*?)</w:lvl>', block):
        numtext = re.search(r'<w:numFmt w:val="([^"]+)"', lvl.group(2))
        txt = re.search(r'<w:lvlText w:val="([^"]+)"', lvl.group(2))
        style = re.search(r'<w:pStyle w:val="([^"]+)"', lvl.group(2))
        print(f'  L{lvl.group(1)}: {numtext.group(1) if numtext else "?"} 编号格式[{txt.group(1) if txt else "?"}] pStyle={style.group(1) if style else "-"}')

# 2) 看看完成版业绩文件某项目下的段落：图片如何排布
from docx import Document
doc=Document(path)
nodes=[]
for child in doc.element.body.iterchildren():
    if child.tag in (qn('w:p'),):
        from docx.text.paragraph import Paragraph
        p=Paragraph(child,doc)
        nodes.append((p.text.strip(), p._p))
    elif child.tag==qn('w:tbl'):
        nodes.append(('<<TABLE>>', child))
print('\n完成版 业绩文件区域片段（前30个段落/表格）:')
started=False; c=0
for text,el in nodes:
    if '业绩文件' in text and text.strip()=='业绩文件': started=True
    if not started: continue
    draw=len(el.findall('.//'+qn('w:drawing')))
    ln = (len(text[:30]) and repr(text[:30])) if not text.startswith('<<') else 'TABLE'
    print(f'  {str(ln):34s} 图{draw}')
    c+=1
    if c>=30: break
