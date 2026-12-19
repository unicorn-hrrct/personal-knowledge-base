"""cleaning.py 单元测试（纯标准库，无需项目依赖）。

运行：python -m unittest tests.test_cleaning -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cleaning


class FakeDoc:
    """鸭子类型文档对象：只需 page_content 与 metadata。"""

    def __init__(self, content, source="doc.md"):
        self.page_content = content
        self.metadata = {"source": source}


class TestNormalizeText(unittest.TestCase):
    def test_halfwidth_conversion(self):
        # U+3002（。）不在全角 ASCII 区间（FF01-FF5E），仅转换该区间内的字符
        self.assertEqual(cleaning.normalize_text("ＡＢＣ１２３，。"), "ABC123,。")
        self.assertEqual(cleaning.normalize_text("全角空格\u3000变半角"), "全角空格 变半角")

    def test_whitespace_collapse(self):
        self.assertEqual(cleaning.normalize_text("hello   world\n\n\n\nnext"), "hello world\n\nnext")

    def test_chinese_quotes_preserved(self):
        self.assertEqual(cleaning.normalize_text("他说“你好”"), "他说“你好”")


class TestNoiseLines(unittest.TestCase):
    def test_decor_lines(self):
        self.assertTrue(cleaning._is_noise_line("--------"))
        self.assertTrue(cleaning._is_noise_line("======"))
        self.assertTrue(cleaning._is_noise_line("*****"))

    def test_page_numbers(self):
        self.assertTrue(cleaning._is_noise_line("12"))
        self.assertTrue(cleaning._is_noise_line("- 34 -"))
        self.assertTrue(cleaning._is_noise_line("第 5 页"))
        self.assertTrue(cleaning._is_noise_line("Page 3"))
        self.assertTrue(cleaning._is_noise_line("Page 3 of 10"))

    def test_toc_dotted_lines(self):
        self.assertTrue(cleaning._is_noise_line("1.1 概述 ........ 12"))
        self.assertTrue(cleaning._is_noise_line("目录 .... 3"))

    def test_content_lines_kept(self):
        self.assertFalse(cleaning._is_noise_line("Android 性能优化建议"))
        self.assertFalse(cleaning._is_noise_line("# 标题"))
        self.assertFalse(cleaning._is_noise_line("价格：12 元"))
        self.assertFalse(cleaning._is_noise_line("版本 2.0"))


class TestCleanLoadedDocuments(unittest.TestCase):
    def test_noise_lines_removed_and_stats(self):
        docs = [
            FakeDoc("标题\n--------\n正文内容一二三\n12\n结束", "guide.md"),
            FakeDoc("第 1 页\nKotlin 基础\n- 2 -", "kotlin.md"),
        ]
        cleaned, stats = cleaning.clean_loaded_documents(docs)
        self.assertEqual(cleaned[0].page_content, "标题\n正文内容一二三\n结束")
        self.assertEqual(cleaned[1].page_content, "Kotlin 基础")
        self.assertEqual(stats["noise_lines_removed"], 4)
        per = stats["per_source"]
        self.assertEqual(per["guide.md"]["noise_lines_removed"], 2)
        self.assertEqual(per["kotlin.md"]["noise_lines_removed"], 2)

    def test_original_chars_tracked(self):
        docs = [FakeDoc("ABCD", "a.md")]
        _cleaned, stats = cleaning.clean_loaded_documents(docs)
        self.assertEqual(stats["original_chars"], 4)
        self.assertEqual(stats["per_source"]["a.md"]["segments"], 1)

    def test_stats_grouped_by_source(self):
        docs = [FakeDoc("内容甲一二三", "a.md"), FakeDoc("内容乙一二三", "b.md")]
        _cleaned, stats = cleaning.clean_loaded_documents(docs)
        self.assertEqual(sorted(stats["per_source"]), ["a.md", "b.md"])
        self.assertEqual(stats["per_source"]["a.md"]["segments"], 1)


class TestFilterSplitDocuments(unittest.TestCase):
    def test_short_filtered(self):
        splits = [FakeDoc("这是足够长的内容片段用于测试清洗过滤逻辑", "a.md"), FakeDoc("短", "b.md")]
        kept, stats = cleaning.filter_split_documents(splits)
        self.assertEqual(len(kept), 1)
        self.assertEqual(stats["removed_short"], 1)
        self.assertEqual(stats["per_source"]["b.md"]["removed_short"], 1)

    def test_duplicates_removed_across_sources(self):
        content = "完全相同的段落内容用于去重测试"
        splits = [FakeDoc(content, "a.md"), FakeDoc(content, "b.md"), FakeDoc(content, "a.md")]
        kept, stats = cleaning.filter_split_documents(splits)
        self.assertEqual(len(kept), 1)
        self.assertEqual(stats["deduplicated"], 2)
        self.assertEqual(stats["per_source"]["a.md"]["deduplicated"], 1)
        self.assertEqual(stats["per_source"]["b.md"]["deduplicated"], 1)

    def test_min_chars_override(self):
        splits = [FakeDoc("一二三四五", "a.md")]
        kept, _stats = cleaning.filter_split_documents(splits, min_chars=3)
        self.assertEqual(len(kept), 1)
        kept2, _stats2 = cleaning.filter_split_documents(splits, min_chars=10)
        self.assertEqual(len(kept2), 0)

    def test_dedup_can_be_disabled(self):
        content = "完全相同的段落内容用于去重测试"
        splits = [FakeDoc(content, "a.md"), FakeDoc(content, "b.md")]
        kept, stats = cleaning.filter_split_documents(splits, deduplicate=False)
        self.assertEqual(len(kept), 2)
        self.assertEqual(stats["deduplicated"], 0)


class TestBuildReport(unittest.TestCase):
    def test_report_merge(self):
        stage1 = {
            "noise_lines_removed": 2,
            "original_chars": 100,
            "per_source": {"a.md": {"segments": 2, "noise_lines_removed": 2, "original_chars": 100}},
        }
        stage2 = {
            "removed_short": 1,
            "deduplicated": 0,
            "kept_chars": 80,
            "per_source": {"a.md": {"kept": 1, "removed_short": 1, "deduplicated": 0, "kept_chars": 80}},
        }
        report = cleaning.build_report(stage1, stage2)
        self.assertEqual(report.totals["documents"], 1)
        self.assertEqual(report.totals["loaded_segments"], 2)
        self.assertEqual(report.totals["kept_segments"], 1)
        self.assertEqual(report.totals["removed_noise_lines"], 2)
        self.assertEqual(report.totals["removed_short"], 1)
        self.assertEqual(report.documents[0].source, "a.md")
        self.assertEqual(report.documents[0].kept_segments, 1)

    def test_report_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage1 = {
                "noise_lines_removed": 0,
                "original_chars": 10,
                "per_source": {"a.md": {"segments": 1, "noise_lines_removed": 0, "original_chars": 10}},
            }
            stage2 = {
                "removed_short": 0,
                "deduplicated": 0,
                "kept_chars": 10,
                "per_source": {"a.md": {"kept": 1, "removed_short": 0, "deduplicated": 0, "kept_chars": 10}},
            }
            report = cleaning.build_report(stage1, stage2)
            path = Path(tmp) / "cleaning_report.json"
            cleaning.save_report(report, path)
            loaded = cleaning.load_report(path)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["totals"]["documents"], 1)
            self.assertEqual(loaded["documents"][0]["source"], "a.md")

    def test_load_missing_report(self):
        self.assertIsNone(cleaning.load_report(Path(tempfile.mkdtemp()) / "none.json"))


if __name__ == "__main__":
    unittest.main()
