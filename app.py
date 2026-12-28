import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import uuid
from datetime import datetime
from functools import partial
from html import escape
from pathlib import Path

# 必须在加载配置前读取环境变量
from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR / ".env", override=True)

import streamlit as st

# 文档清洗与检索服务（纯标准库实现，详见 cleaning.py / retrieval.py）
import cleaning
import ocr
import retrieval

# 注意：重型第三方库（langchain_* 子模块，本机实测单个导入需 7~13 秒）
# 一律在各自使用函数内延迟导入，以缩短后端启动时间。

# ================= 配置区域 =================
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_API_BASE = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-4o-mini")
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "openai").lower()
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
MODELSCOPE_MODEL = os.getenv("MODELSCOPE_MODEL", "AI-ModelScope/bge-small-zh-v1.5")
MODELSCOPE_CACHE_DIR = os.getenv("MODELSCOPE_CACHE_DIR", str(APP_DIR / "models"))

# 联网搜索配置（知识库资料不足时自动联网搜索）
WEB_SEARCH_ENABLED = os.getenv("WEB_SEARCH_ENABLED", "true").lower() in ("1", "true", "yes", "on")
WEB_SEARCH_THRESHOLD = float(os.getenv("WEB_SEARCH_THRESHOLD", "0.5"))
WEB_SEARCH_TOP_K = int(os.getenv("WEB_SEARCH_TOP_K", "5"))
WEB_SEARCH_SAVE_DIR = os.getenv("WEB_SEARCH_SAVE_DIR", "联网搜索")
# 搜索实现：mcp（默认，自建 Bing 搜索服务器）/ duckduckgo（部分网络不可达）
WEB_SEARCH_PROVIDER = os.getenv("WEB_SEARCH_PROVIDER", "mcp").lower()

DB_DIR = str(APP_DIR / "chroma_db")
DOCS_DIR = str(APP_DIR / "docs")

# 清洗报告与检索日志目录
REPORTS_DIR = APP_DIR / "reports"
CLEANING_REPORT_PATH = REPORTS_DIR / "cleaning_report.json"
retrieval.configure_log_dir(REPORTS_DIR)

# 默认检索的文档片段数（可在侧边栏调整）
DEFAULT_K = 3
# 支持的源文件格式：Markdown、纯文本、PDF、Word（.docx）
SUPPORTED_DOCUMENT_EXTENSIONS = {".md", ".txt", ".pdf", ".docx"}
VECTOR_COLLECTION_NAME = "langchain"

# 日志配置
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


def get_embedding_model_name() -> str:
    """返回当前嵌入提供商实际使用的模型名称。"""
    if EMBEDDING_PROVIDER == "huggingface":
        return MODELSCOPE_MODEL
    return EMBEDDING_MODEL


@st.cache_resource(show_spinner="正在从 ModelScope 准备本地嵌入模型...")
def get_modelscope_model_path() -> str:
    """从 ModelScope 下载模型，并返回可供 sentence-transformers 加载的本地目录。"""
    try:
        from modelscope import snapshot_download
    except ImportError as e:
        raise ImportError(
            "使用本地嵌入模型需要 modelscope，请执行: pip install -r requirements.txt"
        ) from e

    logger.info(f"从 ModelScope 准备本地嵌入模型: {MODELSCOPE_MODEL}")
    cache_dir = Path(MODELSCOPE_CACHE_DIR).expanduser().resolve()
    return snapshot_download(MODELSCOPE_MODEL, cache_dir=str(cache_dir))


def get_embedding_model():
    """根据环境变量选择并返回嵌入模型。"""
    if EMBEDDING_PROVIDER == "huggingface":
        from langchain_huggingface import HuggingFaceEmbeddings

        model_path = get_modelscope_model_path()
        logger.info(f"使用 ModelScope 本地嵌入模型: {MODELSCOPE_MODEL} ({model_path})")
        return HuggingFaceEmbeddings(model_name=model_path)

    if EMBEDDING_PROVIDER != "openai":
        raise ValueError(
            "EMBEDDING_PROVIDER 必须是 'openai' 或 'huggingface'，"
            f"当前值为: {EMBEDDING_PROVIDER!r}"
        )

    from langchain_openai import OpenAIEmbeddings

    logger.info(f"使用 OpenAI 兼容嵌入模型: {EMBEDDING_MODEL}")
    return OpenAIEmbeddings(
        model=EMBEDDING_MODEL,
        openai_api_base=OPENAI_API_BASE,
        openai_api_key=OPENAI_API_KEY,
    )


def reset_vectorstore():
    """通过 Chroma API 删除集合，避免 Windows 锁定索引文件。"""
    if not os.path.exists(DB_DIR):
        return

    import chromadb

    client = chromadb.PersistentClient(path=DB_DIR)
    collection_names = {collection.name for collection in client.list_collections()}
    if VECTOR_COLLECTION_NAME not in collection_names:
        return

    client.delete_collection(name=VECTOR_COLLECTION_NAME)
    logger.info(f"已删除旧的向量库集合: {VECTOR_COLLECTION_NAME}")


def _has_existing_db() -> bool:
    """检查本地是否已存在非空的 Chroma 数据库。"""
    if not os.path.exists(DB_DIR) or not os.listdir(DB_DIR):
        return False
    sqlite_path = os.path.join(DB_DIR, "chroma.sqlite3")
    if not os.path.isfile(sqlite_path):
        return False
    try:
        import chromadb
        client = chromadb.PersistentClient(path=DB_DIR)
        collection_names = {collection.name for collection in client.list_collections()}
        if VECTOR_COLLECTION_NAME not in collection_names:
            return False
        collection = client.get_collection(VECTOR_COLLECTION_NAME)
        return collection.count() > 0
    except Exception as e:
        logger.warning(f"检查 Chroma 数据库时出错: {e}")
        return False


def _document_loader_registry() -> dict:
    """按扩展名返回文档加载器工厂。

    仅在依赖可用时注册对应格式：缺少 pypdf 时跳过 PDF，
    缺少 docx2txt 时跳过 Word，同时输出明确的安装提示。
    """
    from langchain_community.document_loaders import TextLoader

    registry = {
        ".md": partial(TextLoader, encoding="utf-8"),
        ".txt": partial(TextLoader, encoding="utf-8"),
    }

    try:
        from langchain_community.document_loaders import PyPDFLoader
    except ImportError:
        logger.warning("未安装 pypdf，无法解析 PDF 文档。请执行: pip install pypdf")
    else:
        registry[".pdf"] = PyPDFLoader

    try:
        from langchain_community.document_loaders import Docx2txtLoader
    except ImportError:
        logger.warning("未安装 docx2txt，无法解析 Word 文档。请执行: pip install docx2txt")
    else:
        registry[".docx"] = Docx2txtLoader

    return registry


