from docx import Document
from docx.oxml.ns import qn
import os, zipfile
def stats(path):
    doc = Document(path)
    d = doc.element.body
    paras = doc.paragraphs
    tbls = len(doc.tables)
    drawings = len(d.findall('.//'+qn('w:drawing')))
    pics = len(d.findall('.//'+qn('w:blip')))
    texts = sum(len(p.text) for p in paras)
    # 段前/正文图片近似：统计 inline/shape
    return dict(文件=os.path.basename(path), 大小MB=round(os.path.getsize(path)/1024/1024,1), 段落=len(paras), 表格=tbls, drawing_元素=drawings, 图片blip=pics, 总字符=texts)
base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
for f in [
    base+'/模板解压/技术模板/010-辅助监控平台+包1.docx',
    base+'/模板解压/技术模板/010-辅助监控平台+包2.docx',
    base+'/技术文件完成版/010-辅助监控平台+包1.docx',
    base+'/技术文件完成版/010-辅助监控平台+包2.docx',
]:
    print(stats(f))
