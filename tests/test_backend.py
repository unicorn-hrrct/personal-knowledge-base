"""FastAPI endpoint tests that avoid loading real embedding models."""
import json
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import backend


class TestBackend(unittest.TestCase):
    def test_health(self):
        with TestClient(backend.api) as client:
            response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


    def test_search_returns_references(self):
        vectorstore = MagicMock()
        search_result = {
            "query": "性能优化",
            "k": 4,
            "method": "hybrid(rrf)+rerank",
            "elapsed_ms": 12.3,
            "hits": [
                {
                    "content": "内容",
                    "source": "guide.md",
                    "metadata": {},
                    "score": 0.9,
                    "retrieval_score": 0.8,
                    "origin": "hybrid",
                }
            ],
        }
        with patch("backend._vectorstore", return_value=vectorstore), patch(
            "backend.rag.search_documents", return_value=search_result
        ) as mock_search:
            with TestClient(backend.api) as client:
                response = client.post(
                    "/api/search",
                    json={"query": "性能优化", "k": 4, "hybrid": False, "rerank": True, "extensions": ["md"]},
                )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["references"], [{"source": "guide.md", "chunk": "1"}])
        self.assertEqual(body["method"], "hybrid(rrf)+rerank")
        self.assertEqual(body["hits"][0]["source"], "guide.md")
        mock_search.assert_called_once_with(
            vectorstore, "性能优化", 4, hybrid=False, rerank=True, extensions=["md"]
        )


    def test_search_rejects_empty_query(self):
        with TestClient(backend.api) as client:
            response = client.post("/api/search", json={"query": "", "k": 3})
        self.assertEqual(response.status_code, 422)


class FakeStreamChain:
    """模拟流式回答链。"""

    def stream(self, question):
        yield "这是"
        yield "网络答案"