def _ocr_fallback_pdf(file_path: str, rel_path: str) -> list:
    """扫描版 PDF（无文本层）的 OCR 回退：依赖可用时识别文字，否则返回空列表。"""
    if not ocr.available():
        logger.info(f"{rel_path} 无文本层；未安装 OCR 依赖（pymupdf / rapidocr-onnxruntime），跳过")
        return []
    try:
        logger.info(f"{rel_path} 无文本层，正在进行 OCR 识别（扫描版 PDF 较慢，请稍候）...")
        documents = ocr.ocr_pdf_documents(file_path, source=rel_path)
        if documents:
            logger.info(f"OCR 识别完成: {rel_path}，共 {len(documents)} 页")
        return documents
    except Exception as error:  # noqa: BLE001 - OCR 失败不应阻断整库加载
        logger.warning(f"{rel_path} OCR 识别失败: {error}")
        return []


def _load_documents() -> list:
    """递归加载 docs/ 目录下所有支持的文档（Markdown/Word/PDF/纯文本，支持子目录）。"""
    loaders = _document_loader_registry()

    if not os.path.exists(DOCS_DIR):
        os.makedirs(DOCS_DIR, exist_ok=True)
        st.error(f"请创建 {DOCS_DIR} 文件夹并放入你的文档！")
        st.stop()

    docs = []
    skipped = []
    # os.walk 递归遍历所有子目录
    for root, _dirs, files in os.walk(DOCS_DIR):
        for filename in sorted(files):
            file_path = os.path.join(root, filename)
            ext = os.path.splitext(filename)[1].lower()
            if ext not in loaders:
                skipped.append(os.path.relpath(file_path, DOCS_DIR))
                continue
            try:
                loaded = loaders[ext](file_path).load()
                loaded = [document for document in loaded if document.page_content.strip()]
                # 在 metadata 中加入相对路径，便于溯源（覆盖加载器写入的绝对路径）
                rel_path = os.path.relpath(file_path, DOCS_DIR)
                if not loaded and ext == ".pdf":
                    # 扫描版 PDF（无文本层）尝试 OCR 识别
                    loaded = _ocr_fallback_pdf(file_path, rel_path)
                if not loaded:
                    logger.warning(f"未从 {rel_path} 提取到可切分文本")
                    continue
                for d in loaded:
                    d.metadata = d.metadata or {}
                    d.metadata["source"] = rel_path
                docs.extend(loaded)
                logger.info(
                    f"已加载 {rel_path}: {len(loaded)} 页/段，"
                    f"共 {sum(len(document.page_content) for document in loaded)} 个字符"
                )
            except Exception as e:
                logger.error(f"加载文件 {file_path} 失败: {e}")
                st.error(f"加载文件 {file_path} 失败: {e}")

    if skipped:
        logger.info(f"跳过 {len(skipped)} 个不支持的文件: {skipped[:5]}{'...' if len(skipped) > 5 else ''}")

    # 阶段一：行级清洗（文本规范化 + 噪声行过滤）
    docs, stage1 = cleaning.clean_loaded_documents(docs)
    logger.info(f"行级清洗完成：删除噪声行 {stage1['noise_lines_removed']} 处")
    return docs, stage1


def save_uploaded_documents(uploaded_files) -> list[str]:
    """将上传的支持文档保存到 docs/，避免覆盖已有文件。"""
    docs_path = Path(DOCS_DIR)
    docs_path.mkdir(parents=True, exist_ok=True)
    saved_files = []

    validated_files = []
    for uploaded_file in uploaded_files:
        # name may be supplied by an untrusted client; keep only the filename.
        original_name = Path(uploaded_file.name).name
        suffix = Path(original_name).suffix.lower()
        if not original_name or suffix not in SUPPORTED_DOCUMENT_EXTENSIONS:
            raise ValueError(f"不支持的文件类型: {uploaded_file.name}")
        validated_files.append((original_name, suffix, uploaded_file))

    for original_name, suffix, uploaded_file in validated_files:
        destination = docs_path / original_name
        counter = 1
        while destination.exists():
            destination = docs_path / f"{Path(original_name).stem}_{counter}{suffix}"
            counter += 1

        destination.write_bytes(uploaded_file.getvalue())
        saved_files.append(destination.name)

    return saved_files


@st.cache_resource(show_spinner="正在初始化知识库...")
def get_vectorstore():
    """加载或创建向量数据库（带健康检查）。"""
    from langchain_chroma import Chroma
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    embeddings = get_embedding_model()

    # 如果本地已有可用数据库，直接加载
    if _has_existing_db():
        try:
            logger.info("检测到已有可用数据库，正在加载...")
            return Chroma(
                collection_name=VECTOR_COLLECTION_NAME,
                persist_directory=DB_DIR,
                embedding_function=embeddings,
            )
        except Exception as e:
            logger.warning(f"加载旧数据库失败: {e}")
            reset_vectorstore()

    logger.info("首次运行或数据库无效，正在读取文档并生成向量...")

    docs, stage1 = _load_documents()
    if not docs:
        supported = "、".join(sorted(SUPPORTED_DOCUMENT_EXTENSIONS))
        st.error(f"未在 {DOCS_DIR} 中找到支持的文档（{supported}）。")
        st.stop()

    # 文本分割
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
    splits = text_splitter.split_documents(docs)
    # 阶段二：片段级清洗（短片段过滤 + 去重），并保存清洗报告
    splits, stage2 = cleaning.filter_split_documents(splits)
    cleaning.save_report(cleaning.build_report(stage1, stage2), CLEANING_REPORT_PATH)
    if not splits:
        st.error(
            "已读取文档但未生成可用文本片段，请确认文件内容不为空。"
            "注意：扫描版 PDF（无文本层）无法直接解析，请先做 OCR。"
        )
        st.stop()
    logger.info(f"共切分 {len(splits)} 个文本片段")

    # 存入 Chroma 并持久化到本地
    try:
        vectorstore = Chroma.from_documents(
            documents=splits,
            embedding=embeddings,
            collection_name=VECTOR_COLLECTION_NAME,
            persist_directory=DB_DIR,
        )
    except Exception as e:
        logger.exception("生成向量数据库失败")
        st.error(
            f"生成向量数据库失败: {e}\n\n"
            "常见原因：\n"
            "1. 嵌入模型名错误或无权限，请检查 .env 中的 EMBEDDING_MODEL；\n"
            "2. API Key / Base URL 配置错误；\n"
            "3. 若选择本地模型，请确保网络可访问 modelscope.cn，或已缓存模型文件。"
        )
        st.stop()

    # 健全性检查：确认数据真的写入了
    try:
        count = vectorstore._collection.count()
        if count == 0:
            raise RuntimeError("Chroma 集合创建成功但 0 条数据被写入。")
        logger.info(f"向量库已持久化，共 {count} 条记录")
    except Exception as e:
        logger.exception("向量库健康检查失败")
        st.error(f"向量库写入后健康检查失败: {e}\n请尝试点击侧边栏「重新加载知识库」。")
        st.stop()

    return vectorstore


