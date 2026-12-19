"""mcp_servers/search_server.py 单元测试。

覆盖：
- Bing 结果页 HTML 解析（标题/链接/摘要、max_results 截断、无关条目过滤）
- web_search 工具入口：成功返回 JSON、请求失败降级为空 JSON

运行：python -m unittest tests.test_search_server -v
"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_servers import search_server

SAMPLE_HTML = """
<html><body><ol id="b_results">
<li class="b_algo">
  <h2><a href="https://example.com/langchain">LangChain 入门教程</a></h2>
  <div class="b_caption"><p>这是一个关于 LangChain 框架的介绍文本。</p></div>
</li>
<li class="b_algo">
  <h2><a href="https://example.com/rag">RAG 是什么</a></h2>
  <div class="b_caption"><p>检索增强生成的详细说明。</p></div>
</li>
<li class="b_no">无关条目，不应被解析</li>
</ol></body></html>
"""


class TestParseBingHtml(unittest.TestCase):
    def test_extracts_title_link_snippet(self):
        results = search_server._parse_bing_html(SAMPLE_HTML, 5)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "LangChain 入门教程")
        self.assertEqual(results[0]["link"], "https://example.com/langchain")
        self.assertIn("介绍", results[0]["snippet"])
        self.assertEqual(results[1]["title"], "RAG 是什么")

    def test_respects_max_results(self):
        self.assertEqual(len(search_server._parse_bing_html(SAMPLE_HTML, 1)), 1)
        self.assertEqual(len(search_server._parse_bing_html(SAMPLE_HTML, 10)), 2)

    def test_empty_html_returns_empty(self):
        self.assertEqual(search_server._parse_bing_html("", 5), [])

    def test_missing_anchor_is_skipped(self):
        html = '<li class="b_algo"><div class="b_caption"><p>没有链接</p></div></li>'
        self.assertEqual(search_server._parse_bing_html(html, 5), [])


class TestWebSearchTool(unittest.TestCase):
    def test_tool_returns_json_on_success(self):
        with patch.object(search_server, "_bing_search", return_value=[{"title": "T", "link": "https://a.com", "snippet": "S"}]):
            payload = search_server.web_search("问题", 3)
        self.assertEqual(json.loads(payload), [{"title": "T", "link": "https://a.com", "snippet": "S"}])

    def test_tool_returns_empty_json_on_failure(self):
        with patch.object(search_server, "_bing_search", side_effect=RuntimeError("network")):
            payload = search_server.web_search("问题", 3)
        self.assertEqual(json.loads(payload), [])

    def test_tool_clamps_max_results(self):
        with patch.object(search_server, "_bing_search", return_value=[]) as mock_search:
            search_server.web_search("问题", 99)
            mock_search.assert_called_once_with("问题", 10)
            search_server.web_search("问题", 0)
            mock_search.assert_called_with("问题", 1)


if __name__ == "__main__":
    unittest.main()
