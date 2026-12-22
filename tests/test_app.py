"""app.py 单元测试。

覆盖：
- 配置加载与默认值
- OpenAI / HuggingFace 嵌入模型工厂
- UTF-8 文档加载
- docs 子目录递归加载
- 向量库重置
- 健康检查（_has_existing_db）
- RAG 链构建（API key 校验）

运行：python -m unittest tests.test_app -v
"""
import json
import os
import sys
import shutil
import tempfile
import unittest
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app


def _make_minimal_pdf(path: Path, text: str = "Hello PDF") -> None:
    """生成一个带文本层的最小合法 PDF，供 PyPDFLoader 提取文本。"""
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    body = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body.extend(f"{index} 0 obj\n".encode("ascii"))
        body.extend(obj)
        body.extend(b"\nendobj\n")
    xref_offset = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(bytes(body))


def _make_minimal_docx(path: Path, text: str) -> None:
    """生成一个最小 .docx 文件（仅含一段文本），供 Docx2txtLoader 提取。"""
    import zipfile

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body><w:p><w:r><w:t xml:space="preserve">'
        + text
        + "</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>",
        )
        archive.writestr("word/document.xml", document_xml)


class TestAppConfig(unittest.TestCase):
    """测试配置加载。"""

    def test_env_vars_have_defaults(self):
        self.assertTrue(len(app.CHAT_MODEL) > 0)
        self.assertIn(app.EMBEDDING_PROVIDER, ("openai", "huggingface"))

    def test_paths_defined(self):
        project_dir = Path(app.__file__).resolve().parent
        self.assertEqual(Path(app.DB_DIR), project_dir / "chroma_db")
        self.assertEqual(Path(app.DOCS_DIR), project_dir / "docs")

    def test_default_k(self):
        """默认值应可读且在合理范围。"""
        self.assertIsInstance(app.DEFAULT_K, int)
        self.assertGreaterEqual(app.DEFAULT_K, 1)

    def test_suggested_questions_are_available(self):
        """首次使用应提供非空、可展示的示例问题。"""
        questions = app.get_suggested_questions()
        self.assertIsInstance(questions, tuple)
        self.assertGreaterEqual(len(questions), 3)
        self.assertTrue(all(question.strip() for question in questions))
        self.assertEqual(len(questions), len(set(questions)))

    def test_openai_embedding_factory(self):
        """当 EMBEDDING_PROVIDER=openai 时，get_embedding_model 返回 OpenAIEmbeddings。

        注：直接 patch app.EMBEDDING_PROVIDER，避免 load_dotenv(override=True)
        在 reload 时被 .env 覆盖。
        """
        from langchain_openai import OpenAIEmbeddings
        with patch("app.EMBEDDING_PROVIDER", "openai"), \
             patch("app.EMBEDDING_MODEL", "text-embedding-ada-002"):
            emb = app.get_embedding_model()
            self.assertIsInstance(emb, OpenAIEmbeddings)

    @patch("langchain_huggingface.HuggingFaceEmbeddings")
    @patch("app.get_modelscope_model_path", return_value="C:/models/bge-small-zh-v1.5")
    def test_huggingface_embedding_factory(self, mock_model_path, mock_hf):
        """当 EMBEDDING_PROVIDER=huggingface 时，从 ModelScope 缓存加载本地模型。"""
        with patch("app.EMBEDDING_PROVIDER", "huggingface"):
            app.get_embedding_model()
            mock_hf.assert_called_once_with(model_name="C:/models/bge-small-zh-v1.5")
            mock_model_path.assert_called_once_with()

    def test_embedding_model_name_matches_provider(self):
        with patch("app.EMBEDDING_PROVIDER", "huggingface"):
            self.assertEqual(app.get_embedding_model_name(), app.MODELSCOPE_MODEL)

        with patch("app.EMBEDDING_PROVIDER", "openai"):
            self.assertEqual(app.get_embedding_model_name(), app.EMBEDDING_MODEL)

    def test_invalid_embedding_provider_fails_fast(self):
        with patch("app.EMBEDDING_PROVIDER", "invalid"):
            with self.assertRaisesRegex(ValueError, "EMBEDDING_PROVIDER"):
                app.get_embedding_model()


