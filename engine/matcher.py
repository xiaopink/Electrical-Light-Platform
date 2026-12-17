"""空白章节识别 + 模块匹配（标题规范化精确优先 + 相似度兜底）。"""
import re, json, os
from difflib import SequenceMatcher
from .core import build_section_tree, walk_elements, section_content_stats, SHELL_H1
from .module_catalog import load_module_manifest

def normalize_title(s):
    s = s.strip()
    # 全角->半角、去空白、去括号内容差异的常见尾巴（如有/（如有））
    s = s.replace('\u3000',' ').replace('（','(').replace('）',')')
    s = re.sub(r'\s+','', s)
    s = re.sub(r'[「」“”"]','', s)
    return s

def title_sim(a,b):
    return SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio()

def detect_blank_leaves(doc):
    """返回应填位列表: 顶层chapter名 + 该chapter内空叶清单"""
    _, flat = build_section_tree(walk_elements(doc))
    result=[]
    for node in flat:
        if node['path'] and node['path'][0].startswith(SHELL_H1):
            continue  # 结构性外壳
        if node['children']:
            # 是容器：容器本身不直接填；若整个容器(子树)全空则算"章节空"
            continue
        chars, imgs, tbls = section_content_stats(node)
        if chars==0 and imgs==0 and tbls==0:
            result.append({
                'path': list(node['path']), 'title': node['title'], 'lvl': node['lvl'],
                'kind':'leaf-empty'
            })
        elif chars<=2 and imgs==0 and tbls==0 and node['lvl']>=2:
            # 叶子只有极短占位文字
            result.append({'path':list(node['path']),'title':node['title'],'lvl':node['lvl'],'kind':'leaf-placeholder'})
    # 追加：完全空白的大章（H1 整章空白）
    for node in flat:
        if len(node['path'])==1 and node['path'][0].startswith(SHELL_H1): continue
        if len(node['path'])==1:
            chars, imgs, tbls = section_content_stats(node)
            if chars==0 and imgs==0 and tbls==0 and not node['children']:
                result.append({'path':list(node['path']),'title':node['title'],'lvl':1,'kind':'chapter-empty'})
    return result

def match_modules(blank_leaves, manifest, min_ratio=0.82):
    """给每个空白位匹配模块；返回 (matched_list, unmatched_list)"""
    matched=[]; unmatched=[]
    for bl in blank_leaves:
        # 直接匹配标题
        hits=[(m, title_sim(bl['title'], m.get('匹配标题') or m['模块名称'])) for m in manifest]
        hits.sort(key=lambda x:-x[1])
        best, ratio = hits[0]
        if normalize_title(bl['title'])==normalize_title(best['模块名称']) or ratio>=min_ratio:
            matched.append({**bl, 'module':best, 'sim':round(ratio,3)})
        else:
            unmatched.append({**bl})
    return matched, unmatched

def match_chapter_module(title, manifest, min_ratio=0.82):
    """按章节标题匹配模块：精确/匹配标题优先，相似度 >= min_ratio 兜底。"""
    def match_title(module):
        return module.get('匹配标题') or module['模块名称']
    target = normalize_title(title)
    mods = [m for m in manifest if normalize_title(match_title(m)) == target]
    if mods:
        return mods[0]
    scored = sorted(((title_sim(match_title(m), title), m) for m in manifest), key=lambda x: -x[0])
    return scored[0][1] if scored and scored[0][0] >= min_ratio else None

if __name__=='__main__':
    import sys; sys.path.insert(0,'.')
    from docx import Document
    base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
    tpl=Document(base+'/模板解压/技术模板/010-辅助监控平台+包1.docx')
    leaves=detect_blank_leaves(tpl)
    print('模板空白位数量:', len(leaves))
    man=load_module_manifest('./模块库_demo')
    matched,unmatched=match_modules(leaves, man)
    print('可匹配:', len(matched), ' 未匹配:', len(unmatched))
    print('\n未匹配空白位:')
    for u in unmatched[:30]:
        print('  ', '/'.join(u['path']))