def _hits_to_documents(hits: list[dict]) -> list:
    """将 retrieval.hybrid_search 的命中转换为 LangChain Document。"""
    from langchain_core.documents import Document

    return [
        Document(page_content=hit["content"], metadata={**hit["metadata"], "source": hit["source"]})
        for hit in hits
    ]


def _make_hybrid_retriever(vectorstore, k: int):
    """构建混合检索 Runnable（RunnableLambda 包装 hybrid_search）。

    链式管道中接收字符串或 {"query": ...} / {"question": ...} 字典，
    返回 Document 列表供 _format_docs 使用。
    """
    from langchain_core.runnables import RunnableLambda

    def _retrieve(query):
        if isinstance(query, dict):
            query = query.get("query") or query.get("question") or ""
        result = retrieval.hybrid_search(vectorstore, str(query), k)
        return _hits_to_documents(result["hits"])

    return RunnableLambda(_retrieve)


# 对话记忆：传给提示词的历史消息上限（防止 prompt 过长）
HISTORY_MAX_MESSAGES = 12
HISTORY_MAX_CHARS_PER_MESSAGE = 1000
HISTORY_MAX_TOTAL_CHARS = 4000


def _format_history(history) -> str:
    """把对话历史格式化为提示词文本。

    history: [{"role": "user"|"assistant", "content": "..."}]；
    只保留最近若干条并限制单条与总长度，空历史返回 "（无）"。
    """
    if not history:
        return "（无）"
    lines = []
    for item in list(history)[-HISTORY_MAX_MESSAGES:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "user"))
        content = str(item.get("content", "") or "").strip()
        if not content:
            continue
        if len(content) > HISTORY_MAX_CHARS_PER_MESSAGE:
            content = content[:HISTORY_MAX_CHARS_PER_MESSAGE] + "…"
        label = "用户" if role == "user" else "助手"
        lines.append(f"{label}：{content}")
    # 从最近的消息向前累加，超过总长度上限即截断
    kept = []
    total = 0
    for line in reversed(lines):
        if total + len(line) + 1 > HISTORY_MAX_TOTAL_CHARS:
            break
        kept.append(line)
        total += len(line) + 1
    return "\n".join(reversed(kept)) or "（无）"


def _normalize_chain_input(payload) -> dict:
    """统一对话链输入：接受字符串或 {"question", "history"} 字典。"""
    if isinstance(payload, str):
        payload = {"question": payload}
    if not isinstance(payload, dict):
        payload = {"question": str(payload)}
    return {
        "question": str(payload.get("question", "") or ""),
        "history_text": _format_history(payload.get("history")),
    }


@st.cache_resource(show_spinner="正在初始化对话链...")
def get_rag_chain(_vectorstore, k: int):
    """构建 RAG 对话链（支持会话内多轮记忆）。

    vectorstore 参数加下划线前缀以跳过 hash；k 保留在缓存键中，
    这样侧边栏调整检索数量后会构建对应的 retriever。
    链输入接受字符串或 {"question": ..., "history": [...]} 字典。
    """
    if not OPENAI_API_KEY:
        st.error("未配置 OPENAI_API_KEY，请在 .env 文件中设置。")
        st.stop()

    from langchain_openai import ChatOpenAI
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_core.runnables import RunnableLambda
    from langchain_core.output_parsers import StrOutputParser

    llm = ChatOpenAI(
        model=CHAT_MODEL,
        temperature=0,
        openai_api_base=OPENAI_API_BASE,
        openai_api_key=OPENAI_API_KEY,
        streaming=True,
        use_responses_api=False,  # 强制走 /chat/completions，兼容第三方 OpenAI 中转站
    )
    retriever = _make_hybrid_retriever(_vectorstore, k)

    template = """你是一个个人知识库助手。请严格基于以下【参考资料】回答用户问题。
如果资料中没有答案，请直说不知道，不要编造。
请结合【对话历史】理解用户问题的上下文（如“它/这个”等指代前文的内容）。

【对话历史】：
{history}

【参考资料】：
{context}

用户问题：{question}
"""
    prompt = ChatPromptTemplate.from_template(template)

    rag_chain = (
        RunnableLambda(_normalize_chain_input)
        | {
            "context": RunnableLambda(lambda data: data["question"]) | retriever | _format_docs,
            "question": RunnableLambda(lambda data: data["question"]),
            "history": RunnableLambda(lambda data: data["history_text"]),
        }
        | prompt
        | llm
        | StrOutputParser()
    )
    return rag_chain


def _format_docs(docs) -> str:
    """将检索片段格式化为提示词中的参考资料文本。"""
    return "\n\n".join(f"片段 {i+1}:\n{doc.page_content}" for i, doc in enumerate(docs))


# ================= 联网搜索 =================

def web_search(query: str, top_k: int | None = None) -> list[dict]:
    """通过网络搜索查询问题，返回 [{"title", "link", "snippet"}] 列表。

    按 WEB_SEARCH_PROVIDER 选择实现（默认 mcp：自建 Bing 搜索服务器；
    可选 duckduckgo）。搜索失败（依赖缺失、网络不可达、被限流等）时
    记录日志并返回空列表，由调用方降级为普通知识库回答。
    """
    limit = top_k or WEB_SEARCH_TOP_K
    if WEB_SEARCH_PROVIDER == "duckduckgo":
        return _web_search_duckduckgo(query, limit)
    return _web_search_mcp(query, limit)


def _web_search_mcp(query: str, limit: int) -> list[dict]:
    """通过自建 MCP 搜索服务器（Bing 网页版）搜索。

    MCP 工具无法跨事件循环复用，因此每次调用在独立的事件循环中
    完成「启动子进程 → 握手 → 调用 → 关闭」的完整生命周期。
    """
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except ImportError as error:
        logger.warning(f"MCP 搜索依赖不可用: {error}")
        return []

    config = {
        "search": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "mcp_servers.search_server"],
            "cwd": str(APP_DIR),
        }
    }

    async def _search_once():
        # 工具每次调用都会自动创建并关闭 MCP 会话，无需手动清理
        client = MultiServerMCPClient(config)
        tools = await client.get_tools()
        tool = next((item for item in tools if getattr(item, "name", "") == "web_search"), None)
        if tool is None:
            logger.warning("MCP 服务器未暴露 web_search 工具")
            return None
        return await tool.ainvoke({"query": query, "max_results": limit})

    try:
        raw = asyncio.run(_search_once())
    except Exception as error:
        logger.warning(f"MCP 搜索失败（{query[:50]}...）: {error}")
        return []
    return _normalize_search_results(raw)


