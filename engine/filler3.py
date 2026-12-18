"""填充引擎 v4：子树感知的章节同步 + 差异覆盖&批注(模块内容优先)。
- 空章/空块回填 : 用模块内容填充 + 批注(仅 config['回填并批注'])
- 差异覆盖并批注: 同标题非空块正文与模块不一致 -> 模块内容覆盖 + 批注(仅 config['差异覆盖并批注'])
- 对象更替并批注: 重复名块名单(主要人员简历表-X)以模块名单为准 -> 更替 + 批注(仅 config['对象更替并批注'])
- 包含式升级   : 模块正文包含模板正文且更长 -> 升级(不批注)
- block_sync   : 模块独有同层块补入(不批注)
- preserve     : 完全保留模板
"""
import os, re, zipfile, copy, difflib, datetime
from lxml import etree
from docx import Document
from docx.oxml.ns import qn
from .core import (build_section_tree, walk_elements, el_text, el_drawings, el_picts,
                   table_cell_texts as _cell_texts, table_row_sig as _row_sig,
                   table_has_picture as _table_has_pic, table_data_state as _table_data_state)
from .matcher import normalize_title, load_module_manifest, title_sim, select_chapter_nodes

W=qn
R_NS='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
CT_ROOT='{http://schemas.openxmlformats.org/package/2006/content-types}'

def _pkg(path):
    zf=zipfile.ZipFile(path); return {n:zf.read(n) for n in zf.namelist() if not n.endswith('/')}
def _tree(b):
    if isinstance(b,str): b=b.encode('utf-8')
    return etree.fromstring(b)
def _xml(b): return etree.tostring(b, xml_declaration=True, encoding='UTF-8', standalone=True)

def subtree_stats(node):
    chars=imgs=tbls=tabletext=0
    def rec(n):
        nonlocal chars,imgs,tbls,tabletext
        for e in n['body']:
            if e.tag==W('w:p'): chars+=len(el_text(e))
            imgs+=el_drawings(e)+el_picts(e)
            if e.tag==W('w:tbl'):
                tbls+=1; tabletext+=len(el_text(e))
        for c in n['children']: rec(c)
    rec(node); return chars,imgs,tbls,tabletext

def effectively_empty(node):
    c,i,t,tt=subtree_stats(node)
    return c==0 and i==0 and tt==0

def body_text(node):
    return ''.join(el_text(e) for e in node['body'] if e.tag==W('w:p')).strip()

def norm(t): return ''.join(t.split())

def common_prefix_len(a,b):
    n=0
    for x,y in zip(a,b):
        if x!=y: break
        n+=1
    return n