class TestDocumentLoading(unittest.TestCase):
    """测试文档加载与编码处理。"""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.md_path = Path(self.temp_dir) / "test_doc.md"
        self.md_path.write_text("# 标题\n这是一段中文测试文本。\n", encoding="utf-8")

    def _clean_dir(self):
        """清理 setUp 留下的 test_doc.md，避免污染后续测试。"""
        if self.md_path.exists():
            self.md_path.unlink()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_text_loader_utf8(self):
        """TextLoader 应支持 UTF-8 中文。"""
        from functools import partial
        from langchain_community.document_loaders import TextLoader

        loader = partial(TextLoader, encoding="utf-8")(str(self.md_path))
        docs = loader.load()
        self.assertEqual(len(docs), 1)
        self.assertIn("中文测试", docs[0].page_content)

    def test_recursive_loading(self):
        """_load_documents 应递归遍历子目录。"""
        self._clean_dir()  # 移除 setUp 留下的 test_doc.md
        from langchain_core.documents import Document
        import streamlit

        # 创建多级子目录
        temp_path = Path(self.temp_dir)
        sub_dir = temp_path / "tutorials" / "advanced"
        sub_dir.mkdir(parents=True)
        (temp_path / "top.md").write_text("# 顶层", encoding="utf-8")
        (sub_dir / "deep.md").write_text("# 深层", encoding="utf-8")

        # streamlit 的 st.error 在我们这里会被调用但不需要实际显示
        with patch("app.DOCS_DIR", str(self.temp_dir)), \
             patch("streamlit.error"), \
             patch("streamlit.stop"):
            docs, _stage1 = app._load_documents()
            # 应至少加载到 2 个文档
            self.assertEqual(len(docs), 2)
            # 验证 metadata 中包含相对路径（Windows 路径分隔符为 \\，用 os.sep 兼容）
            sep = os.sep
            sources = {d.metadata.get("source", "") for d in docs}
            self.assertTrue(any(s.endswith(f"top.md") for s in sources))
            self.assertTrue(any("tutorials" in s and "deep.md" in s for s in sources))

    def test_unsupported_files_skipped(self):
        """不支持的扩展名（.png/.csv 等）应被跳过，仅加载支持的格式。"""
        self._clean_dir()
        temp_path = Path(self.temp_dir)
        (temp_path / "image.png").write_bytes(b"\x89PNG")
        (temp_path / "notes.csv").write_text("a,b\n1,2", encoding="utf-8")
        (temp_path / "doc.md").write_text("# ok", encoding="utf-8")

        with patch("app.DOCS_DIR", str(self.temp_dir)), \
             patch("streamlit.error"), \
             patch("streamlit.stop"):
            docs, _stage1 = app._load_documents()
            self.assertEqual(len(docs), 1)

    @unittest.skipUnless(
        importlib.util.find_spec("pypdf") and importlib.util.find_spec("docx2txt"),
        "需要 pypdf 与 docx2txt 依赖",
    )
    def test_multi_format_loading(self):
        """PDF、Word（.docx）、纯文本应与 Markdown 一样被解析入库。"""
        self._clean_dir()
        temp_path = Path(self.temp_dir)
        (temp_path / "notes.txt").write_text("plain text 内容", encoding="utf-8")
        _make_minimal_pdf(temp_path / "resume.pdf", "Hello PDF")
        _make_minimal_docx(temp_path / "report.docx", "Word 文档内容")
        (temp_path / "doc.md").write_text("# ok", encoding="utf-8")

        with patch("app.DOCS_DIR", str(self.temp_dir)), \
             patch("streamlit.error"), \
             patch("streamlit.stop"):
            docs, _stage1 = app._load_documents()

        contents = "\n".join(d.page_content for d in docs)
        self.assertIn("plain text 内容", contents)
        self.assertIn("Hello PDF", contents)
        self.assertIn("Word 文档内容", contents)
        self.assertIn("# ok", contents)
        # metadata.source 应统一为相对路径，便于溯源
        sources = {d.metadata.get("source") for d in docs}
        self.assertIn("notes.txt", sources)
        self.assertIn("resume.pdf", sources)
        self.assertIn("report.docx", sources)