def _normalize_search_results(raw) -> list[dict]:
    """兼容 MCP 工具的多种返回形状，统一为 [{title, link, snippet}]。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(raw, list):
        return []
    items = []
    for item in raw:
        if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
            try:
                parsed = json.loads(item["text"])
            except ValueError:
                continue
            if isinstance(parsed, list):
                items.extend(parsed)
            continue
        items.append(item)
    results = []
    for item in items:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "link": str(item.get("link") or item.get("url") or "").strip(),
                "snippet": str(item.get("snippet") or "").strip(),
            }
        )
    return results


def _web_search_duckduckgo(query: str, limit: int) -> list[dict]:
    """通过 DuckDuckGo 搜索（部分网络环境不可达，保留为可选项）。"""
    try:
        from langchain_community.utilities import DuckDuckGoSearchAPIWrapper
    except ImportError as error:
        logger.warning(f"联网搜索依赖不可用: {error}")
        return []

    wrapper = DuckDuckGoSearchAPIWrapper(max_results=limit)
    try:
        raw_results = wrapper.results(query, max_results=limit)
    except Exception as error:
        logger.warning(f"联网搜索失败（{query[:50]}...）: {error}")
        return []

    results = []
    for item in raw_results or []:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "link": str(item.get("link") or item.get("url") or "").strip(),
                "snippet": str(item.get("snippet") or item.get("body") or "").strip(),
            }
        )
    return results


def _llm_has_enough_context(docs, question: str) -> bool:
    """用 LLM 复核检索到的资料是否足以回答问题（避免相似度阈值误判）。

    返回 True 表示资料足够；判断失败时保守返回 True（走正常 RAG，不意外联网）。
    """
    if not OPENAI_API_KEY:
        return True
    try:
        from langchain_openai import ChatOpenAI
        from langchain_core.prompts import ChatPromptTemplate
        from langchain_core.output_parsers import StrOutputParser

        llm = ChatOpenAI(
            model=CHAT_MODEL,
            temperature=0,
            max_tokens=5,
            openai_api_base=OPENAI_API_BASE,
            openai_api_key=OPENAI_API_KEY,
            use_responses_api=False,  # 强制走 /chat/completions，兼容第三方 OpenAI 中转站
        )
        prompt = ChatPromptTemplate.from_template(
            "判断以下【参考资料】是否足以回答【用户问题】。\n"
            "若参考资料包含答案或足以推断出答案，只回答 YES；否则只回答 NO。\n\n"
            "【参考资料】：\n{context}\n\n【用户问题】：\n{question}"
        )
        chain = prompt | llm | StrOutputParser()
        verdict = chain.invoke({"context": _format_docs(docs), "question": question}).strip().upper()
        return verdict.startswith("YES")
    except Exception as error:
        logger.warning(f"资料充分性判断失败，按资料足够处理: {error}")
        return True


def needs_web_search(vectorstore, question: str, k: int) -> tuple[bool, list]:
    """判断知识库资料是否足以回答该问题。

    先用最高相似度分数与 WEB_SEARCH_THRESHOLD 比较快速判定；
    低于阈值时再由 LLM 复核一次，避免不同嵌入模型的分数分布差异导致误判。
    返回 (是否需要联网搜索, 检索到的文档列表)。
    """
    scored_docs = vectorstore.similarity_search_with_relevance_scores(question, k=k)
    docs = [doc for doc, _score in scored_docs]
    if not scored_docs:
        return True, docs
    top_score = max(score for _doc, score in scored_docs)
    if top_score >= WEB_SEARCH_THRESHOLD:
        return False, docs
    if _llm_has_enough_context(docs, question):
        return False, docs
    return True, docs


def prepare_answer_context(vectorstore, question: str, k: int) -> dict:
    """统一判定回答路径，供两个前端复用。

    返回 {"mode": "rag"|"web"|"none", "docs": [...]}
    - rag: 知识库资料足够，正常 RAG 回答
    - web: 资料不足且联网搜索已启用，走联网搜索
    - none: 资料不足但联网搜索未启用，正常 RAG（模型会直说不知道）
    """
    need_search, docs = needs_web_search(vectorstore, question, k)
    if not need_search:
        return {"mode": "rag", "docs": docs}
    if not WEB_SEARCH_ENABLED:
        return {"mode": "none", "docs": docs}
    return {"mode": "web", "docs": docs}


def build_web_answer_chain(question: str, search_results: list[dict], history=None):
    """构建基于网络搜索结果的流式回答链（可带对话历史）。"""
    from langchain_openai import ChatOpenAI
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_core.runnables import RunnablePassthrough
    from langchain_core.output_parsers import StrOutputParser

    llm = ChatOpenAI(
        model=CHAT_MODEL,
        temperature=0,
        openai_api_base=OPENAI_API_BASE,
        openai_api_key=OPENAI_API_KEY,
        streaming=True,
        use_responses_api=False,  # 强制走 /chat/completions，兼容第三方 OpenAI 中转站
    )
    template = """你是一个联网搜索助手。请根据以下【网络搜索结果】回答用户问题。
请结合【对话历史】理解用户问题的上下文。
回答时用自然语言说明答案来源，并附上对应链接。若搜索结果无法回答问题，请直说。

【对话历史】：
{history}

【网络搜索结果】：
{context}

