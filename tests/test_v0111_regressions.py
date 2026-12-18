import sys
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.checker import check
from engine.core import heading_level, table_data_state, table_is_empty_format
from engine.filler3 import Filler3
from engine.matcher import detect_blank_leaves, match_modules, normalize_title
from engine.pipeline import preview


def _set_outline_level(paragraph, val):
    pPr = paragraph._p.get_or_add_pPr()
    for old in pPr.findall(qn('w:outlineLvl')):
        pPr.remove(old)
    outline = OxmlElement('w:outlineLvl')
    outline.set(qn('w:val'), str(val))
    pPr.append(outline)


def _append_nested_chapter(doc, title):
    doc.add_heading('三、技术文件', level=1)
    doc.add_heading('（二）专项响应文件', level=2)
    doc.add_heading(title, level=3)


class CheckerNestedRosterTests(unittest.TestCase):
    def test_roster_detects_nested_new_and_changed_children(self):
        with tempfile.TemporaryDirectory(prefix='roster-test-') as td:
            base = Path(td)
            tpl = base / 'template.docx'
            out = base / 'output.docx'
            report_md = base / 'report.md'
            report_json = base / 'report.json'

            d = Document()
            _append_nested_chapter(d, '主要技术人员、项目经理及其相关证书（如有）')
            d.add_heading('主要人员简历表-张三', level=4)
            d.add_heading('主要人员简历表-李四', level=4)
            d.add_heading('业绩文件', level=3)
            d.save(tpl)

            d = Document()
            _append_nested_chapter(d, '主要技术人员、项目经理及其相关证书（如有）')
            d.add_heading('主要人员简历表-张三', level=4)
            d.add_heading('主要人员简历表-王五', level=4)  # 同数量但发生更替
            d.add_heading('业绩文件', level=3)
            d.add_heading('新增业绩块-甲项目', level=4)
            d.save(out)

            result = check(str(tpl), str(out), str(report_md), str(report_json))
            roster = result['名单差异(需人工确认)']
            by_chapter = {normalize_title(x['chapter']): x for x in roster}

            tech_key = normalize_title('主要技术人员、项目经理及其相关证书（如有）')
            self.assertIn(tech_key, by_chapter)
            self.assertEqual(by_chapter[tech_key]['extra'], ['主要人员简历表-王五'])
            self.assertEqual(by_chapter[tech_key]['template_children'], 2)
            self.assertEqual(by_chapter[tech_key]['output_children'], 2)

            perf_key = normalize_title('业绩文件')
            self.assertIn(perf_key, by_chapter)
            self.assertEqual(by_chapter[perf_key]['extra'], ['新增业绩块-甲项目'])
            self.assertEqual(by_chapter[perf_key]['template_children'], 0)
            self.assertEqual(by_chapter[perf_key]['output_children'], 1)


class FillerHeadingShiftTests(unittest.TestCase):
    def test_outline_level_shift_and_missing_heading_style_fallback(self):
        with tempfile.TemporaryDirectory(prefix='heading-test-') as td:
            base = Path(td)
            tpl = base / 'template.docx'
            out = base / 'output.docx'

            d = Document()
            p_outline = d.add_paragraph('outline child')
            _set_outline_level(p_outline, 1)  # H2
            p_heading = d.add_heading('heading child', level=2)
            p_both = d.add_heading('both child', level=2)
            _set_outline_level(p_both, 1)
            p_ceil = d.add_paragraph('outline ceil')
            _set_outline_level(p_ceil, 8)
            p_floor = d.add_paragraph('outline floor')
            _set_outline_level(p_floor, 0)
            d.save(tpl)

            filler = Filler3(str(tpl), str(out))
            filler._heading_style_ids.pop(3, None)  # 模拟模板没有 H3 样式
            filler._heading_shift = 1
            filler._shift_headings([p_outline._p, p_heading._p, p_both._p, p_ceil._p])

            self.assertEqual(heading_level(Paragraph(p_outline._p, filler.doc)), 3)
            self.assertEqual(heading_level(Paragraph(p_heading._p, filler.doc)), 3)
            self.assertEqual(heading_level(Paragraph(p_both._p, filler.doc)), 3)
            self.assertEqual(heading_level(Paragraph(p_ceil._p, filler.doc)), 9)
            self.assertEqual(
                p_ceil._p.pPr.find(qn('w:outlineLvl')).get(qn('w:val')), '8'
            )

            filler._heading_shift = -3
            filler._shift_headings([p_floor._p])
            self.assertEqual(
                p_floor._p.pPr.find(qn('w:outlineLvl')).get(qn('w:val')), '0'
            )


