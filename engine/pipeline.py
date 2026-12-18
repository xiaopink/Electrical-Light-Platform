"""Step1 端到端流水线：模板 -> 空白识别 -> 模块匹配 -> 保格式回填(模块内容优先+批注) -> 整体检查 -> 成稿+报告。"""
import os, sys, json, argparse
from docx import Document
from .core import build_section_tree, walk_elements
from .matcher import (detect_blank_leaves, load_module_manifest, match_modules,
                      normalize_title, select_chapter_nodes)
from .filler3 import Filler3
from .checker import check

def _load_rules():
    rp=os.path.join(os.path.dirname(__file__),'..','config','rules.json')
    if not os.path.exists(rp):
        return {}
    with open(rp,encoding='utf-8') as f:
        return json.load(f)

def _chapter_aware_matches(blanks, matched, unmatched, root, manifest, preserve_keys):
    """空白叶标题未直接命中、但所属章节已命中的，交给章内递归同步处理，不算未匹配。"""
    selected=select_chapter_nodes(root, manifest)
    remaining=[]
    for item in unmatched:
        path_keys={normalize_title(p) for p in item['path'] if p}
        owner=next(((n,m) for n,m in selected if normalize_title(n['title']) in path_keys),None)
        if owner and normalize_title(owner[0]['title']) not in preserve_keys:
            matched.append({**item,'module':owner[1],'sim':1.0,'via':'chapter'})
        else:
            remaining.append(item)
    return matched, remaining

def preview(template, module_dir, modules=None):
    """只读匹配预演：解析模板空白与模块匹配，不复制媒体、不写成稿。"""
    tdoc=Document(template)
    blanks=detect_blank_leaves(tdoc)
    man=load_module_manifest(module_dir)
    if modules is not None:
        allowed={str(name).strip() for name in modules}
        man=[m for m in man if m['模块名称'] in allowed]
    rules=_load_rules()
    rule_set=lambda key:{normalize_title(x) for x in rules.get(key,[])}
    block_sync=rule_set('block_sync')
    preserve=rule_set('preserve')
    annotate_fill=rule_set('回填并批注')
    override_chapters=rule_set('差异覆盖并批注')
    roster_chapters=rule_set('对象更替并批注')
    strip_pagebreak=rule_set('去分页')
    root,flat=build_section_tree(walk_elements(tdoc))
    matched,unmatched=match_modules(blanks, man)
    matched,unmatched=_chapter_aware_matches(blanks, matched, unmatched, root, man, preserve)
    chapters=[]
    for node,chapter_module in select_chapter_nodes(root, man):
        title=node['title']
        ck=normalize_title(title)
        mode='block_sync' if ck in block_sync else ('preserve' if ck in preserve else 'tree_sync')
        annotations=[]
        if ck in override_chapters: annotations.append('差异覆盖并批注')
        if ck in roster_chapters: annotations.append('对象更替并批注')
        if ck in annotate_fill: annotations.append('回填并批注')
        if ck in strip_pagebreak: annotations.append('去分页')
        ch_keys={ck}
        ch_matched=[x for x in matched if ch_keys & {normalize_title(p) for p in x['path'] if p}]
        ch_unmatched=[x for x in unmatched if ch_keys & {normalize_title(p) for p in x['path'] if p}]
        chapters.append({
            'chapter':title,
            'module':chapter_module['模块名称'],
            'mode':mode,
            'annotations':annotations,
            'matched_count':len(ch_matched),
            'unmatched_count':len(ch_unmatched),
            'blank_count':len(ch_matched)+len(ch_unmatched),
            'matched':[{'blank':'/'.join(x['path']),'module':x['module']['模块名称'],
                        'similarity':x['sim'],'kind':x.get('kind','')} for x in ch_matched],
            'unmatched':['/'.join(x['path']) for x in ch_unmatched],
        })
    return {
        'template':template,
        'module_dir':module_dir,
        'blank_count':len(blanks),
        'matched_count':len(matched),
        'unmatched_count':len(unmatched),
        'unmatched_blank':['/'.join(x['path']) for x in unmatched],
        'selected_modules':None if modules is None else [m['模块名称'] for m in man],
        'chapters':chapters,
    }

def run(template, module_dir, out_dir, tag, progress=None, modules=None):
    def report(pct, stage, detail=''):
        if not progress: return
        try:
            progress(pct, stage, detail)
        except Exception:
            pass

    report(2, '读取模板', os.path.basename(template))
    os.makedirs(out_dir, exist_ok=True)
    out_docx=os.path.join(out_dir, f'成稿_{tag}.docx')
    out_md=os.path.join(out_dir, f'检查报告_{tag}.md')
    out_json=os.path.join(out_dir, f'检查报告_{tag}.json')
    rules=_load_rules()
    preserve_keys={normalize_title(x) for x in rules.get('preserve',[])}
    # 1) 解析 + 空白识别 + 匹配（生成回填计划）
    tdoc=Document(template)
    blanks=detect_blank_leaves(tdoc)
    man=load_module_manifest(module_dir)
    if modules is not None:
        allowed={str(name).strip() for name in modules}
        man=[m for m in man if m['模块名称'] in allowed]
    matched,unmatched=match_modules(blanks, man)
    root,flat=build_section_tree(walk_elements(tdoc))
    matched,unmatched=_chapter_aware_matches(blanks, matched, unmatched, root, man, preserve_keys)
    plan={'template':template,'modules':module_dir,'blank_count':len(blanks),
          'selected_modules':None if modules is None else [m['模块名称'] for m in man],
          'matched':[{'blank':'/'.join(x['path']),'module':x['module']['模块名称']} for x in matched],
          'unmatched':['/'.join(x['path']) for x in unmatched]}
    json.dump(plan,open(os.path.join(out_dir,f'回填计划_{tag}.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=2)
    report(10, '识别空白并匹配模块', f'空白 {len(blanks)} 处，匹配 {len(matched)} 处')
    # 2) 回填（模块内容优先，差异自动加批注）
    report(14, '加载成稿引擎', '')
    f=Filler3(template,out_docx)
    def on_chapter(i, total, title):
        if i>=total:
            report(88, '写入成稿', '正在保存 docx（含媒体/批注）')
            return
        pct=14+74*(i/max(total,1))
        report(pct, '逐章回填', f'{i+1}/{total} {title[:26]}')
    f.run(module_dir, progress=on_chapter, allowed_modules=modules)
    # 3) 检查
    report(92, '生成检查报告', '正在核对空白/占位符/编号/保留内容')
    preserved=rules.get('preserve',[])
    covered=set(rules.get('差异覆盖并批注',[]))|set(rules.get('对象更替并批注',[]))|set(rules.get('回填并批注',[]))|set(rules.get('preserve',[]))
    res=check(template,out_docx,out_md,out_json,preserved, overrides=f.override_log, notes=f.notes, covered_chapters=covered)
    res['批注清单']=f.override_log
    res['保留事项']=f.notes
    json.dump(res,open(out_json,'w',encoding='utf-8'),ensure_ascii=False,indent=2)
    report(100, '完成', '')
    print(f'[{tag}] 成稿: {out_docx}')
    print(f'[{tag}] 报告: {out_md}  通过={res["通过"]}  批注={len(f.override_log)}')
    return res

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--template',required=True); ap.add_argument('--modules',required=True)
    ap.add_argument('--out',required=True); ap.add_argument('--tag',required=True)
    a=ap.parse_args()
    run(a.template,a.modules,a.out,a.tag)