class TestDocumentUpload(unittest.TestCase):
    """测试在线上传文档的保存规则。"""

    class UploadedFile:
        def __init__(self, name, content):
            self.name = name
            self.content = content

        def getvalue(self):
            return self.content

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_save_uploaded_documents_preserves_content(self):
        uploads = [
            self.UploadedFile("guide.md", "# Guide".encode("utf-8")),
            self.UploadedFile("notes.md", "# Notes".encode("utf-8")),
        ]
        with patch("app.DOCS_DIR", self.temp_dir):
            saved_files = app.save_uploaded_documents(uploads)

        self.assertEqual(saved_files, ["guide.md", "notes.md"])
        self.assertEqual((Path(self.temp_dir) / "guide.md").read_text(encoding="utf-8"), "# Guide")

    def test_save_uploaded_documents_renames_duplicates_and_blocks_paths(self):
        (Path(self.temp_dir) / "guide.md").write_text("existing", encoding="utf-8")
        with patch("app.DOCS_DIR", self.temp_dir):
            saved_files = app.save_uploaded_documents([self.UploadedFile("../guide.md", b"new")])
            self.assertEqual(saved_files, ["guide_1.md"])
            with self.assertRaisesRegex(ValueError, "不支持"):
                app.save_uploaded_documents([self.UploadedFile("notes.csv", b"unsupported")])

        self.assertEqual((Path(self.temp_dir) / "guide.md").read_text(encoding="utf-8"), "existing")
        self.assertEqual((Path(self.temp_dir) / "guide_1.md").read_bytes(), b"new")


class TestVectorStoreReset(unittest.TestCase):
    """测试通过 Chroma API 重置向量库集合。"""

    def setUp(self):
        self.original_db_dir = app.DB_DIR
        self.temp_db = tempfile.mkdtemp()
        app.DB_DIR = self.temp_db

    def tearDown(self):
        shutil.rmtree(self.temp_db, ignore_errors=True)
        app.DB_DIR = self.original_db_dir

    def test_reset_vectorstore(self):
        """reset_vectorstore 应仅删除目标集合，保留 Chroma 数据目录。"""
        import chromadb

        client = chromadb.PersistentClient(path=app.DB_DIR)
        client.get_or_create_collection(app.VECTOR_COLLECTION_NAME)
        app.reset_vectorstore()
        self.assertTrue(Path(app.DB_DIR).exists())
        names = {collection.name for collection in client.list_collections()}
        self.assertNotIn(app.VECTOR_COLLECTION_NAME, names)

    def test_reset_vectorstore_nonexistent(self):
        """目录不存在时不应抛异常。"""
        shutil.rmtree(self.temp_db)
        app.reset_vectorstore()

    def test_reset_vectorstore_without_collection_does_nothing(self):
        """没有目标集合时不应尝试删除目录或抛错。"""
        app.reset_vectorstore()


class TestHasExistingDB(unittest.TestCase):
    """测试 _has_existing_db 健康检查。"""

    def setUp(self):
        self.original_db_dir = app.DB_DIR
        self.temp_db = tempfile.mkdtemp()
        app.DB_DIR = self.temp_db

    def tearDown(self):
        shutil.rmtree(self.temp_db, ignore_errors=True)
        app.DB_DIR = self.original_db_dir

    def test_empty_dir_returns_false(self):
        """空目录应返回 False。"""
        self.assertFalse(app._has_existing_db())

    def test_dir_with_only_files_returns_false(self):
        """仅有非 sqlite3 文件时应返回 False。"""
        (Path(self.temp_db) / "random.txt").write_text("junk")
        self.assertFalse(app._has_existing_db())

    def test_empty_chroma_returns_false(self):
        """只有 chroma.sqlite3 但 collection 为空时应返回 False。"""
        import chromadb
        client = chromadb.PersistentClient(path=self.temp_db)
        client.get_or_create_collection("langchain")
        self.assertFalse(app._has_existing_db())


class TestRAGChain(unittest.TestCase):
    """测试 RAG 链构建。"""

    def test_empty_api_key_blocks(self):
        """OPENAI_API_KEY 为空时应停止并报错。"""
        from unittest.mock import MagicMock

        with patch.object(app, "OPENAI_API_KEY", ""), \
             patch("streamlit.error") as mock_error, \
             patch("streamlit.stop", side_effect=SystemExit) as mock_stop:
            try:
                app.get_rag_chain(MagicMock(), app.DEFAULT_K)
                self.fail("expected SystemExit")
            except SystemExit:
                pass
            mock_error.assert_called_once()
            mock_stop.assert_called_once()

    def test_rag_chain_cache_varies_by_k(self):
        """不同 k 值必须创建不同的链（含不同检索配置），相同 k 命中缓存。"""
        class FakeVectorStore:
            pass

        vectorstore = FakeVectorStore()
        app.get_rag_chain.clear()
        self.addCleanup(app.get_rag_chain.clear)

        with patch.object(app, "OPENAI_API_KEY", "test-key"):
            chain_k2 = app.get_rag_chain(vectorstore, 2)
            chain_k8 = app.get_rag_chain(vectorstore, 8)
            chain_k2_again = app.get_rag_chain(vectorstore, 2)

        self.assertIsNot(chain_k2, chain_k8)
        self.assertIs(chain_k2, chain_k2_again)


