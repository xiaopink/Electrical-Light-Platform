import sys
from docx import Document
from docx.oxml.ns import qn

def heading_level(p):
    # 依据 outline level 或直接样式名判断
    style = (p.style.name if p.style else '')
    st = style.lower()
    for i,lvl in [('heading 1','H1'),('heading 2','H2'),('heading 3','H3'),('heading 4','H4'),('heading 5','H5'),('heading 6','H6'),('heading 7','H7'),('heading 8','H8'),('heading 9','H9')]:
        if st.startswith(i):
            return lvl
    if '标题' in style and len(style)<=8:
        try:
            return 'H'+style.split(' ')[-1]
        except: pass
    # outlineLvl
    pPr = p._p.pPr
    if pPr is not None:
        ol = pPr.find(qn('w:outlineLvl'))
        if ol is not None and ol.get(qn('w:val')) not in (None,'9'):
            return 'OL'+str(int(ol.get(qn('w:val')))+1)
    return None

def is_empty_or_placeholder(p):
    t = p.text.strip()
    if not t:
        return True
    ph = ['待补充','待填写','略','XX','××','XXXX','此处','空','占位','补充','填写']
    return len(t) < 4

def dump(path, maxpar=60):
    doc = Document(path)
    print(f'===== {path} =====')
    print(f'段落总数: {len(doc.paragraphs)}, 表格总数: {len(doc.tables)}')
    body = doc.element.body
    # 统计 body 顺序元素
    from collections import Counter
    c = Counter(body.iterchildren())
    print('body直接子元素统计:', dict(c))
    print('--- 前{}个段落结构 ---'.format(min(maxpar,len(doc.paragraphs))))
    for i,p in enumerate(doc.paragraphs[:maxpar]):
        lvl = heading_level(p)
        t = p.text.strip().replace('\n','/')
        empt = is_empty_or_placeholder(p)
        mark = ' [空/短]' if empt and lvl is None else ''
        if t or lvl:
            printed = t[:60] if t else '(空)'
            print(f'{i:5d} | {str(lvl or "P"):4s} | {str(p.style.name)[:24]:24s} | {printed}{mark}')

if __name__=='__main__':
    base = '/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
    import os
    for f in [os.path.join(base,'模板解压/技术模板/010-辅助监控平台+包1.docx'),
              os.path.join(base,'技术文件完成版/010-辅助监控平台+包1.docx')]:
        dump(f)