class TestWebSearchEndpoints(unittest.TestCase):
    """测试联网搜索相关端点。"""

    def _chat_events(self, client, question="问题", k=3, history=None):
        payload = {"question": question, "k": k}
        if history is not None:
            payload["history"] = history
        with client.stream("POST", "/api/chat", json=payload) as response:
            body = "".join(response.iter_text())
        return [json.loads(line[6:]) for line in body.strip().split("\n\n") if line.startswith("data: ")]

    def test_chat_passes_history_to_chain(self):
        """会话历史应随问题一起传给对话链（会话内多轮记忆）。"""
        recorded = {}

        class RecordingChain:
            def stream(self, payload):
                recorded["payload"] = payload
                yield "好的"

        vectorstore = MagicMock()
        history = [
            {"role": "user", "content": "介绍一下 Kotlin"},
            {"role": "assistant", "content": "Kotlin 是一门 JVM 语言"},
        ]
        with patch("backend._vectorstore", return_value=vectorstore), \
             patch("backend.rag.get_rag_chain", return_value=RecordingChain()), \
             patch("backend.rag.prepare_answer_context", return_value={"mode": "rag", "docs": []}), \
             patch("backend.rag.get_source_references", return_value=[]):
            with TestClient(backend.api) as client:
                events = self._chat_events(client, "它有什么特点？", history=history)

        self.assertIn("done", [event["type"] for event in events])
        self.assertEqual(recorded["payload"]["question"], "它有什么特点？")
        self.assertEqual(recorded["payload"]["history"], history)

    def test_chat_web_chain_receives_history(self):
        """联网回答链也应收到会话历史。"""
        vectorstore = MagicMock()
        history = [{"role": "user", "content": "前文"}]
        search_results = [{"title": "T", "link": "https://a.com", "snippet": "S"}]
        with patch("backend._vectorstore", return_value=vectorstore), \
             patch("backend.rag.get_rag_chain", return_value=FakeStreamChain()), \
             patch("backend.rag.prepare_answer_context", return_value={"mode": "web", "docs": []}), \
             patch("backend.rag.web_search", return_value=search_results), \
             patch("backend.rag.build_web_answer_chain", return_value=FakeStreamChain()) as mock_build:
            with TestClient(backend.api) as client:
                events = self._chat_events(client, "追问", history=history)

        mock_build.assert_called_once_with("追问", search_results, history)
        self.assertIn("web_result", [event["type"] for event in events])

    def test_chat_web_mode_emits_web_result(self):
        vectorstore = MagicMock()
        fake_chain = FakeStreamChain()
        with patch("backend._vectorstore", return_value=vectorstore), \
             patch("backend.rag.get_rag_chain", return_value=fake_chain), \
             patch("backend.rag.prepare_answer_context", return_value={"mode": "web", "docs": []}), \
             patch("backend.rag.web_search", return_value=[{"title": "T", "link": "https://a.com", "snippet": "S"}]), \
             patch("backend.rag.build_web_answer_chain", return_value=fake_chain):
            with TestClient(backend.api) as client:
                events = self._chat_events(client)

        types = [event["type"] for event in events]
        self.assertIn("web_result", types)
        self.assertNotIn("sources", types)
        self.assertIn("done", types)
        web_result = next(event for event in events if event["type"] == "web_result")
        self.assertEqual(web_result["question"], "问题")
        self.assertEqual(web_result["answer"], "这是网络答案")
        self.assertEqual(web_result["sources"][0]["link"], "https://a.com")
        statuses = [event["message"] for event in events if event["type"] == "status"]
        self.assertTrue(any("联网搜索" in message for message in statuses))

    def test_chat_web_fallback_when_search_empty(self):
        vectorstore = MagicMock()
        with patch("backend._vectorstore", return_value=vectorstore), \
             patch("backend.rag.get_rag_chain", return_value=FakeStreamChain()), \
             patch("backend.rag.prepare_answer_context", return_value={"mode": "web", "docs": []}), \
             patch("backend.rag.web_search", return_value=[]), \
             patch("backend.rag.get_source_references", return_value=[{"source": "guide.md", "chunk": "1"}]):
            with TestClient(backend.api) as client:
                events = self._chat_events(client)

        types = [event["type"] for event in events]
        self.assertNotIn("web_result", types)
        self.assertIn("sources", types)

    def test_chat_rag_mode_no_web_result(self):
        vectorstore = MagicMock()
        with patch("backend._vectorstore", return_value=vectorstore), \
             patch("backend.rag.get_rag_chain", return_value=FakeStreamChain()), \
             patch("backend.rag.prepare_answer_context", return_value={"mode": "rag", "docs": []}), \
             patch("backend.rag.get_source_references", return_value=[{"source": "guide.md", "chunk": "1"}]):
            with TestClient(backend.api) as client:
                events = self._chat_events(client)

        types = [event["type"] for event in events]
        self.assertNotIn("web_result", types)
        self.assertIn("sources", types)

    def test_save_web_result_endpoint(self):
        with patch("backend.rag.save_web_result_to_knowledge_base", return_value="2026-08-07-问题.md") as mock_save:
            with TestClient(backend.api) as client:
                response = client.post(
                    "/api/web-search/save",
                    json={"question": "问题", "answer": "答案", "sources": [{"title": "T", "link": "https://a.com"}]},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filename"], "2026-08-07-问题.md")
        mock_save.assert_called_once_with("问题", "答案", [{"title": "T", "link": "https://a.com"}])

    def test_save_web_result_rejects_missing_answer(self):
        with TestClient(backend.api) as client:
            response = client.post("/api/web-search/save", json={"question": "问题", "answer": ""})
        self.assertEqual(response.status_code, 422)

    def test_save_web_result_failure_returns_503(self):
        with patch("backend.rag.save_web_result_to_knowledge_base", side_effect=RuntimeError("disk full")):
            with TestClient(backend.api) as client:
                response = client.post(
                    "/api/web-search/save",
                    json={"question": "问题", "answer": "答案"},
                )
        self.assertEqual(response.status_code, 503)
        self.assertIn("disk full", response.json()["detail"])

    def test_status_includes_web_search_enabled(self):
        with patch("backend._vectorstore", return_value=MagicMock()), \
             patch("backend._document_paths", return_value=[]):
            with TestClient(backend.api) as client:
                response = client.get("/api/status")
        self.assertIn("web_search_enabled", response.json())

    def test_status_includes_supported_extensions(self):
        with patch("backend._vectorstore", return_value=MagicMock()), \
             patch("backend._document_paths", return_value=[]):
            with TestClient(backend.api) as client:
                response = client.get("/api/status")
        self.assertEqual(
            response.json()["supported_extensions"],
            sorted(backend.rag.SUPPORTED_DOCUMENT_EXTENSIONS),
        )
        self.assertIn(".pdf", response.json()["supported_extensions"])
        self.assertIn(".docx", response.json()["supported_extensions"])
        self.assertEqual(response.json()["web_search_enabled"], backend.rag.WEB_SEARCH_ENABLED)

    def test_web_search_endpoint_returns_results(self):
        """POST /api/web-search 应调用 MCP 搜索并返回结果列表。"""
        results = [{"title": "T", "link": "https://a.com", "snippet": "S"}]
        with patch("backend.rag.web_search", return_value=results) as mock_search:
            with TestClient(backend.api) as client:
                response = client.post("/api/web-search", json={"query": "nginx 502 排查"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["query"], "nginx 502 排查")
        self.assertEqual(response.json()["results"], results)
        mock_search.assert_called_once_with("nginx 502 排查")

    def test_web_search_endpoint_rejects_empty_query(self):
        with TestClient(backend.api) as client:
            response = client.post("/api/web-search", json={"query": ""})
        self.assertEqual(response.status_code, 422)

    def test_save_web_search_results_saves_to_knowledge_base(self):
        """MCP 搜索结果应格式化为 answer 文本并保存到知识库。"""
        results = [
            {"title": "Nginx 502 排查", "link": "https://a.com/1", "snippet": "检查后端进程"},
            {"title": "上游超时", "link": "https://a.com/2", "snippet": "调整 proxy_read_timeout"},
        ]
        with patch(
            "backend.rag.save_web_result_to_knowledge_base", return_value="2026-12-28-nginx.md"
        ) as mock_save:
            with TestClient(backend.api) as client:
                response = client.post(
                    "/api/web-search/save-results",
                    json={"query": "nginx 502 排查", "results": results},
                )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filename"], "2026-12-28-nginx.md")
        question, answer, sources = mock_save.call_args[0]
        self.assertEqual(question, "nginx 502 排查")
        self.assertIn("Nginx 502 排查", answer)
        self.assertIn("https://a.com/1", answer)
        self.assertIn("检查后端进程", answer)
        self.assertEqual(sources, results)

    def test_save_web_search_results_rejects_empty_results(self):
        with TestClient(backend.api) as client:
            response = client.post(
                "/api/web-search/save-results",
                json={"query": "nginx", "results": []},
            )
        self.assertEqual(response.status_code, 400)