class TestHistoryFormatting(unittest.TestCase):
    """测试会话内多轮记忆的历史格式化。"""

    def test_empty_history(self):
        self.assertEqual(app._format_history(None), "（无）")
        self.assertEqual(app._format_history([]), "（无）")

    def test_formats_roles(self):
        history = [
            {"role": "user", "content": "我叫小明"},
            {"role": "assistant", "content": "你好小明"},
        ]
        self.assertEqual(app._format_history(history), "用户：我叫小明\n助手：你好小明")

    def test_skips_invalid_and_empty(self):
        history = ["bad", {"role": "user", "content": "  "}, {"role": "user", "content": "有效内容"}]
        self.assertEqual(app._format_history(history), "用户：有效内容")

    def test_limits_message_count(self):
        history = [{"role": "user", "content": f"消息{i}"} for i in range(20)]
        text = app._format_history(history)
        self.assertNotIn("消息0", text)
        self.assertIn("消息19", text)
        self.assertEqual(len(text.split("\n")), app.HISTORY_MAX_MESSAGES)

    def test_truncates_long_message(self):
        long_content = "字" * (app.HISTORY_MAX_CHARS_PER_MESSAGE + 100)
        text = app._format_history([{"role": "user", "content": long_content}])
        self.assertLessEqual(len(text), app.HISTORY_MAX_CHARS_PER_MESSAGE + 10)
        self.assertTrue(text.endswith("…"))

    def test_normalize_chain_input_accepts_string(self):
        normalized = app._normalize_chain_input("问题")
        self.assertEqual(normalized["question"], "问题")
        self.assertEqual(normalized["history_text"], "（无）")

    def test_normalize_chain_input_with_history(self):
        normalized = app._normalize_chain_input({
            "question": "它是什么？",
            "history": [{"role": "user", "content": "介绍 Kotlin"}],
        })
        self.assertEqual(normalized["question"], "它是什么？")
        self.assertEqual(normalized["history_text"], "用户：介绍 Kotlin")


class TestSourceReferences(unittest.TestCase):
    """测试回答引用的来源信息。"""

    def test_source_references_include_source_and_chunk_number(self):
        from langchain_core.documents import Document

        class FakeVectorStore:
            def similarity_search_with_relevance_scores(self, query, k):
                self.query = query
                self.k = k
                return [
                    (Document(page_content="first", metadata={"source": "guide.md"}), 0.9),
                    (Document(page_content="second", metadata={"source": "notes.md"}), 0.8),
                ]

        vectorstore = FakeVectorStore()
        # 抑制检索日志写入（避免测试污染 reports/ 目录）
        with patch("app.retrieval.log_retrieval"):
            references = app.get_source_references(vectorstore, "如何优化性能？", 2)

        self.assertEqual(vectorstore.query, "如何优化性能？")
        self.assertEqual(vectorstore.k, max(2 * 2, 8))  # hybrid_search 内部按 k*2 召回
        self.assertEqual(
            references,
            [
                {"source": "guide.md", "chunk": "1"},
                {"source": "notes.md", "chunk": "2"},
            ],
        )