用户问题：{question}
"""
    prompt = ChatPromptTemplate.from_template(template)
    history_text = _format_history(history)

    def format_results(results: list[dict]) -> str:
        blocks = []
        for index, item in enumerate(results, start=1):
            title = item.get("title") or "无标题"
            link = item.get("link", "")
            snippet = item.get("snippet", "")
            blocks.append(f"结果 {index}：{title}\n链接：{link}\n摘要：{snippet}")
        return "\n\n".join(blocks)

    chain = (
        {
            "context": lambda _input: format_results(search_results),
            "question": RunnablePassthrough(),
            "history": lambda _input: history_text,
        }
        | prompt
        | llm
        | StrOutputParser()
    )
    return chain


def save_web_result_to_knowledge_base(
    question: str, answer: str, sources: list[dict] | None = None
) -> str:
    """将一次联网问答保存为 Markdown 文档并增量写入向量库，返回文档名。

    重复保存防护：按问题生成稳定的文件名，文档已存在时直接返回，不做二次写入。
    """
    sources = sources or []
    save_dir = Path(DOCS_DIR) / WEB_SEARCH_SAVE_DIR
    save_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{datetime.now():%Y-%m-%d}-{_question_slug(question)}.md"
    destination = save_dir / filename
    if destination.exists():
        logger.info(f"联网问答已存在，跳过保存: {destination.name}")
        return destination.name

    destination.write_text(_build_web_result_markdown(question, answer, sources), encoding="utf-8")

    # 切分后增量写入向量库（稳定 id 防止重复写入）
    from langchain_chroma import Chroma
    from langchain_community.document_loaders import TextLoader
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    loader = TextLoader(str(destination), encoding="utf-8")
    splits = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50).split_documents(loader.load())
    for split in splits:
        split.metadata = split.metadata or {}
        split.metadata["source"] = f"{WEB_SEARCH_SAVE_DIR}/{destination.name}"
    if not splits:
        return destination.name
    try:
        vectorstore = get_vectorstore()
        ids = [
            f"web-{hashlib.md5((split.metadata['source'] + split.page_content).encode('utf-8')).hexdigest()}"
            for split in splits
        ]
        vectorstore.add_documents(splits, ids=ids)
    except SystemExit:
        # 知识库尚未建立：以本次文档创建向量库
        Chroma.from_documents(
            documents=splits,
            embedding=get_embedding_model(),
            collection_name=VECTOR_COLLECTION_NAME,
            persist_directory=DB_DIR,
        )
    except Exception as error:
        logger.exception(f"写入向量库失败（文档已保存）: {error}")
        raise
    return destination.name


def _question_slug(question: str, max_length: int = 30) -> str:
    """将问题转换为安全的文件名片段（去除 Windows 非法字符并截断）。"""
    slug = re.sub(r'[\\/:*?"<>|\s]+', "-", question).strip("-")
    return slug[:max_length] or "未命名问题"


def _build_web_result_markdown(question: str, answer: str, sources: list[dict]) -> str:
    """将联网问答组装为可入库的 Markdown 文档内容。"""
    lines = [
        f"# {question}",
        "",
        "> 本文由联网搜索自动生成，经用户确认后保存。",
        "",
        f"**问题**：{question}",
        "",
        "**回答**：",
        answer.strip(),
        "",
    ]
    if sources:
        lines.append("**参考链接**：")
        lines.append("")
        for index, item in enumerate(sources, start=1):
            link = item.get("link") or item.get("url", "")
            title = item.get("title") or link or f"来源 {index}"
            lines.append(f"{index}. [{title}]({link})" if link else f"{index}. {title}")
        lines.append("")
    lines.append(f"*保存时间：{datetime.now():%Y-%m-%d %H:%M}*")
    lines.append("")
    return "\n".join(lines)


def get_suggested_questions() -> tuple[str, ...]:
    """返回首次使用知识库时展示的示例提问。"""
    return (
        "Android 应用开发的核心组件有哪些？",
        "如何提升 Android 应用的性能？",
        "整理一下文档中的最佳实践。",
        "文档中有哪些值得优先实践的建议？",
    )


def get_document_paths() -> list[Path]:
    """返回当前知识库中可索引的文档路径。"""
    docs_path = Path(DOCS_DIR)
    if not docs_path.exists():
        return []
    return sorted(
        path for path in docs_path.rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_DOCUMENT_EXTENSIONS
    )


def get_source_references(vectorstore, question: str, k: int) -> list[dict[str, str]]:
    """检索回答对应的来源，用于在界面中展示可追溯引用（混合检索）。"""
    result = search_documents(vectorstore, question, k)
    references = []
    for index, hit in enumerate(result["hits"], start=1):
        source = str(hit.get("source") or "未命名文档")
        references.append({"source": source, "chunk": str(index)})
    return references


# ================= 检索服务（混合检索 / 评测 / 日志） =================

def search_documents(
    vectorstore,
    query: str,
    k: int = 3,
    *,
    hybrid: bool = True,
    rerank: bool = True,
    extensions: list[str] | None = None,
) -> dict:
    """混合检索封装：执行检索并写入检索日志。"""
    result = retrieval.hybrid_search(
        vectorstore, query, k, hybrid=hybrid, rerank=rerank, extensions=extensions
    )
    retrieval.log_retrieval(
        {
            "query": query,
            "k": k,
            "method": result["method"],
            "hits": len(result["hits"]),
            "elapsed_ms": result["elapsed_ms"],
            "hybrid": hybrid,
            "rerank": rerank,
            "extensions": list(extensions or []),
            "top_sources": [hit["source"] for hit in result["hits"]],
        }
    )
    return result


def evaluate_retrieval_cases(
    vectorstore, cases: list[dict], k: int = 3, *, hybrid: bool = True, rerank: bool = True
) -> dict:
    """对评测用例集运行检索评测（hit-rate@k / MRR@k）。"""
    return retrieval.evaluate_retrieval(vectorstore, cases, k=k, hybrid=hybrid, rerank=rerank)


def get_sample_eval_cases() -> list[dict]:
    """返回基于内置文档的样例评测集。"""
    return list(retrieval.SAMPLE_EVAL_CASES)


def get_retrieval_logs(limit: int = 50) -> list[dict]:
    """返回最近的检索日志（新→旧）。"""
    return retrieval.get_retrieval_logs(limit)


# ================= 清洗管理 =================

def get_cleaning_report() -> dict | None:
    """返回最近一次索引构建的清洗报告（未构建过时为 None）。"""
    return cleaning.load_report(CLEANING_REPORT_PATH)


def get_cleaning_rules() -> list[dict]:
    """返回清洗规则说明（供管理界面展示）。"""
    return [dict(rule) for rule in cleaning.CLEANING_RULES]


def invalidate_index():
    """使索引失效：清缓存、删除旧向量库，索引在下次请求时重建。"""
    get_vectorstore.clear()
    get_rag_chain.clear()
    reset_vectorstore()
    retrieval.clear_bm25_cache()


def reclean_documents():
    """重新清洗：失效索引并删除旧清洗报告，重建时生成新报告。"""
    invalidate_index()
    try:
        CLEANING_REPORT_PATH.unlink()
    except OSError:
        pass


def inject_app_styles(theme: str):
    """注入知识库产品界面的 token 化响应式样式。"""
    theme_tokens = """
        --kb-page: #f5f6f9;
        --kb-surface: #ffffff;
        --kb-surface-soft: #f1f2f7;
        --kb-surface-strong: #e7e9f2;
        --kb-text: #16181f;
        --kb-muted: #5d6472;
        --kb-border: #e3e6ef;
        --kb-primary: #4f46e5;
        --kb-primary-strong: #3f38c9;
        --kb-primary-soft: #edf0ff;
        --kb-success: #15803d;
        --kb-success-soft: #e8f6ec;
        --kb-user: #4f46e5;
        --kb-shadow: 0 1px 2px rgba(18, 22, 40, 0.05), 0 10px 28px rgba(18, 22, 40, 0.08);
        --kb-focus: rgba(79, 70, 229, 0.22);
        --kb-gradient: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
        --kb-glow: 0 4px 14px rgba(99, 102, 241, 0.32);
    """ if theme == "浅色" else """
        --kb-page: #0e1117;
        --kb-surface: #151a23;
        --kb-surface-soft: #1b212d;
        --kb-surface-strong: #232a38;
        --kb-text: #eef1f7;
        --kb-muted: #98a2b3;
        --kb-border: #252c3a;
        --kb-primary: #8b93f8;
        --kb-primary-strong: #aab2ff;
        --kb-primary-soft: #1e2540;
        --kb-success: #3ecf8e;
        --kb-success-soft: #102a1e;
        --kb-user: #5b5fe8;
        --kb-shadow: 0 1px 2px rgba(0, 0, 0, 0.4), 0 12px 32px rgba(0, 0, 0, 0.45);
        --kb-focus: rgba(139, 147, 248, 0.28);
        --kb-gradient: linear-gradient(135deg, #5b5fe8 0%, #8b5cf6 100%);
        --kb-glow: 0 4px 14px rgba(99, 102, 241, 0.35);
    """
    styles = """
        <style>
            :root {
                __THEME_TOKENS__
            }

            html, body, [class*="css"] {
                color: var(--kb-text);
                font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                -webkit-font-smoothing: antialiased;
            }

            /* 滚动条 */
            * { scrollbar-width: thin; scrollbar-color: var(--kb-border) transparent; }
            ::-webkit-scrollbar { width: 10px; height: 10px; }
            ::-webkit-scrollbar-thumb { background: var(--kb-border); border: 2px solid transparent; border-radius: 6px; background-clip: padding-box; }
            ::-webkit-scrollbar-thumb:hover { background: var(--kb-muted); background-clip: padding-box; }

            .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
                background: var(--kb-page);
            }

            [data-testid="stMainBlockContainer"] {
                max-width: 1240px;
                padding: 26px 32px 120px;
            }

            [data-testid="stSidebar"] {
                min-width: 250px;
                background: var(--kb-surface);
                border-right: 1px solid var(--kb-border);
            }

            [data-testid="stSidebar"] > div:first-child {
                padding: 20px 14px;
            }

            .kb-brand, .kb-header, .kb-status, .kb-reference-list, .kb-empty-icon {
                display: flex;
                align-items: center;
            }

            .kb-brand { gap: 10px; margin: 2px 4px 24px; }
            .kb-brand-mark, .kb-empty-icon {
                display: grid; place-items: center; flex: 0 0 auto;
                width: 34px; height: 34px; border-radius: 10px;
                background: var(--kb-gradient); color: #fff;
                box-shadow: var(--kb-glow);
            }
            .kb-brand b { display: block; color: var(--kb-text); font-size: 14px; line-height: 1.2; }
            .kb-brand span, .kb-label, .kb-meta, .kb-input-hint { color: var(--kb-muted); font-size: 11px; }
            .kb-label { margin: 20px 4px 8px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
            .kb-header { justify-content: space-between; gap: 20px; margin: 2px 0 22px; }
            .kb-header h1 { margin: 0 0 5px; color: var(--kb-text); font-size: 22px; letter-spacing: -.035em; }
            .kb-meta { margin: 0; }
            .kb-status { flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
            .kb-chip, .kb-reference {
                display: inline-flex; align-items: center; gap: 5px;
                padding: 6px 9px; border: 1px solid var(--kb-border);
                border-radius: 999px; color: var(--kb-muted); background: var(--kb-surface);
                font-size: 11px; white-space: nowrap;
            }
            .kb-chip.ready { color: var(--kb-success); border-color: var(--kb-success); background: var(--kb-success-soft); font-weight: 650; }
            .kb-panel { padding: 16px; background: var(--kb-surface); border: 1px solid var(--kb-border); border-radius: 16px; box-shadow: var(--kb-shadow); }
            .kb-panel-title { margin: 0 0 12px; color: var(--kb-text); font-size: 14px; font-weight: 700; }
            .kb-empty { padding: 44px 20px 30px; text-align: center; }
            .kb-empty-icon { width: 46px; height: 46px; margin: 0 auto 14px; }
            .kb-empty h2 { margin: 0 0 7px; color: var(--kb-text); font-size: 18px; letter-spacing: -.02em; }
            .kb-empty p { max-width: 460px; margin: 0 auto; color: var(--kb-muted); font-size: 13px; line-height: 1.65; }
            .kb-answer-label { margin: 0 0 8px; color: var(--kb-muted); font-size: 11px; font-weight: 650; }
            .kb-reference-list { flex-wrap: wrap; gap: 7px; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--kb-border); }
            .kb-reference { color: var(--kb-primary-strong); background: var(--kb-primary-soft); border-color: transparent; }
            .kb-input-hint { margin: 10px 5px 0; }

            [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3,
            [data-testid="stMainBlockContainer"] h1, [data-testid="stMainBlockContainer"] h2, [data-testid="stMainBlockContainer"] h3 {
                color: var(--kb-text);
            }

            [data-testid="stChatMessage"] {
                gap: 10px; margin: 12px 0; padding: 14px;
                background: var(--kb-surface);
                border: 1px solid var(--kb-border);
                border-radius: 14px; box-shadow: var(--kb-shadow);
                animation: kb-rise-in 220ms ease both;
            }
            @keyframes kb-rise-in { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
            [data-testid="stChatMessageAvatarUser"] { background: var(--kb-gradient) !important; box-shadow: var(--kb-glow); }
            [data-testid="stChatMessageAvatarAssistant"] { background: var(--kb-primary-soft) !important; color: var(--kb-primary-strong) !important; }
            [data-testid="stChatInput"] textarea, [data-testid="stChatInput"] input, [data-baseweb="select"] > div {
                background: var(--kb-surface) !important;
                color: var(--kb-text) !important;
                border: 1px solid var(--kb-border) !important;
                border-radius: 10px !important;
                box-shadow: var(--kb-shadow);
            }
            [data-testid="stChatInput"] textarea:focus, [data-testid="stChatInput"] input:focus {
                border-color: var(--kb-primary) !important;
                box-shadow: 0 0 0 3px var(--kb-focus) !important;
            }
            button:focus-visible, input:focus-visible, textarea:focus-visible {
                outline: 3px solid var(--kb-focus) !important;
                outline-offset: 2px;
            }
            [data-testid="stChatInputSubmitButton"], [data-testid="stChatInput"] button, .stButton > button[kind="primary"] {
                background: var(--kb-gradient) !important;
                color: #ffffff !important;
                border: none !important;
                box-shadow: var(--kb-glow);
                transition: filter 140ms ease, transform 140ms ease;
            }
            [data-testid="stChatInputSubmitButton"]:hover, .stButton > button[kind="primary"]:hover {
                filter: saturate(1.1) brightness(1.05);
                transform: translateY(-1px);
            }
            .stButton > button {
                min-height: 42px; color: var(--kb-text);
                background: var(--kb-surface);
                border: 1px solid var(--kb-border);
                border-radius: 10px; font-weight: 600;
                transition: background-color 180ms ease, border-color 180ms ease;
            }
            .stButton > button:hover {
                background: var(--kb-primary-soft);
                border-color: var(--kb-primary);
            }
            [data-testid="stSlider"] [role="slider"] { background: var(--kb-primary); border-color: var(--kb-primary); }
            [data-testid="stAlert"] { border-radius: 10px; }
            @media (max-width: 768px) {
                [data-testid="stMainBlockContainer"] { padding: 18px 16px 105px; }
                .kb-header { align-items: flex-start; flex-direction: column; gap: 12px; }
                .kb-status { justify-content: flex-start; }
            }
            @media (prefers-reduced-motion: reduce) { *, *::before, *::after {
                    scroll-behavior: auto !important;
                    transition-duration: 0.01ms !important;
                    animation-duration: 0.01ms !important;
                    animation-iteration-count: 1 !important;
            } }
        </style>
        """
    st.markdown(styles.replace("__THEME_TOKENS__", theme_tokens), unsafe_allow_html=True)


def run_app():
    """运行 Streamlit Web 应用。"""
    st.set_page_config(
        page_title="我的个人知识库",
        page_icon=":material/library_books:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    for key, value in {
        "messages": [],
        "pending_prompt": None,
        "active_view": "对话",
        "theme": "深色",
        "rerank_enabled": True,
        "library_notice": "索引正常",
    }.items():
        st.session_state.setdefault(key, value)

    inject_app_styles(st.session_state.theme)
    document_paths = get_document_paths()
    document_count = len(document_paths)

    with st.sidebar:
        st.markdown(
            """
            <div class="kb-brand">
                <div class="kb-brand-mark">:material/auto_stories:</div>
                <div><b>Knowledge Base</b><span>个人知识库</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        navigation = st.radio(
            "主导航",
            ["对话", "文档库", "检索测试", "设置"],
            key="active_view",
            label_visibility="collapsed",
            format_func=lambda item: {
                "对话": ":material/chat:  对话",
                "文档库": ":material/folder_open:  文档库",
                "检索测试": ":material/manage_search:  检索测试",
                "设置": ":material/settings:  设置",
            }[item],
        )
        st.markdown('<p class="kb-label">模型配置</p>', unsafe_allow_html=True)
        chat_model = st.selectbox(
            "对话模型",
            [CHAT_MODEL, "gpt-5.6-mini", "gpt-5.2-pro"],
            key="selected_chat_model",
        )
        embedding_options = [get_embedding_model_name(), "bge-large-zh-v1.5", "m3e-base"]
        st.selectbox("嵌入模型", list(dict.fromkeys(embedding_options)), key="selected_embedding_model")
        st.selectbox(
            "嵌入提供商",
            ["HuggingFace", "ModelScope", "OpenAI"],
            index=1 if EMBEDDING_PROVIDER == "huggingface" else 2,
            key="selected_embedding_provider",
        )
        st.markdown('<p class="kb-label">检索参数</p>', unsafe_allow_html=True)
        k = st.slider(
            "检索片段数",
            min_value=1,
            max_value=20,
            value=DEFAULT_K,
            key="retrieval_k",
            help="每次检索时从向量库返回的相关文档片段数量。",
        )
        st.toggle("重排序 (Rerank)", key="rerank_enabled")
        st.caption("已开启" if st.session_state.rerank_enabled else "已关闭")
        st.caption(f"联网搜索：{'已开启' if WEB_SEARCH_ENABLED else '已关闭'}" + (f"（阈值 {WEB_SEARCH_THRESHOLD}）" if WEB_SEARCH_ENABLED else ""))
        st.markdown('<p class="kb-label">知识库维护</p>', unsafe_allow_html=True)
        uploaded_files = st.file_uploader(
            "批量导入文档",
            type=sorted(extension.lstrip(".") for extension in SUPPORTED_DOCUMENT_EXTENSIONS),
            accept_multiple_files=True,
            key="sidebar_upload",
        )
        if st.button("导入并更新索引", icon=":material/upload_file:", type="primary", disabled=not uploaded_files):
            with st.status("正在导入并重建索引...", expanded=False) as status:
                try:
                    saved_files = save_uploaded_documents(uploaded_files)
                    invalidate_index()
                except (OSError, ValueError) as error:
                    logger.exception("导入文档失败")
                    status.update(label="导入失败", state="error")
                    st.error(f"导入文档失败: {error}")
                else:
                    st.session_state.library_notice = f"已导入 {len(saved_files)} 个新文档"
                    status.update(label="导入完成，索引将按需重建", state="complete")
                    st.rerun()
        if st.button("重新加载知识库", icon=":material/refresh:"):
            with st.status("正在重建索引...", expanded=False) as status:
                try:
                    invalidate_index()
                except Exception as error:
                    logger.exception("清理向量库失败")
                    status.update(label="索引重建失败", state="error")
                    st.error(f"无法重新加载知识库: {error}")
                else:
                    st.session_state.library_notice = "索引已刷新"
                    status.update(label="索引已刷新", state="complete")
                    st.rerun()
        st.markdown(f'<p class="kb-label">状态</p><div class="kb-chip ready">:material/check_circle: {escape(st.session_state.library_notice)}</div>', unsafe_allow_html=True)
        if st.selectbox("主题", ["深色", "浅色"], key="theme") != st.session_state.theme:
            st.rerun()

    # 加载数据库和链
    try:
        vs = get_vectorstore()
        chain = get_rag_chain(vs, k)
    except Exception as e:
        logger.exception("初始化失败")
        st.error(f"初始化失败: {e}")
        st.stop()

    chunk_count = vs._collection.count()
    st.markdown(
        f"""
        <header class="kb-header">
            <div><h1>我的个人知识库</h1><p class="kb-meta">{document_count} 份文档 · {chunk_count} 个片段 · 已准备就绪</p></div>
            <div class="kb-status"><span class="kb-chip">:material/smart_toy: {escape(chat_model)}</span><span class="kb-chip ready">:material/verified: RAG 就绪</span></div>
        </header>
        """,
        unsafe_allow_html=True,
    )

    if navigation == "文档库":
        st.markdown('<section class="kb-panel"><p class="kb-panel-title">已导入文档</p>', unsafe_allow_html=True)
        if document_paths:
            for path in document_paths:
                st.markdown(f":material/description:  **{escape(path.relative_to(DOCS_DIR).as_posix())}**")
        else:
            st.caption("尚未导入文档。请使用左侧的批量导入功能添加资料。")
        st.markdown("</section>", unsafe_allow_html=True)
        return
    if navigation == "检索测试":
        st.markdown('<section class="kb-panel"><p class="kb-panel-title">检索测试</p>', unsafe_allow_html=True)
        test_query = st.text_input("输入查询", placeholder="例如：文档中的性能优化建议是什么？")
        if test_query:
            references = get_source_references(vs, test_query, k)
            st.caption(f"已检索 {len(references)} 个片段" + ("，已启用重排序。" if st.session_state.rerank_enabled else "。"))
            if references:
                st.markdown("<div class=\"kb-reference-list\">" + "".join(f"<span class=\"kb-reference\">:material/attach_file: {escape(item['source'])} · 片段 {item['chunk']}</span>" for item in references) + "</div>", unsafe_allow_html=True)
            else:
                st.info("未检索到相关片段，请尝试更具体的描述。", icon=":material/search_off:")
        st.markdown("</section>", unsafe_allow_html=True)
        return
    if navigation == "设置":
        st.markdown('<section class="kb-panel"><p class="kb-panel-title">当前会话设置</p>', unsafe_allow_html=True)
        st.caption("模型选择仅用于本次界面演示。实际模型与提供商配置由 `.env` 文件控制，修改后需重启 Streamlit 服务。")
        st.markdown("</section>", unsafe_allow_html=True)
        return

    # 显示历史对话或首次使用引导
    if not st.session_state.messages:
        st.markdown(
            """
            <section class="kb-panel kb-empty">
                <div class="kb-empty-icon">:material/menu_book:</div>
                <h2>从你的资料开始提问</h2>
                <p>我会从已索引的资料中检索答案，并在每次回答下方保留可追溯的来源引用。</p>
            </section>
            """,
            unsafe_allow_html=True,
        )
        suggestion_columns = st.columns(2)
        for column, question in zip(suggestion_columns, get_suggested_questions()):
            with column:
                if st.button(question, key=f"suggestion-{question}"):
                    st.session_state.pending_prompt = question
                    st.rerun()

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"], avatar=":material/account_circle:" if msg["role"] == "user" else ":material/auto_awesome:"):
            if msg["role"] == "assistant":
                st.markdown('<p class="kb-answer-label">知识库助手 · 已完成检索</p>', unsafe_allow_html=True)
            st.markdown(msg["content"])
            if msg.get("references"):
                st.markdown("<div class=\"kb-reference-list\">" + "".join(f"<span class=\"kb-reference\">:material/attach_file: {escape(item['source'])} · 片段 {item['chunk']}</span>" for item in msg["references"]) + "</div>", unsafe_allow_html=True)
            if msg.get("from_web"):
                if msg.get("sources"):
                    links = "".join(
                        f"<a class=\"kb-reference\" href=\"{escape(item.get('link', ''))}\" target=\"_blank\" rel=\"noopener\">{escape(item.get('title') or item.get('link') or f'来源 {index}')}</a>"
                        for index, item in enumerate(msg["sources"], start=1)
                    )
                    st.markdown(f'<p class="kb-answer-label">来源：网络搜索</p><div class="kb-reference-list">{links}</div>', unsafe_allow_html=True)
                if msg.get("saved"):
                    st.caption(f":material/check_circle: 已保存到知识库：{escape(msg['saved_filename'])}")
                else:
                    if st.button("保存到知识库", key=f"save-web-{msg['id']}", icon=":material/save:"):
                        try:
                            filename = save_web_result_to_knowledge_base(msg["question"], msg["content"], msg.get("sources", []))
                            msg["saved"] = True
                            msg["saved_filename"] = filename
                            st.session_state.library_notice = f"已保存：{filename}"
                            st.rerun()
                        except Exception as error:
                            logger.exception("保存联网问答失败")
                            st.error(f"保存失败：{error}")

    pending_prompt = st.session_state.pop("pending_prompt", None)
    typed_prompt = st.chat_input("问我任何关于你文档里的问题…", submit_mode="disable")
    prompt = typed_prompt or pending_prompt

    st.markdown(f'<p class="kb-input-hint">检索 {k} 个片段 · {escape(st.session_state.selected_embedding_model)} · {document_count} 份文档</p>', unsafe_allow_html=True)

    if prompt:
        history = list(st.session_state.messages)
        st.chat_message("user", avatar=":material/account_circle:").markdown(prompt)
        st.session_state.messages.append({"role": "user", "content": prompt})

        with st.chat_message("assistant", avatar=":material/auto_awesome:"):
            st.markdown(f'<p class="kb-answer-label">知识库助手 · 正在检索 {k} 个片段...</p>', unsafe_allow_html=True)
            references = []
            web_sources = []
            from_web = False
            try:
                context = prepare_answer_context(vs, prompt, k)
                if context["mode"] == "web":
                    st.markdown('<p class="kb-answer-label">知识库未找到足够资料，正在联网搜索...</p>', unsafe_allow_html=True)
                    web_sources = web_search(prompt)
                    if web_sources:
                        st.markdown('<p class="kb-answer-label">正在基于网络搜索结果生成回答...</p>', unsafe_allow_html=True)
                        response = st.write_stream(build_web_answer_chain(prompt, web_sources, history).stream(prompt))
                        from_web = True
                    else:
                        logger.warning("联网搜索无结果，降级为知识库回答")
                        response = st.write_stream(chain.stream({"question": prompt, "history": history}))
                        references = get_source_references(vs, prompt, k)
                else:
                    response = st.write_stream(chain.stream({"question": prompt, "history": history}))
                    references = get_source_references(vs, prompt, k)
                if references:
                    st.markdown("<div class=\"kb-reference-list\">" + "".join(f"<span class=\"kb-reference\">:material/attach_file: {escape(item['source'])} · 片段 {item['chunk']}</span>" for item in references) + "</div>", unsafe_allow_html=True)
            except Exception as e:
                logger.exception("生成回答出错")
                st.error(f"生成回答出错: {e}")
                response = "抱歉，出错了。"

        assistant_message = {"role": "assistant", "content": response, "references": references}
        if from_web:
            assistant_message.update(
                {
                    "id": uuid.uuid4().hex[:10],
                    "from_web": True,
                    "question": prompt,
                    "sources": web_sources,
                }
            )
        st.session_state.messages.append(assistant_message)


# ================= Streamlit Web 界面 =================
if __name__ == "__main__":
    run_app()