class MatcherBoundaryTests(unittest.TestCase):
    def test_shell_does_not_skip_descendants_and_empty_manifest_is_safe(self):
        d = Document()
        d.add_heading('（二）专项投标文件', level=1)
        d.add_heading('业绩文件', level=2)
        d.add_heading('技术偏差表', level=2)
        blanks = detect_blank_leaves(d)
        titles = [x['title'] for x in blanks]
        self.assertIn('业绩文件', titles)
        self.assertNotIn('技术偏差表', titles)
        self.assertNotIn('（二）专项投标文件', titles)

        matched, unmatched = match_modules(blanks, [])
        self.assertEqual(matched, [])
        self.assertEqual(unmatched, blanks)
        self.assertIsNot(unmatched, blanks)


class TableDataStateTests(unittest.TestCase):
    def test_partial_rows_single_column_and_merged_notes(self):
        d = Document()

        single = d.add_table(rows=2, cols=1)
        single.cell(0, 0).text = '项目'
        single.cell(1, 0).text = '项目甲'
        self.assertEqual(table_data_state(single._tbl), (1, 1))
        self.assertFalse(table_is_empty_format(single._tbl))

        partial = d.add_table(rows=3, cols=2)
        partial.cell(0, 0).text = '序号'
        partial.cell(0, 1).text = '名称'
        partial.cell(2, 0).text = '1'
        # 第二行空、第三行只填一列，均属于数据行，其中只填一列的应计为 filled
        self.assertEqual(table_data_state(partial._tbl), (1, 2))
        self.assertFalse(table_is_empty_format(partial._tbl))

        merged = d.add_table(rows=3, cols=2)
        merged.cell(0, 0).text = '序号'
        merged.cell(0, 1).text = '名称'
        merged.cell(1, 0).merge(merged.cell(1, 1))
        merged.cell(1, 0).text = '编制说明'
        merged.cell(2, 0).text = '1'
        merged.cell(2, 1).text = '项目甲'
        self.assertEqual(table_data_state(merged._tbl), (1, 1))

        same_text = d.add_table(rows=3, cols=2)
        same_text.cell(0, 0).text = '列一'
        same_text.cell(0, 1).text = '列二'
        same_text.cell(1, 0).text = '说明'
        same_text.cell(1, 1).text = '说明'
        same_text.cell(2, 0).text = '1'
        same_text.cell(2, 1).text = '项目甲'
        self.assertEqual(table_data_state(same_text._tbl), (1, 1))

        empty_format = d.add_table(rows=3, cols=2)
        empty_format.cell(0, 0).text = '序号'
        empty_format.cell(0, 1).text = '名称'
        self.assertEqual(table_data_state(empty_format._tbl), (0, 2))
        self.assertTrue(table_is_empty_format(empty_format._tbl))


class PreviewBoundaryTests(unittest.TestCase):
    def test_preview_reports_unmatched_blank_paths_with_empty_manifest(self):
        with tempfile.TemporaryDirectory(prefix='preview-test-') as td:
            base = Path(td)
            template = base / 'template.docx'
            module_dir = base / 'modules'
            module_dir.mkdir()
            d = Document()
            _append_nested_chapter(d, '未匹配章节')
            d.save(template)
            result = preview(str(template), str(module_dir))
            self.assertEqual(result['blank_count'], 1)
            self.assertEqual(result['matched_count'], 0)
            self.assertEqual(result['unmatched_count'], 1)
            self.assertEqual(len(result['unmatched_blank']), 1)
            self.assertIn('未匹配章节', result['unmatched_blank'][0])

    def test_frontend_preview_lists_unmatched_and_invalidates_stale_state(self):
        fill = (ROOT / 'frontend/src/components/FillView.jsx').read_text(encoding='utf-8')
        css = (ROOT / 'frontend/src/App.css').read_text(encoding='utf-8')
        self.assertIn('item.unmatched_blank', fill)
        self.assertIn('template-unmatched', css)
        self.assertIn('previewSeq', fill)
        self.assertIn('previewKey.current !== key', fill)
        self.assertIn('setPreview(null)', fill)
        self.assertRegex(fill, r'\[source,\s*selected,\s*selectedModules\]')


if __name__ == '__main__':
    unittest.main()