class TestNeedsWebSearch(unittest.TestCase):
    """测试知识库资料充分性判定。"""

    def _vectorstore(self, scored_docs):
        vectorstore = MagicMock()
        vectorstore.similarity_search_with_relevance_scores.return_value = scored_docs
        return vectorstore

    def test_high_score_does_not_search(self):
        """最高相似度达到阈值时应直接回答，不联网。"""
        vectorstore = self._vectorstore([(MagicMock(), 0.85), (MagicMock(), 0.6)])
        need_search, docs = app.needs_web_search(vectorstore, "问题", 3)
        self.assertFalse(need_search)
        self.assertEqual(len(docs), 2)

    def test_low_score_with_llm_no_searches(self):
        """低分且 LLM 认为资料不足时应联网搜索。"""
        vectorstore = self._vectorstore([(MagicMock(), 0.3)])
        with patch("app._llm_has_enough_context", return_value=False):
            need_search, _ = app.needs_web_search(vectorstore, "问题", 3)
        self.assertTrue(need_search)

    def test_low_score_with_llm_yes_does_not_search(self):
        """低分但 LLM 认为资料足够时不应联网。"""
        vectorstore = self._vectorstore([(MagicMock(), 0.3)])
        with patch("app._llm_has_enough_context", return_value=True):
            need_search, _ = app.needs_web_search(vectorstore, "问题", 3)
        self.assertFalse(need_search)

    def test_empty_results_searches(self):
        """检索结果为空时应联网搜索。"""
        vectorstore = self._vectorstore([])
        need_search, docs = app.needs_web_search(vectorstore, "问题", 3)
        self.assertTrue(need_search)
        self.assertEqual(docs, [])

    def test_llm_check_failure_is_conservative(self):
        """LLM 复核失败时应保守按资料足够处理，避免意外联网。"""
        vectorstore = self._vectorstore([(MagicMock(), 0.2)])
        with patch("app.OPENAI_API_KEY", "test-key"), \
             patch("langchain_openai.ChatOpenAI", side_effect=RuntimeError("network")):
            need_search, _ = app.needs_web_search(vectorstore, "问题", 3)
        self.assertFalse(need_search)

    def test_llm_check_without_key_is_conservative(self):
        """未配置 API key 时不应触发联网。"""
        vectorstore = self._vectorstore([(MagicMock(), 0.2)])
        with patch("app.OPENAI_API_KEY", ""):
            need_search, _ = app.needs_web_search(vectorstore, "问题", 3)
        self.assertFalse(need_search)


class TestPrepareAnswerContext(unittest.TestCase):
    """测试统一回答路径判定。"""

    def test_three_modes(self):
        vectorstore = MagicMock()
        with patch("app.needs_web_search", return_value=(False, [])):
            self.assertEqual(app.prepare_answer_context(vectorstore, "q", 3)["mode"], "rag")
        with patch("app.needs_web_search", return_value=(True, [])), \
             patch("app.WEB_SEARCH_ENABLED", True):
            self.assertEqual(app.prepare_answer_context(vectorstore, "q", 3)["mode"], "web")
        with patch("app.needs_web_search", return_value=(True, [])), \
             patch("app.WEB_SEARCH_ENABLED", False):
            self.assertEqual(app.prepare_answer_context(vectorstore, "q", 3)["mode"], "none")


class TestWebSearch(unittest.TestCase):
    """测试联网搜索与失败降级。"""

    class FakeMCPTool:
        name = "web_search"

        def __init__(self, payload):
            self.payload = payload

        async def ainvoke(self, args):
            return [{"type": "text", "text": json.dumps(self.payload, ensure_ascii=False)}]

    class FakeMCPClient:
        def __init__(self, tools, config=None, error=None):
            self._tools = tools
            self._error = error

        async def get_tools(self):
            if self._error is not None:
                raise self._error
            return self._tools

    def _patch_client(self, tools=None, error=None):
        client = self.FakeMCPClient(tools or [], error=error)
        return patch("langchain_mcp_adapters.client.MultiServerMCPClient", return_value=client)

    def test_web_search_uses_mcp_provider_by_default(self):
        """默认走 MCP 搜索实现。"""
        with patch("app._web_search_mcp", return_value=[{"title": "T", "link": "https://a.com", "snippet": "S"}]) as mock_mcp:
            results = app.web_search("问题")
        self.assertEqual(results[0]["title"], "T")
        mock_mcp.assert_called_once_with("问题", app.WEB_SEARCH_TOP_K)

    def test_web_search_duckduckgo_provider(self):
        """配置 duckduckgo 时走 DuckDuckGo 实现。"""
        with patch("app.WEB_SEARCH_PROVIDER", "duckduckgo"), \
             patch("app._web_search_duckduckgo", return_value=[]) as mock_ddg:
            app.web_search("问题")
        mock_ddg.assert_called_once()

    def test_web_search_mcp_success(self):
        """MCP 工具返回内容块列表时正确归一化。"""
        payload = [{"title": "标题", "link": "https://a.com", "snippet": "摘要"}]
        with self._patch_client(tools=[self.FakeMCPTool(payload)]):
            results = app._web_search_mcp("问题", 5)
        self.assertEqual(results, payload)

    def test_web_search_mcp_failure_returns_empty(self):
        """MCP 会话建立失败时应返回空列表。"""
        with self._patch_client(error=RuntimeError("stdio failed")):
            results = app._web_search_mcp("问题", 5)
        self.assertEqual(results, [])

    def test_web_search_mcp_without_tool_returns_empty(self):
        """服务器未暴露 web_search 工具时返回空列表。"""
        with self._patch_client(tools=[]):
            results = app._web_search_mcp("问题", 5)
        self.assertEqual(results, [])

    def test_web_search_mcp_missing_dependency_returns_empty(self):
        real_import = __import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("langchain_mcp_adapters"):
                raise ImportError("missing")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=fake_import):
            self.assertEqual(app._web_search_mcp("问题", 5), [])

    def test_normalize_search_results_shapes(self):
        """归一化应兼容内容块列表 / JSON 字符串 / 直接列表。"""
        items = [{"title": "T", "link": "https://a.com", "snippet": "S"}]
        self.assertEqual(app._normalize_search_results([{"type": "text", "text": json.dumps(items, ensure_ascii=False)}]), items)
        self.assertEqual(app._normalize_search_results(json.dumps(items, ensure_ascii=False)), items)
        self.assertEqual(app._normalize_search_results(items), items)
        self.assertEqual(app._normalize_search_results([{"type": "text", "text": "not json"}]), [])
        self.assertEqual(app._normalize_search_results("not json"), [])
        self.assertEqual(app._normalize_search_results(None), [])
        self.assertEqual(app._normalize_search_results([{"title": "B", "url": "https://b.com"}]), [{"title": "B", "link": "https://b.com", "snippet": ""}])


