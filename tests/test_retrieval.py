"""retrieval.py 单元测试（纯标准库，无需项目依赖）。

运行：python -m unittest tests.test_retrieval -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import retrieval


class FakeDoc:
    """鸭子类型文档对象：page_content + metadata。"""

    def __init__(self, content, source):
        self.page_content = content
        self.metadata = {"source": source}


class FakeCollection:
    """Chroma collection 的最小鸭子类型替身。"""

    def __init__(self, docs):
        self.docs = docs  # [(content, source)]

    def get(self, include=None):
        return {
            "documents": [content for content, _source in self.docs],
            "metadatas": [{"source": source} for _content, source in self.docs],
        }


class FakeVectorstore:
    """向量库鸭子类型替身：按查询词重叠数打相似度分。"""

    def __init__(self, docs):
        self.docs = docs
        self._collection = FakeCollection(docs)

    def similarity_search_with_relevance_scores(self, query, k=4):
        query_tokens = set(retrieval.tokenize(query))
        scored = []
        for content, source in self.docs:
            overlap = len(query_tokens & set(retrieval.tokenize(content)))
            scored.append((FakeDoc(content, source), 0.5 + 0.1 * overlap))
        scored.sort(key=lambda pair: -pair[1])
        return scored[:k]


DOCS = [
    ("Android 性能优化建议", "10_performance.md"),
    ("Kotlin 协程基础语法", "02_kotlin_basics.md"),
    ("数据存储方案 Room 数据库", "07_data_storage.md"),
]


class TestTokenize(unittest.TestCase):
    def test_ascii_words_lowercased(self):
        self.assertEqual(retrieval.tokenize("Hello World 123"), ["hello", "world", "123"])

    def test_chinese_bigram(self):
        tokens = retrieval.tokenize("性能优化")
        self.assertIn("性能", tokens)
        self.assertIn("能优", tokens)
        self.assertIn("优化", tokens)

    def test_single_chinese_char(self):
        self.assertEqual(retrieval.tokenize("你"), ["你"])

    def test_mixed(self):
        self.assertEqual(retrieval.tokenize("Kotlin 协程"), ["kotlin", "协程"])

    def test_empty(self):
        self.assertEqual(retrieval.tokenize(""), [])


class TestBM25(unittest.TestCase):
    def test_relevant_doc_ranks_first(self):
        index = retrieval.BM25Index([content for content, _source in DOCS])
        ranked = index.search("性能优化", k=3)
        self.assertTrue(ranked)
        self.assertEqual(ranked[0][0], 0)
        self.assertGreater(ranked[0][1], 0)

    def test_english_query(self):
        index = retrieval.BM25Index(["android performance tuning", "kotlin coroutine basics"])
        ranked = index.search("performance", k=2)
        self.assertEqual(ranked[0][0], 0)

    def test_empty_corpus(self):
        index = retrieval.BM25Index([])
        self.assertEqual(index.search("query"), [])

    def test_k_truncation(self):
        index = retrieval.BM25Index([content for content, _source in DOCS])
        ranked = index.search("的", k=1)
        self.assertLessEqual(len(ranked), 1)


class TestRrfFuse(unittest.TestCase):
    def test_doc_in_both_lists_wins(self):
        fused = retrieval.rrf_fuse([[(0, 0.9)], [(0, 0.3), (1, 0.8)]])
        self.assertEqual(fused[0][0], 0)
        self.assertGreater(fused[0][1], fused[1][1])

    def test_empty_input(self):
        self.assertEqual(retrieval.rrf_fuse([]), [])


class TestHeuristicRerank(unittest.TestCase):
    def test_overlap_boosts_score(self):
        hits = [
            {"content": "Android 性能优化建议", "source": "10_performance.md", "score": 0.7, "retrieval_score": 0.7, "origin": "vector"},
            {"content": "无关内容", "source": "other.md", "score": 0.8, "retrieval_score": 0.8, "origin": "vector"},
        ]
        reranked = retrieval.heuristic_rerank(hits, "性能优化")
        self.assertEqual(reranked[0]["source"], "10_performance.md")
        self.assertGreater(reranked[0]["score"], reranked[0]["retrieval_score"])


class TestHybridSearch(unittest.TestCase):
    def test_vector_only(self):
        result = retrieval.hybrid_search(FakeVectorstore(DOCS), "性能优化", k=2, hybrid=False, rerank=False)
        self.assertEqual(result["method"], "vector")
        self.assertEqual(result["hits"][0]["source"], "10_performance.md")
        self.assertIn("score", result["hits"][0])

    def test_hybrid_fusion(self):
        result = retrieval.hybrid_search(FakeVectorstore(DOCS), "性能优化", k=2, hybrid=True, rerank=False)
        self.assertEqual(result["method"], "hybrid(rrf)")
        self.assertEqual(result["hits"][0]["source"], "10_performance.md")
        self.assertIn("retrieval_score", result["hits"][0])

    def test_rerank_applied(self):
        result = retrieval.hybrid_search(FakeVectorstore(DOCS), "性能优化", k=2, hybrid=True, rerank=True)
        self.assertIn("rerank", result["method"])

    def test_extension_filter(self):
        vs = FakeVectorstore(DOCS)
        result = retrieval.hybrid_search(vs, "性能优化", k=3, hybrid=False, rerank=False, extensions=["pdf"])
        self.assertEqual(result["hits"], [])
        result2 = retrieval.hybrid_search(vs, "性能优化", k=3, hybrid=False, rerank=False, extensions=["md"])
        self.assertEqual(len(result2["hits"]), 3)

    def test_hits_content_and_source(self):
        result = retrieval.hybrid_search(FakeVectorstore(DOCS), "数据存储", k=1, hybrid=True, rerank=False)
        hit = result["hits"][0]
        self.assertEqual(hit["source"], "07_data_storage.md")
        self.assertIn("数据存储", hit["content"])

    def test_hybrid_falls_back_to_vector_when_corpus_unavailable(self):
        """hybrid=True 但语料不可用（无 _collection）时应降级纯向量检索而非空结果。"""
        vs = FakeVectorstore(DOCS)
        vs._collection = None
        result = retrieval.hybrid_search(vs, "性能优化", k=2, hybrid=True, rerank=False)
        self.assertEqual(result["method"], "vector")
        self.assertEqual(result["hits"][0]["source"], "10_performance.md")
        self.assertEqual(len(result["hits"]), 2)

    def test_elapsed_ms_reported(self):
        result = retrieval.hybrid_search(FakeVectorstore(DOCS), "性能优化", k=1, hybrid=False, rerank=False)
        self.assertIn("elapsed_ms", result)
        self.assertGreaterEqual(result["elapsed_ms"], 0)

    def test_diversify_by_source_unit(self):
        hits = [
            {"source": "a.md", "score": 0.9},
            {"source": "a.md", "score": 0.8},
            {"source": "b.md", "score": 0.7},
        ]
        self.assertEqual(
            [h["source"] for h in retrieval.diversify_by_source(hits)],
            ["a.md", "b.md"],
        )
        self.assertEqual(len(retrieval.diversify_by_source(hits, 2)), 3)
        self.assertEqual(retrieval.diversify_by_source(hits, 0), hits)

    def test_hybrid_search_limits_same_source(self):
        """同一来源的多个片段不应占满 top-k（来源多样化）。"""
        docs = [
            ("Android 性能优化建议一", "10_performance.md"),
            ("Android 性能优化建议二", "10_performance.md"),
            ("Kotlin 协程基础语法", "02_kotlin_basics.md"),
        ]
        result = retrieval.hybrid_search(FakeVectorstore(docs), "性能优化", k=3, hybrid=True, rerank=False)
        sources = [hit["source"] for hit in result["hits"]]
        self.assertEqual(set(sources), {"10_performance.md", "02_kotlin_basics.md"})
        self.assertEqual(len(sources), len(set(sources)))

    def test_hybrid_search_auto_cap_scales_with_k(self):
        """max_per_source 为 None 时按 k 自适应：k=3 → 1 条/来源，k=6 → 3 条/来源。"""
        docs = [(f"性能优化建议{i}", "10_performance.md") for i in range(5)] + [("其他内容", "02_kotlin_basics.md")]
        vs = FakeVectorstore(docs)
        r3 = retrieval.hybrid_search(vs, "性能优化", k=3, hybrid=False, rerank=False)
        self.assertEqual(sum(1 for h in r3["hits"] if h["source"] == "10_performance.md"), 1)
        r6 = retrieval.hybrid_search(vs, "性能优化", k=6, hybrid=False, rerank=False)
        self.assertEqual(sum(1 for h in r6["hits"] if h["source"] == "10_performance.md"), 3)


class TestEvaluateRetrieval(unittest.TestCase):
    def test_metrics(self):
        vs = FakeVectorstore(DOCS)
        cases = [
            {"query": "性能优化", "relevant_sources": ["10_performance.md"]},
            {"query": "区块链", "relevant_sources": ["00_blockchain.md"]},
        ]
        result = retrieval.evaluate_retrieval(vs, cases, k=2, hybrid=False, rerank=False)
        metrics = result["metrics"]
        self.assertEqual(metrics["total_cases"], 2)
        self.assertEqual(metrics["hits"], 1)
        self.assertAlmostEqual(metrics["hit_rate@k"], 0.5)
        self.assertAlmostEqual(metrics["mrr@k"], 0.5)
        self.assertTrue(result["details"][0]["hit"])
        self.assertFalse(result["details"][1]["hit"])
        self.assertEqual(result["details"][0]["rank"], 1)

    def test_source_path_matching(self):
        self.assertTrue(retrieval._source_matches("sub/10_performance.md", ["10_performance.md"]))
        self.assertTrue(retrieval._source_matches("10_performance.md", ["sub/10_performance.md"]))
        self.assertFalse(retrieval._source_matches("10_performance.md", ["02_kotlin_basics.md"]))


class TestRetrievalLogs(unittest.TestCase):
    def setUp(self):
        # 隔离模块级全局状态：与 app.py 顶层 configure_log_dir 解耦，
        # 避免测试日志写入项目 reports/ 目录
        self._original_log_dir = retrieval._log_dir
        retrieval._log_dir = None

    def tearDown(self):
        retrieval._log_dir = self._original_log_dir

    def test_logs_newest_first(self):
        marker = "unique-query-标记-1"
        retrieval.log_retrieval({"query": marker, "k": 3, "method": "vector", "hits": 1, "elapsed_ms": 5.0})
        logs = retrieval.get_retrieval_logs(limit=10)
        self.assertEqual(logs[0]["query"], marker)
        self.assertIn("time", logs[0])

    def test_logs_persist_to_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            retrieval.configure_log_dir(Path(tmp))
            try:
                retrieval.log_retrieval({"query": "persist-me", "k": 3, "method": "vector", "hits": 1, "elapsed_ms": 5.0})
                log_file = Path(tmp) / "retrieval_log.jsonl"
                self.assertTrue(log_file.exists())
                self.assertIn("persist-me", log_file.read_text(encoding="utf-8"))
            finally:
                retrieval.configure_log_dir(None)


if __name__ == "__main__":
    unittest.main()
