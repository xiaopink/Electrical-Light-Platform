import sys, re
from docx import Document
from docx.oxml.ns import qn

BLANK_PATTERNS = ['待补充','待填写','略','XX','××','XXXX','待按','此处','补充','预留','占位','稍后','TBD','暂无','（由投标人','请填写']

def style_heading_level(style_name):
    m = re.match(r'(?:heading|Heading)\s*(\d)', style_name)
    if m: return int(m.group(1))
    if style_name.startswith('标题'): return 1  # 简化
    return 0

def outline_level(p):
    pPr = p._p.pPr
    if pPr is not None:
        ol = pPr.find(qn('w:outlineLvl'))
        if ol is not None:
            v = ol.get(qn('w:val'))
            if v is not None and v != '9':
                return int(v)+1
    return style_heading_level(p.style.name if p.style else '')

def body_chars(doc):
    """按先后顺序产出 (kind, text) kind: H(标题) / P / TBL"""
    body = doc.element.body
    out=[]
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            from docx.text.paragraph import Paragraph
            p = Paragraph(child, doc)
            lvl = outline_level(p)
            out.append(('H', lvl, p.text.strip()) if lvl else ('P', 0, p.text.strip()))
        elif child.tag == qn('w:tbl'):
            from docx.table import Table
            tb = Table(child, doc)
            rows = len(tb.rows)
            cells = len(tb._cells)
            # 汇总表格文字
            txt = ' | '.join([c.text.strip()[:20] for r in tb.rows[:4] for c in r.cells][:6])
            out.append(('TBL', rows, f'{rows}行x?列 样例:[{txt}]'))
        else:
            out.append(('X', 0, child.tag.split('}')[-1]))
    return out

def build(file):
    doc = Document(file)
    seq = body_chars(doc)
    # 生成大纲 + 每章正文统计
    tree=[]; cur=None; body_char_count=0; body_tbls=0; has_text=False; ph=False
    def flush():
        nonlocal tree, cur, body_char_count, body_tbls, has_text, ph
        if cur is not None:
            tree.append((cur, body_char_count, body_tbls, has_text, ph))
        cur=None; body_char_count=0; body_tbls=0; has_text=False; ph=False
    for kind,lvl,text in seq:
        if kind=='H':
            flush()
            cur=[lvl,text]
        elif kind=='TBL':
            body_tbls+=1; body_char_count+=1
        else:
            body_char_count += len(text)
            if text: has_text=True
            for b in BLANK_PATTERNS:
                if b in text:
                    ph=True; break
    flush()
    return tree

def show(name, file):
    tree = build(file)
    print(f'========== {name} : {file} ==========')
    print(f'共识别到标题节点: {len(tree)}\n')
    for (lvl, text), char, tbls, has_text, ph in tree:
        indent='  '*(lvl-1)
        blank = '' if has_text else '  <--【空白(无正文)】'
        ph_m = '  <--【含占位提示】' if (ph and not has_text) else ''
        if has_text or True:
            extra = f'  正文{char}字 表{tbls}个'
            print(f'{indent}[H{lvl}] {text[:45]}{extra}{blank if not has_text else ""}{ph_m if (not has_text and ph) else ""}')

if __name__=='__main__':
    base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
    import sys
    show('模板', base+'/模板解压/技术模板/010-辅助监控平台+包1.docx')
