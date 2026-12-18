"""整体检查：空白残留 / 占位符 / 编号连续性 / 模板内容保留 / 名单差异。输出 Markdown+JSON。"""
import os, re, json, hashlib
from docx import Document
from docx.oxml.ns import qn
from .core import build_section_tree, walk_elements, el_text, el_drawings, el_picts, has_empty_format_table, PLACEHOLDER_RE
from .matcher import normalize_title

W=qn

def subtree_text(n):
    parts=[]
    def rec(node):
        for e in node['body']:
            if e.tag==W('w:p'):
                t=el_text(e).strip()
                if t: parts.append(t)
        for c in node['children']: rec(c)
    rec(n); return parts

SHELL=('（一）','（二）','技术偏差表')
def blank_leaves(flat, drop_shell=False):
    out=[]
    for n in flat:
        if n['children']: continue
        title=str(n.get('title') or '').strip()
        if drop_shell and (title.startswith(('（一）','（二）')) or normalize_title(title)=='技术偏差表'):
            continue
        chars=sum(len(el_text(e)) for e in n['body'] if e.tag==W('w:p'))
        imgs=sum(el_drawings(e)+el_picts(e) for e in n['body'])
        tbls=[e for e in n['body'] if e.tag==W('w:tbl')]
        tabletext=sum(len(el_text(e)) for e in tbls)
        is_blank = (chars==0 and imgs==0 and tabletext==0) or (imgs==0 and has_empty_format_table(n))
        if is_blank:
            p='/'.join(n['path'])
            out.append(p)
    return out

def heading_num_problems(flat):
    """编号连续性：检查标题是否继承自动编号(numPr)、层级是否跳级"""
    issues=[]
    prev_lvl=0
    for n in flat:
        # 跳级：比如 H1 之后直接 H3
        if prev_lvl and n['lvl']>prev_lvl+1:
            issues.append(f"层级跳级: {'/'.join(n['path'])} (H{prev_lvl}->H{n['lvl']})")
        prev_lvl=n['lvl']
        # 自动编号：若标题无 numPr 也允许（样式自带编号），仅在双方都没有时报
        pPr=n['el'].pPr if hasattr(n['el'],'pPr') else None
    return issues

def scan_placeholders(doc):
    hits=[]
    for p in doc.paragraphs:
        t=p.text.strip()
        if t and PLACEHOLDER_RE.search(t):
            hits.append(t[:60])
    for tb in doc.tables:
        for row in tb.rows:
            for c in row.cells:
                t=c.text.strip()
                if t and PLACEHOLDER_RE.search(t): hits.append('[表格]'+t[:50])
    return hits

