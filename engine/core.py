"""核心：标题层级、文档章节树、空白/占位判定。"""
import re
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table

PLACEHOLDER_RE = re.compile(r'待补充|待填写|请填写|待完善|XX项目|××项目|占位|预留位置|此处填写|由投标人填写|由投标人补充|N/A|暂无|TBD|(?:^|[\s，。；、])略(?:[，。；、\s]|$)')
# 结构性包装章节（招标外壳，不参与填充/不判漏填）
SHELL_H1 = ('（一）','（二）','技术偏差表')

def heading_level(p):
    """0=正文；1..6=标题层级"""
    st = p.style.name if p.style else ''
    m = re.match(r'(?:heading|Heading)\s*(\d)', st)
    if m: return int(m.group(1))
    if st.startswith('标题') :
        m2=re.match(r'标题\s*(\d)', st)
        if m2: return int(m2.group(1))
    pPr = p._p.pPr
    if pPr is not None:
        ol = pPr.find(qn('w:outlineLvl'))
        if ol is not None and ol.get(qn('w:val')) not in (None,'9'):
            return int(ol.get(qn('w:val')))+1
    return 0

def p_text(p):
    return p.text.strip()

def el_drawings(el):
    return len(el.findall('.//'+qn('w:drawing')))

def el_picts(el):
    return len(el.findall('.//'+qn('w:pict')))

def el_text(el):
    return ''.join((t.text or '') for t in el.iter(qn('w:t')))

def is_placeholder_text(s):
    if not s: return False
    if len(s) <= 6 and PLACEHOLDER_RE.search(s): return True
    return False

def table_cell_texts(tr):
    return [''.join(t.text or '' for t in tc.iter(qn('w:t'))).strip() for tc in tr.findall(qn('w:tc'))]

def table_row_sig(tr):
    """表格表头签名：忽略空白、括号和常见标点差异。"""
    text = ''.join(table_cell_texts(tr))
    text = re.sub(r'[\s\u3000【】\[\]（）()<>《》，,。；;：:、/\\\-—_]+', '', text)
    return text.lower()

def table_has_picture(tbl):
    return bool(tbl.findall('.//' + qn('w:drawing')) or tbl.findall('.//' + qn('w:pict')))

def _row_has_gridspan(tr):
    """该行是否存在 w:gridSpan>1（跨列/整行合并）。"""
    for tc in tr.findall(qn('w:tc')):
        tcPr = tc.find(qn('w:tcPr'))
        if tcPr is None:
            continue
        gs = tcPr.find(qn('w:gridSpan'))
        if gs is not None:
            try:
                if int(gs.get(qn('w:val')) or 1) > 1:
                    return True
            except (TypeError, ValueError):
                continue
    return False

def table_data_state(tbl):
    """返回 (有数据行数, 数据行总数)。仅整行同文且跨列合并/全列填同文的格式说明行不计入。"""
    trs = tbl.findall(qn('w:tr'))
    if len(trs) < 2:
        return 0, 0
    filled = total = 0
    for tr in trs[1:]:
        cells = table_cell_texts(tr)
        nonempty = [c for c in cells if c]
        if nonempty:
            same = len(set(nonempty)) == 1
            # 合并备注/汇总/编制说明行：跨列合并且仅一个文本，或列数>1 且整行所有格同文
            if _row_has_gridspan(tr) and same:
                continue
            if len(cells) > 1 and len(nonempty) == len(cells) and same:
                continue
        total += 1
        if nonempty:
            filled += 1
    return filled, total

def table_is_empty_format(tbl):
    """仅表头/格式说明、没有数据行的空表，视为待填充格式表。"""
    if table_has_picture(tbl):
        return False
    trs = tbl.findall(qn('w:tr'))
    if len(trs) < 2:
        return False
    filled, total = table_data_state(tbl)
    return total > 0 and filled == 0

def has_empty_format_table(node):
    return any(e.tag == qn('w:tbl') and table_is_empty_format(e) for e in node.get('body', []))

def walk_elements(doc):
    """按文档顺序产出 body 子元素列表 (lvl, text, element) ; lvl=0 正文,-1 表格,-2 其它"""
    out=[]
    for child in doc.element.body.iterchildren():
        tag=child.tag
        if tag==qn('w:p'):
            p=Paragraph(child,doc)
            lvl=heading_level(p)
            out.append((lvl, p_text(p), child))
        elif tag==qn('w:tbl'):
            out.append((-1,'',child))
        else:
            out.append((-2,'',child))
    return out

def build_section_tree(elements):
    """把 (lvl,text,el) 顺序流转成 {path:[(title,lvl,body_els,children)]} 的树与平坦列表"""
    root={'title':'','lvl':0,'body':[],'children':[],'el':None,'path':()}
    stack=[root]
    for lvl,text,el in elements:
        if lvl>=1:
            if not text:
                # 空白标题只当作排版段落，不生成章节节点
                stack[-1]['body'].append(el)
                continue
            node={'title':text,'lvl':lvl,'body':[],'children':[],'el':el,'path':None}
            # 找到父节点：向上退至 lvl 更小的最近节点
            while stack and stack[-1]['lvl']>=lvl:
                stack.pop()
            parent=stack[-1]
            node['path']=parent['path']+(text,)
            parent['children'].append(node)
            stack.append(node)
        else:
            stack[-1]['body'].append(el)
    # 扁平列表
    flat=[]
    def dfs(n):
        if n is not root: flat.append(n)
        for c in n['children']: dfs(c)
    dfs(root)
    return root, flat

def section_content_stats(node):
    chars=sum(len(el_text(e)) for e in node['body'] if e.tag==qn('w:p'))
    imgs=sum(el_drawings(e) for e in node['body'])
    pics=sum(el_picts(e) for e in node['body'])
    tbls=len([e for e in node['body'] if e.tag==qn('w:tbl')])
    return chars, imgs+pics, tbls

def exports():
    return dict(PLACEHOLDER_RE=PLACEHOLDER_RE, SHELL_H1=SHELL_H1)