class TestWebResultSaving(unittest.TestCase):
    """测试联网问答写入知识库。"""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_save_writes_markdown_and_indexes(self):
        vectorstore = MagicMock()
        with patch("app.DOCS_DIR", self.temp_dir), \
             patch("app.WEB_SEARCH_SAVE_DIR", "联网搜索"), \
             patch("app.get_vectorstore", return_value=vectorstore):
            filename = app.save_web_result_to_knowledge_base(
                "什么是 RAG?",
                "答案是 X",
                [{"title": "T", "link": "https://a.com", "snippet": "S"}],
            )
        self.assertTrue(filename.startswith("2026-") or filename.startswith("20"))
        saved_path = Path(self.temp_dir) / "联网搜索" / filename
        self.assertTrue(saved_path.exists())
        content = saved_path.read_text(encoding="utf-8")
        self.assertIn("什么是 RAG", content)
        self.assertIn("答案是 X", content)
        self.assertIn("https://a.com", content)
        self.assertEqual(vectorstore.add_documents.call_count, 1)
        ids = vectorstore.add_documents.call_args.kwargs.get("ids")
        self.assertTrue(ids and all(str(item).startswith("web-") for item in ids))
        sources = {d.metadata.get("source") for d in vectorstore.add_documents.call_args.args[0]}
        self.assertTrue(all(str(s).startswith("联网搜索/") for s in sources))

    def test_save_dedup_same_question(self):
        vectorstore = MagicMock()
        with patch("app.DOCS_DIR", self.temp_dir), \
             patch("app.WEB_SEARCH_SAVE_DIR", "联网搜索"), \
             patch("app.get_vectorstore", return_value=vectorstore):
            first = app.save_web_result_to_knowledge_base("问题", "答案", [])
            second = app.save_web_result_to_knowledge_base("问题", "答案", [])
        self.assertEqual(first, second)
        self.assertEqual(vectorstore.add_documents.call_count, 1)
        self.assertEqual(len(list((Path(self.temp_dir) / "联网搜索").iterdir())), 1)

    def test_save_creates_vectorstore_when_missing(self):
        """知识库尚未建立时（get_vectorstore 抛 SystemExit）应兜底创建。"""
        with patch("app.DOCS_DIR", self.temp_dir), \
             patch("app.WEB_SEARCH_SAVE_DIR", "联网搜索"), \
             patch("app.get_vectorstore", side_effect=SystemExit), \
             patch("langchain_chroma.Chroma.from_documents", return_value=MagicMock()) as mock_from_docs, \
             patch("app.get_embedding_model", return_value=MagicMock()):
            filename = app.save_web_result_to_knowledge_base("问题", "答案", [])
        self.assertTrue(filename)
        mock_from_docs.assert_called_once()

    def test_question_slug_strips_illegal_chars(self):
        slug = app._question_slug('a/b\\c:d*e?f"g<h>i|j 空格')
        self.assertNotRegex(slug, r'[\\/:*?"<>|]')


if __name__ == "__main__":
    unittest.main()