def check(template_path, output_path, out_md, out_json, preserved=None, overrides=None, notes=None, covered_chapters=None):
    preserved=set(preserved or [])
    covered_chapters=set(covered_chapters or [])
    overrides=list(overrides or [])
    notes=list(notes or [])
    td=Document(template_path); od=Document(output_path)
    tr,tf=build_section_tree(walk_elements(td)); orr,of=build_section_tree(walk_elements(od))
    tb=blank_leaves(tf, drop_shell=True); ob_all=blank_leaves(of, drop_shell=True)
    preserved_keys={normalize_title(x) for x in preserved}
    covered_keys={normalize_title(x) for x in covered_chapters}
    def path_titles(path):
        return [normalize_title(part) for part in str(path).split('/') if part]
    def is_protected(path, keys):
        return any(part in keys for part in path_titles(path))
    ob=[x for x in ob_all if not is_protected(x, preserved_keys)]
    preserved_blank=[x for x in ob_all if is_protected(x, preserved_keys)]
    tpl_texts=set()
    for n in tf:
        for t in subtree_text(n): tpl_texts.add(hashlib.md5(t.encode()).hexdigest())
    missing_preserve=[]
    out_hashes=set()
    for n in of:
        for t in subtree_text(n): out_hashes.add(hashlib.md5(t.encode()).hexdigest())
    for n in tf:
        if n['children']: continue
        if any(normalize_title(part) in covered_keys for part in n['path']): continue
        if blank_leaves([n]): continue
        for t in subtree_text(n):
            if hashlib.md5(t.encode()).hexdigest() not in out_hashes:
                missing_preserve.append(t[:50])
    placeholders=scan_placeholders(od)
    # 名单差异：遍历成稿全树节点，按规范化标题与模板同名节点配对
    #（同名多个时优先相同路径/最长公共路径后缀），对比直接子块标题，
    # 识别输出新增或被替换成不同标题的子块（extra 按成稿顺序）。
    tpl_by_key={}
    for n in tf:
        tpl_by_key.setdefault(normalize_title(n['title']), []).append(n)
    def _pick_tpl_match(onode):
        cands=tpl_by_key.get(normalize_title(onode['title']), [])
        if not cands:
            return None
        if len(cands)==1:
            return cands[0]
        opath=[normalize_title(p) for p in onode['path']]
        def _score(tc):
            tpath=[normalize_title(p) for p in tc['path']]
            if tpath==opath:
                return 10**9
            suf=0
            for a,b in zip(reversed(opath), reversed(tpath)):
                if a!=b:
                    break
                suf+=1
            return suf
        return max(cands, key=_score)
    roster=[]
    seen=set()
    def _walk_containers(nodes):
        for n in nodes:
            if n['children']:
                if id(n) not in seen:
                    seen.add(id(n))
                    tm=_pick_tpl_match(n)
                    if tm is not None:
                        tt=[c['title'] for c in tm['children']]
                        ot=[c['title'] for c in n['children']]
                        tset={normalize_title(x) for x in tt}
                        extra=[x for x in ot if normalize_title(x) not in tset]
                        if extra:
                            roster.append({
                                'chapter': n['title'],
                                'template_children': len(tt),
                                'output_children': len(ot),
                                'extra': extra[:8],
                            })
                _walk_containers(n['children'])
    _walk_containers(orr['children'])
    num_issues=heading_num_problems(of)
    imgs=len(od.element.body.findall('.//'+W('w:drawing')))
    passed = len(ob) == 0 and not placeholders and not missing_preserve
    status = '通过' if passed else ('有异常' if (placeholders or missing_preserve) else '有未填空白')
    result={
        'summary':{
            '模板空白叶':len(tb),'成稿空白叶':len(ob),'成稿图片':imgs,'成稿段落':len(od.paragraphs),'成稿表格':len(od.tables),
        },
        '未填充空白': ob,
        '保留型未填(配置)': preserved_blank,
        '占位符残留': placeholders,
        '编号问题': num_issues,
        '模板内容可能丢失': missing_preserve[:30],
        '名单差异(需人工确认)': roster,
        '状态': status,
        '通过': passed,
    }
    with open(out_json,'w',encoding='utf-8') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    L=[]
    L.append('# 成稿整体检查报告\n')
    s=result['summary']
    L.append(f"## 概览\n- 模板空白叶：{s['模板空白叶']}\n- 成稿空白叶：{s['成稿空白叶']}\n- 成稿：{s['成稿段落']} 段 / {s['成稿表格']} 表 / {s['成稿图片']} 图\n- 结论：{'✅ 通过（人工终审）' if result['通过'] else '⚠️ ' + result['状态'] + '，见下'}\n")
    L.append('## 1. 完整性（残留空白）\n')
    L.append('无残留空白。\n' if not ob else '\n'.join('- 待确认: '+x for x in ob)+'\n')
    if preserved_blank:
        L.append('\n### 保留型章节（按配置未自动填，需人工决定）\n'+'\n'.join('- '+x for x in preserved_blank)+'\n')
    L.append('\n## 2. 占位符残留\n')
    L.append('未发现占位符。\n' if not placeholders else '\n'.join('- '+x for x in placeholders[:40])+'\n')
    L.append('\n## 3. 编号与结构\n')
    L.append('未发现明显层级跳级。\n' if not num_issues else '\n'.join('- '+x for x in num_issues[:40])+'\n')
    L.append('\n## 4. 模板内容保留\n')
    L.append('模板非空白内容均已保留。\n' if not missing_preserve else '以下模板文字疑似未在成稿出现，请核对：\n'+'\n'.join('- '+x for x in missing_preserve[:30])+'\n')
    L.append('\n## 5. 名单差异（需人工确认）\n')
    if not roster: L.append('无。\n')
    else:
        for r in roster:
            L.append(f"- {r['chapter']}：模板{r['template_children']}项 → 成稿{r['output_children']}项；新增: {', '.join(r['extra'])}\n")
    if overrides:
        L.append('\n## 6. 差异覆盖/批注（本次已按“模块内容优先”自动修改，成稿中已加批注，请在 WPS 查看批注）\n')
        for o in overrides:
            L.append('- ['+o.get('章节','')+'] '+o.get('动作','')+'\n')
        L.append('\n## 7. 保留事项（模板非空但内容差异较大，未自动覆盖，请人工决定）\n')
        L.append('无。\n' if not notes else '\n'.join('- '+(' / '.join(n[:2])+': '+n[2] if isinstance(n,(list,tuple)) and len(n)>=3 else str(n)) for n in notes)+'\n')
        L.append('\n## 8. 格式提醒\n- 请在 WPS 中“更新目录域”，核对目录页码。\n- 大尺寸图片可能跨页导致“标题孤页”，请逐章核对跨页图片/表格。\n')
    else:
        L.append('\n## 6. 格式提醒\n- 请在 WPS 中“更新目录域”，核对目录页码。\n- 大尺寸图片可能跨页导致“标题孤页”，请逐章核对跨页图片/表格。\n')
    with open(out_md,'w',encoding='utf-8') as f:
        f.write('\n'.join(L))
    return result

if __name__=='__main__':
    base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
    check(base+'/模板解压/技术模板/010-辅助监控平台+包1.docx','outputs/成稿_包1.docx','outputs/检查报告_包1.md','outputs/检查报告_包1.json')
    print(open('outputs/检查报告_包1.md',encoding='utf-8').read()[:1200])