class Filler3:
    def __init__(self, template_path, out_path):
        self.tpl_path=template_path; self.out_path=out_path
        self.doc=Document(template_path)
        self.elems=walk_elements(self.doc)
        self.root,self.flat=build_section_tree(self.elems)
        self._doc_order={id(e):i for i,(_,_,e) in enumerate(self.elems)}
        self._mod_order={}
        self.parts=_pkg(template_path)
        self.media={}; self.new_rels=[]; self.nextid=7000
        self.numroot=_tree(self.parts['word/numbering.xml']) if 'word/numbering.xml' in self.parts else None
        self._heading_style_ids={}; self._style_heading_level={}; self._heading_shift=0
        try:
            sroot=_tree(self.parts['word/styles.xml'])
            for st in sroot.findall(W('w:style')):
                sid=st.get(W('w:styleId')); nm=st.find(W('w:name'))
                name=(nm.get(W('w:val')) if nm is not None else '').lower()
                m=re.match(r'(?:heading|标题)\s*(\d)', name)
                if m and sid:
                    lvl=int(m.group(1))
                    self._heading_style_ids.setdefault(lvl, sid)
                    self._style_heading_level[sid]=lvl
        except Exception:
            pass
        import json as _json
        rule_path=os.path.join(os.path.dirname(__file__),'..','config','rules.json')
        if os.path.exists(rule_path):
            with open(rule_path,encoding='utf-8') as f:
                self.rules=_json.load(f)
        else:
            self.rules={}
        norm_set=lambda key: {normalize_title(x) for x in self.rules.get(key,[])}
        self.block_sync=norm_set('block_sync')
        self.preserve=norm_set('preserve')
        self.annotate_fill=norm_set('回填并批注')
        self.override_chapters=norm_set('差异覆盖并批注')
        self.roster_chapters=norm_set('对象更替并批注')
        self.strip_pagebreak=norm_set('去分页')
        self._strip_pb=False
        self.comment_defs=[]
        self._comments_root=None
        if 'word/comments.xml' in self.parts:
            try:
                self._comments_root=_tree(self.parts['word/comments.xml'])
                ids=[]
                for c in self._comments_root.findall(W('w:comment')):
                    try: ids.append(int(c.get(W('w:id'))))
                    except (TypeError, ValueError): pass
                self.next_comment=max(ids, default=-1)+1
            except Exception:
                self._comments_root=None
                self.next_comment=0
        else:
            self.next_comment=0
        self.now_iso=datetime.datetime.now().astimezone().isoformat()
        self.notes=[]
        self.override_log=[]

    # ---------- 样式 / 媒体 / 编号 ----------
    def _style_maps(self, mod_path):
        zf=zipfile.ZipFile(mod_path)
        sroot=_tree(zf.read('word/styles.xml'))
        src={}
        for st in sroot.findall(W('w:style')):
            sid=st.get(W('w:styleId')); nm=st.find(W('w:name'))
            src[sid]=(nm.get(W('w:val')) if nm is not None else '').lower()
        dstroot=_tree(self.parts['word/styles.xml'])
        dst={}
        for st in dstroot.findall(W('w:style')):
            sid=st.get(W('w:styleId')); nm=st.find(W('w:name'))
            if nm is not None: dst.setdefault((nm.get(W('w:val')) or '').lower(), sid)
        return zf,sroot,src,dstroot,dst

    def _remap_styles(self, news, mod_path):
        zf,sroot,src,dstroot,dst=self._style_maps(mod_path)
        for e in news:
            for tag in ('w:pStyle','w:rStyle','w:tblStyle'):
                for el in e.iter(W(tag)):
                    old=el.get(W('w:val'))
                    name=src.get(old)
                    if not name: continue
                    if name in dst:
                        el.set(W('w:val'), dst[name]); continue
                    st=next((x for x in sroot.findall(W('w:style')) if (x.find(W('w:name')).get(W('w:val')).lower() if x.find(W('w:name')) is not None else '')==name),None)
                    if st is None: continue
                    nid=old
                    while any(x.get(W('w:styleId'))==nid for x in dstroot.findall(W('w:style'))):
                        nid=nid+'X'
                    ns=copy.deepcopy(st); ns.set(W('w:styleId'),nid)
                    dstroot.append(ns); dst[name]=nid
                    el.set(W('w:val'),nid)
        self.parts['word/styles.xml']=_xml(dstroot)
        zf.close()

    def _strip_page_breaks(self, news):
        """去掉模块段落中的手动分页(w:br type=page 与 w:pageBreakBefore)，空段落保留作空行。"""
        for e in news:
            for p in e.iter(W('w:p')):
                ppr=p.find(W('w:pPr'))
                if ppr is not None:
                    for el in list(ppr.findall(W('w:pageBreakBefore'))):
                        ppr.remove(el)
                for r in list(p.iter(W('w:r'))):
                    for br in list(r.findall(W('w:br'))):
                        if br.get(W('w:type'))=='page':
                            r.remove(br)

    def prep(self, mod_path, sub_elems):
        news=[copy.deepcopy(e) for e in sub_elems]
        self._remap_styles(news, mod_path)
        if self._strip_pb:
            self._strip_page_breaks(news)
        zf=zipfile.ZipFile(mod_path)
        relroot=_tree(zf.read('word/_rels/document.xml.rels'))
        relmap={r.get('Id'):(r.get('Type'),r.get('Target')) for r in relroot}
        for e in news:
            for x in e.iter():
                for k,v in list(x.attrib.items()):
                    if not k.startswith(R_NS): continue
                    tp,tgt=relmap.get(v,(None,None))
                    if not tgt or 'http' in tgt: continue
                    base=('word/'+tgt.lstrip('/')) if not tgt.startswith('word/') else tgt
                    pn=f'word/media/fillF{self.nextid}_{os.path.basename(base)}'
                    newrid=f'rFF{self.nextid}'; self.nextid+=1
                    self.media[pn]=zf.read(base)
                    self.new_rels.append((newrid, tp, pn.replace('word/','')))
                    x.attrib[k]=newrid
        nums=set()
        for e in news:
            for np in e.iter(W('w:numPr')):
                ni=np.find(W('w:numId'))
                if ni is not None and ni.get(W('w:val')): nums.add(ni.get(W('w:val')))
        if nums and self.numroot is not None:
            sroot=_tree(zf.read('word/numbering.xml')) if 'word/numbering.xml' in zf.namelist() else None
            if sroot is not None:
                src_nums={n.get(W('w:numId')):n for n in sroot.findall(W('w:num'))}
                dst_nums={n.get(W('w:numId')) for n in self.numroot.findall(W('w:num'))}
                dst_abs={a.get(W('w:abstractNumId')) for a in self.numroot.findall(W('w:abstractNum'))}
                for numid in nums:
                    n=src_nums.get(numid)
                    if n is None: continue
                    abid=n.find(W('w:abstractNumId')).get(W('w:val'))
                    sa=[a for a in sroot.findall(W('w:abstractNum')) if a.get(W('w:abstractNumId'))==abid]
                    if not sa: continue
                    k=0
                    while str(k) in dst_abs: k+=1
                    na=copy.deepcopy(sa[0]); na.set(W('w:abstractNumId'),str(k))
                    kk=1  # numId=0 是 OOXML 保留值（取消编号），不能用作真实编号
                    while str(kk) in dst_nums: kk+=1
                    nn=copy.deepcopy(n)
                    nn.set(W('w:numId'), str(kk))
                    an_el=nn.find(W('w:abstractNumId'))
                    an_el.set(W('w:val'), str(k))
                    # abstractNum 必须位于所有 num 之前；num 追加在末尾
                    first_num=self.numroot.find(W('w:num'))
                    if first_num is not None: first_num.addprevious(na)
                    else: self.numroot.append(na)
                    self.numroot.append(nn)
                    dst_abs.add(str(k)); dst_nums.add(str(kk))
                    for e in news:
                        for xp in e.iter(W('w:numPr')):
                            ni=xp.find(W('w:numId'))
                            if ni is not None and ni.get(W('w:val'))==numid: ni.set(W('w:val'),str(kk))
        zf.close()
        return news

    # ---------- 批注 ----------
    def _wrap_comment(self, seq, text, tag):
        paras=[e for e in seq if e.tag==W('w:p')]
        if not paras: return False
        cid=str(self.next_comment); self.next_comment+=1
        self.comment_defs.append({'id':cid,'author':'平台自动回填','date':self.now_iso,'text':text})
        first=paras[0]
        pPr=first.find(W('w:pPr'))
        cs=etree.Element(W('w:commentRangeStart')); cs.set(W('w:id'),cid)
        if pPr is not None: pPr.addnext(cs)
        else: first.insert(0,cs)
        last=paras[-1]
        ce=etree.Element(W('w:commentRangeEnd')); ce.set(W('w:id'),cid)
        last.append(ce)
        r=etree.SubElement(last, W('w:r'))
        cr=etree.SubElement(r, W('w:commentReference')); cr.set(W('w:id'),cid)
        self.override_log.append({'章节':tag,'动作':text})
        return True

    def insert_seq(self, anchor, seq):
        cur=anchor
        for e in seq:
            cur.addnext(e); cur=e
        return cur

    def collect_block(self, blk):
        seq=[]
        def rec(n):
            seq.append(n['el']); seq.extend(n['body'])
            for c in n['children']: rec(c)
        rec(blk)
        # 按原文档顺序返回：保留表格在子标题之前等原始布局（如检测检验报告的清单表位于报告之前）
        def pos(e):
            k=self._mod_order.get(id(e))
            if k is None: k=self._doc_order.get(id(e),0)
            return k
        seq.sort(key=pos)
        return seq

    def chapter_end_anchor(self, ch):
        idx=None
        for i,(lvl,t,e) in enumerate(self.elems):
            if e is ch['el']: idx=i; break
        if idx is None: return ch['el']
        anchor=ch['el']; j=idx+1
        while j<len(self.elems):
            lvl,t,e=self.elems[j]
            if 0 < lvl <= ch['lvl']: break
            anchor=e; j+=1
        return anchor

    def _shift_headings(self, elements):
        """把插入内容的标题层级相对模板章节整体下移，避免模块 H2 逃出模板 H3 章节。"""
        if not self._heading_shift:
            return elements
        for el in elements:
            if el.tag != W('w:p'):
                continue
            pPr=el.find(W('w:pPr'))
            if pPr is None:
                continue
            # 1) 优先按 Heading 样式取层级；没有（或样式未在模板 styles.xml 注册）时退化为 w:outlineLvl。
            oldlvl=None; has_heading_style=False; ps=None
            ps=pPr.find(W('w:pStyle'))
            if ps is not None:
                lvl=self._style_heading_level.get(ps.get(W('w:val')))
                if lvl:
                    oldlvl=lvl; has_heading_style=True
            if not oldlvl:
                ol=pPr.find(W('w:outlineLvl'))
                if ol is not None:
                    try:
                        v=int(ol.get(W('w:val')))
                    except (TypeError, ValueError):
                        v=None
                    if v is not None and 0 <= v <= 8:
                        oldlvl=v+1  # outlineLvl 是 0 基，heading_level() 返回 +1
            if not oldlvl:
                continue
            newlvl=max(1, min(9, oldlvl + self._heading_shift))
            newid=self._heading_style_ids.get(newlvl)
            if has_heading_style:
                if newid:
                    ps.set(W('w:val'), newid)
                else:
                    # 目标 Heading 级别在模板 styles.xml 中不存在：不能静默保留原高级别样式（会让子标题越级逃出父章节），
                    # 兜底移除 pStyle，改由 w:outlineLvl 表达新层级。
                    pPr.remove(ps)
            # 2) 同步 w:outlineLvl（0 基，限制 0..8），使 heading_level() 能识别平移后的新层级；
            #    与 Heading 样式同时存在时也保持一致。
            ol=pPr.find(W('w:outlineLvl'))
            if ol is None:
                ol=etree.Element(W('w:outlineLvl'))
                rpr=pPr.find(W('w:rPr'))
                if rpr is not None:
                    rpr.addprevious(ol)
                else:
                    pPr.append(ol)
            ol.set(W('w:val'), str(newlvl-1))
        return elements

    def _fill_node_content(self, mod_path, tn, mn, tag, comment_text=None):
        seq=[e for e in self.collect_block(mn) if e is not mn['el']]
        if not seq: return 0
        news=self._shift_headings(self.prep(mod_path, seq))
        for e in list(tn['body']):
            if e.getparent() is not None: e.getparent().remove(e)
        for c in list(tn['children']):
            for ee in self.collect_block(c):
                if ee.getparent() is not None: ee.getparent().remove(ee)
        self.insert_seq(tn['el'], news)
        if comment_text: self._wrap_comment(news, comment_text, tag)
        return len(news)

    def _override_body(self, mod_path, tn, mn, tag, comment_text):
        mp=[e for e in mn['body'] if e.tag==W('w:p')]
        if not mp: return 0
        news=self._shift_headings(self.prep(mod_path, mp))
        for e in list(tn['body']):
            if e.getparent() is not None: e.getparent().remove(e)
        self.insert_seq(tn['el'], news)
        self._wrap_comment(news, comment_text, tag)
        return len(news)

    def _fill_empty_tables(self, mod_path, tn, mn):
        """模板中表头相同、数据行全空且无图片的表格，用模块中同表头且有数据的表格替换。"""
        filled=0
        m_tables=[e for e in mn['body'] if e.tag==W('w:tbl')]
        if not m_tables: return 0
        for tt in [e for e in tn['body'] if e.tag==W('w:tbl') and e.getparent() is not None]:
            if _table_has_pic(tt): continue
            tf,ttotal=_table_data_state(tt)
            if not ttotal or tf>0: continue
            trs=tt.findall(W('w:tr'))
            if not trs: continue
            t_sig=_row_sig(trs[0])
            for mt in m_tables:
                mtrs=mt.findall(W('w:tr'))
                if not mtrs or _row_sig(mtrs[0])!=t_sig: continue
                mf,_=_table_data_state(mt)
                if mf==0: continue
                news=self.prep(mod_path,[mt])
                tt.addnext(news[0])
                tt.getparent().remove(tt)
                filled+=1
                break
        return filled

    # ---------- 递归同步 ----------
    def _reconcile(self, mod_path, tn, mn, mode, chapter, annotate_override, annotate_roster, parent_tag):
        tag=' / '.join(filter(None,[parent_tag, tn['title']]))
        ins=0
        ttext=body_text(tn); mtext=body_text(mn)
        if effectively_empty(tn):
            if not effectively_empty(mn):
                ctext=None
                if normalize_title(chapter) in self.annotate_fill:
                    ctext=f"模板中该章节（{chapter}）原为空，已按模块库《{chapter}》最新版回填，请人工复核内容是否适用本项目。"
                return self._fill_node_content(mod_path, tn, mn, tag, ctext)
            return 0
        # 非空节点：正文处理
        tflat=norm(ttext); mflat=norm(mtext)
        if mtext and (not ttext or tflat!=mflat):
            if annotate_override:
                if ttext and len(ttext)>30 and (mflat not in tflat) and difflib.SequenceMatcher(None,ttext,mtext).ratio()<0.5:
                    self.notes.append(('保留模板(差异较大,未自动覆盖)', tag, f"模板正文({len(ttext)}字)与模块({len(mtext)}字)差异较大，已保留模板原文，请人工决定。"))
                else:
                    ins+=self._override_body(mod_path, tn, mn, tag,
                        f"差异覆盖：正文由模板版本改为模块库最新版并加批注（章：{chapter}），请人工复核。")
            elif ttext and (tflat in mflat) and len(mtext)>len(ttext)+10 and len(mn['body'])>=len(tn['body']):
                # 包含式升级：模块正文包含模板正文且更完整 -> 覆盖（不批注，属于常规升级）
                mp=[e for e in mn['body'] if e.tag==W('w:p')]
                news=self._shift_headings(self.prep(mod_path, mp))
                for e in list(tn['body']):
                    if e.getparent() is not None: e.getparent().remove(e)
                self.insert_seq(tn['el'], news)
                ins+=len(news)
        # 表格回填：模板空数据表 -> 模块同表头数据表（如业绩文件业绩表）
        ins+=self._fill_empty_tables(mod_path, tn, mn)
        # 子块递归
        tkids=tn['children']
        tk=[(normalize_title(c['title']),c) for c in tkids]
        tmap={k:c for k,c in tk}
        matched_keys=set()
        um_m=[]
        for mk in mn['children']:
            tm=tmap.get(normalize_title(mk['title']))
            if tm is not None:
                matched_keys.add(normalize_title(mk['title']))
                ins+=self._reconcile(mod_path, tm, mk, mode, chapter, annotate_override, annotate_roster, tag)
            else:
                um_m.append(mk)
        # 对象更替：重复名块名单以模块为准
        if annotate_roster:
            for mu in list(um_m):
                cands=[(common_prefix_len(normalize_title(mu['title']), normalize_title(x['title'])), x) for x in tkids if normalize_title(x['title']) not in matched_keys]
                cands.sort(key=lambda a:-a[0])
                if cands and cands[0][0]>=4:
                    _,best=cands[0]
                    seq=self.collect_block(mu)
                    news=self._shift_headings(self.prep(mod_path, seq))
                    anchor=best['el']
                    # 先插后删，anchor 失效前完成插入，保证新块仍是"原位置"
                    self.insert_seq(anchor, news)
                    for ee in self.collect_block(best):
                        if ee.getparent() is not None: ee.getparent().remove(ee)
                    self._wrap_comment(news, f"对象更替：原“{best['title']}”已替换为模块库最新版“{mu['title']}”（章：{chapter}），请人工确认。", tag)
                    matched_keys.add(normalize_title(mu['title']))
                    ins+=len(news)
                    continue
                if mode=='block_sync':
                    seq=self.collect_block(mu)
                    news=self._shift_headings(self.prep(mod_path, seq))
                    self.insert_seq(self.chapter_end_anchor(tn), news)
                    matched_keys.add(normalize_title(mu['title']))
                    ins+=len(news)
        else:
            for mu in um_m:
                if mode!='block_sync': continue
                seq=self.collect_block(mu)
                news=self._shift_headings(self.prep(mod_path, seq))
                self.insert_seq(self.chapter_end_anchor(tn), news)
                ins+=len(news)
        return ins

    def run(self, module_dir, only=None, progress=None, allowed_modules=None):
        man=load_module_manifest(module_dir)
        if allowed_modules is not None:
            allowed=set(allowed_modules)
            man=[m for m in man if m['模块名称'] in allowed]
        rows=[]
        chapters=select_chapter_nodes(self.root, man)
        if only:
            only_keys={normalize_title(x) for x in only}
            chapters=[(ch,mod) for ch,mod in chapters if normalize_title(ch['title']) in only_keys]
        total=len(chapters)
        for idx,(ch,mod) in enumerate(chapters):
            if progress: progress(idx, total, ch['title'])
            ck=normalize_title(ch['title'])
            mode='block_sync' if ck in self.block_sync else ('preserve' if ck in self.preserve else 'tree_sync')
            mp=os.path.join(module_dir,mod['文件'])
            mdoc=Document(mp)
            melems=walk_elements(mdoc)
            mroot,mflat=build_section_tree(melems)
            self._mod_order={id(e):i for i,(_,_,e) in enumerate(melems)}
            mch=next((n for n in mflat if normalize_title(n['title'])==normalize_title(ch['title'])),None)
            if not mch:
                mch=next((n for n in mflat if len(n['path'])==1 and title_sim(n['title'],ch['title'])>=0.82),None)
            if not mch:
                mch=next((n for n in mflat if len(n['path'])==1),None)
            if not mch: 
                rows.append((ch['title'],0,0)); continue
            self._heading_shift=ch['lvl']-mch['lvl']
            if mode=='preserve':
                print(f'  [{ch["title"][:26]:28s}] 保留'); rows.append((ch['title'],0,0)); continue
            annotate_override = ck in self.override_chapters
            annotate_roster   = ck in self.roster_chapters
            self._strip_pb = ck in self.strip_pagebreak
            ins=self._reconcile(mp, ch, mch, mode, ch['title'], annotate_override, annotate_roster, '')
            rows.append((ch['title'],ins,1))
            print(f'  [{ch["title"][:26]:28s}] 同步 {ins} 元素')
        if progress: progress(total, total, '')
        self.save()
        return rows

    def save(self):
        rels_name='word/_rels/document.xml.rels'
        relroot=_tree(self.parts[rels_name])
        for rid,tp,tgt in self.new_rels:
            r=etree.SubElement(relroot,'{http://schemas.openxmlformats.org/package/2006/relationships}Relationship')
            r.set('Id',rid); r.set('Type',tp); r.set('Target',tgt)
        if self.comment_defs:
            cm=self._comments_root
            if cm is None:
                cm=_tree('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
            for c in self.comment_defs:
                el=etree.SubElement(cm, W('w:comment'))
                el.set(W('w:id'),c['id']); el.set(W('w:author'),c['author']); el.set(W('w:date'),c['date']); el.set(W('w:initials'),'P')
                p=etree.SubElement(el, W('w:p'))
                r=etree.SubElement(p, W('w:r')); t=etree.SubElement(r, W('w:t'))
                t.text=c['text']
            self.parts['word/comments.xml']=_xml(cm)
            comment_rel_type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments'
            existing_rel=next((r for r in relroot
                               if r.get('Type')==comment_rel_type and r.get('Target')=='comments.xml'),None)
            if existing_rel is None:
                existing_ids={r.get('Id') for r in relroot}
                rid='rComments0'; idx=1
                while rid in existing_ids:
                    rid=f'rComments{idx}'; idx+=1
                rc=etree.SubElement(relroot,'{http://schemas.openxmlformats.org/package/2006/relationships}Relationship')
                rc.set('Id',rid)
                rc.set('Type',comment_rel_type)
                rc.set('Target','comments.xml')
        self.parts[rels_name]=_xml(relroot)
        ct=_tree(self.parts['[Content_Types].xml'])
        if 'word/comments.xml' in self.parts:
            has_comments_override=any(
                o.get('PartName')=='/word/comments.xml' for o in ct.findall(CT_ROOT+'Override')
            )
            if not has_comments_override and self.comment_defs:
                ov=etree.SubElement(ct, CT_ROOT+'Override')
                ov.set('PartName','/word/comments.xml')
                ov.set('ContentType','application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml')
        exts={d.get('Extension','').lower() for d in ct.findall(CT_ROOT+'Default')}
        for pn in self.media:
            ext=pn.rsplit('.',1)[-1].lower()
            if ext and ext not in exts:
                mime={'png':'image/png','jpeg':'image/jpeg','jpg':'image/jpeg','gif':'image/gif','bmp':'image/bmp','emf':'image/x-emf','wmf':'image/x-wmf'}.get(ext,'application/octet-stream')
                d=etree.SubElement(ct,CT_ROOT+'Default'); d.set('Extension',ext); d.set('ContentType',mime); exts.add(ext)
        self.parts['[Content_Types].xml']=_xml(ct)
        if self.numroot is not None:
            self.parts['word/numbering.xml']=_xml(self.numroot)
        self.parts['word/document.xml']=_xml(self.doc.element.body.getroottree().getroot())
        for pn,blob in self.media.items(): self.parts[pn]=blob
        os.makedirs(os.path.dirname(self.out_path),exist_ok=True)
        with zipfile.ZipFile(self.out_path,'w',zipfile.ZIP_DEFLATED) as out:
            for n,b in self.parts.items(): out.writestr(n,b)
        print(f'成稿: {self.out_path} ({os.path.getsize(self.out_path)/1024/1024:.1f}MB) 新媒{len(self.media)} 批注{len(self.comment_defs)}')

if __name__=='__main__':
    import sys
    base='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/样本'
    tag=sys.argv[1] if len(sys.argv)>1 else '包1'
    f=Filler3(base+f'/模板解压/技术模板/010-辅助监控平台+{tag}.docx', f'outputs/成稿_{tag}.docx')
    f.run('./模块库_demo')
