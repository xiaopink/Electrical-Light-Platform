import sys, os, re, zipfile
sys.path.insert(0,'.')
from docx import Document
from docx.oxml.ns import qn
from engine.core import build_section_tree, walk_elements, section_content_stats
base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
files={'模板':base+'/模板解压/技术模板/010-辅助监控平台+包1.docx',
       '成稿':'outputs/成稿_包1.docx',
       '完成版':base+'/技术文件完成版/010-辅助监控平台+包1.docx'}
def analyze(path):
    doc=Document(path)
    r,flat=build_section_tree(walk_elements(doc))
    imgs=len(doc.element.body.findall('.//'+qn('w:drawing')))
    leaves=[n for n in flat if not n['children']]
    empt=sum(1 for n in leaves for _ in [0] if (lambda c,i,t:(c==0 and i==0 and t==0))( *(lambda n: section_content_stats(n))(n) ))
    yj=next((c for c in flat if c['title']=='业绩文件'),None)
    yjchild=len(yj['children']) if yj else 0
    # 媒体完整性
    zf=zipfile.ZipFile(path); members=set(zf.namelist())
    rels=zf.read('word/_rels/document.xml.rels') if 'word/_rels/document.xml.rels' in members else b''
    miss=[t for t in re.findall(r'Target="([^"]+)"',rels.decode('utf-8','ignore')) if not t.startswith('http') and not any(t in m for m in members)]
    return {'段':len(doc.paragraphs),'表':len(doc.tables),'图':imgs,'空叶':empt,'业绩块':yjchild,'缺媒体':len(miss)}
for k,p in files.items():
    print(k, analyze(p))
