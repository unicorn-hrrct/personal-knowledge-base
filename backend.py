"""FastAPI backend for the personal knowledge base."""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import app as rag

logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    k: int = Field(default=3, ge=1, le=20)
    rerank: bool = True
    # 会话内多轮记忆：前端传入的历史消息 [{"role": "user"|"assistant", "content": "..."}]
    history: list[dict] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=8000)
    k: int = Field(default=3, ge=1, le=20)
    hybrid: bool = True
    rerank: bool = True
    extensions: list[str] = Field(default_factory=list)


class EvaluateRequest(BaseModel):
    cases: list[dict] = Field(default_factory=list)
    k: int = Field(default=3, ge=1, le=20)
    hybrid: bool = True
    rerank: bool = True


class SaveWebResultRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    answer: str = Field(min_length=1)
    sources: list[dict] = Field(default_factory=list)


class WebSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)


class SaveWebSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    results: list[dict] = Field(default_factory=list)


def _vectorstore():
    try:
        return rag.get_vectorstore()
    except SystemExit as error:
        raise HTTPException(status_code=503, detail="知识库尚未就绪，请先导入文档。") from error
    except Exception as error:
        logger.exception("初始化知识库失败")
        raise HTTPException(status_code=503, detail=f"知识库初始化失败：{error}") from error


def _document_paths() -> list[Path]:
    return rag.get_document_paths()


def _status_payload() -> dict:
    vectorstore = _vectorstore()
    return {
        "document_count": len(_document_paths()),
        "chunk_count": vectorstore._collection.count(),
        "index_status": "索引正常",
        "chat_model": rag.CHAT_MODEL,
        "embedding_model": rag.get_embedding_model_name(),
        "embedding_provider": rag.EMBEDDING_PROVIDER,
        "rag_ready": True,
        "web_search_enabled": rag.WEB_SEARCH_ENABLED,
        "supported_extensions": sorted(rag.SUPPORTED_DOCUMENT_EXTENSIONS),
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield


api = FastAPI(title="Personal Knowledge Base API", version="1.0.0", lifespan=lifespan)
api.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@api.get("/health")
def health():
    return {"status": "ok"}


@api.get("/api/status")
def get_status():
    return _status_payload()


@api.get("/api/documents")
def list_documents():
    docs_path = Path(rag.DOCS_DIR)
    documents = []
    for path in _document_paths():
        documents.append(
            {
                "name": path.relative_to(docs_path).as_posix(),
                "size": path.stat().st_size,
                "updated_at": path.stat().st_mtime,
            }
        )
    return {"documents": documents}


@api.post("/api/search")
def search(request: SearchRequest):
    result = rag.search_documents(
        _vectorstore(),
        request.query,
        request.k,
        hybrid=request.hybrid,
        rerank=request.rerank,
        extensions=request.extensions or None,
    )
    references = [
        {"source": hit["source"], "chunk": str(index)}
        for index, hit in enumerate(result["hits"], start=1)
    ]
    return {**result, "references": references}


@api.post("/api/documents")
async def upload_documents(files: list[UploadFile] = File(...)):
    supported_files = []
    for file in files:
        if Path(file.filename or "").suffix.lower() not in rag.SUPPORTED_DOCUMENT_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"不支持的文件类型：{file.filename}")
        supported_files.append(file)

    class UploadedDocument:
        def __init__(self, source: UploadFile):
            self.name = source.filename or "document.md"
            self._source = source

        def getvalue(self):
            return self._source.file.read()

    saved = rag.save_uploaded_documents([UploadedDocument(file) for file in supported_files])
    rag.invalidate_index()
    return {"saved": saved, "message": f"已导入 {len(saved)} 个文档，索引将在下一次请求时重建。"}


@api.post("/api/rebuild")
def rebuild_index():
    rag.invalidate_index()
    _vectorstore()
    return {"message": "索引已重建", **_status_payload()}


# ================= 清洗管理 =================

@api.get("/api/cleaning/report")
def cleaning_report():
    report = rag.get_cleaning_report()
    if report is None:
        return {"report": None, "message": "尚未生成清洗报告，请先导入文档或重建索引。"}
    return {"report": report, "message": "清洗报告已就绪。"}


@api.get("/api/cleaning/rules")
def cleaning_rules():
    return {"rules": rag.get_cleaning_rules()}


@api.post("/api/cleaning/run")
def run_cleaning():
    rag.reclean_documents()
    return {"message": "已重新清洗：索引与旧报告已失效，将在下一次请求时重建并生成新报告。"}


# ================= 检索服务 =================

@api.get("/api/retrieval/samples")
def retrieval_samples():
    return {"cases": rag.get_sample_eval_cases()}


@api.post("/api/retrieval/evaluate")
def evaluate(request: EvaluateRequest):
    cases = request.cases or rag.get_sample_eval_cases()
    for case in cases:
        if not str(case.get("query", "")).strip():
            raise HTTPException(status_code=400, detail="评测用例缺少 query 字段。")
    result = rag.evaluate_retrieval_cases(
        _vectorstore(), cases, request.k, hybrid=request.hybrid, rerank=request.rerank
    )
    return result


@api.get("/api/retrieval/logs")
def retrieval_logs(limit: int = 50):
    limit = min(max(limit, 1), 200)
    return {"logs": rag.get_retrieval_logs(limit)}


@api.post("/api/chat")
def chat(request: ChatRequest):
    vectorstore = _vectorstore()
    try:
        chain = rag.get_rag_chain(vectorstore, request.k)
    except SystemExit as error:
        raise HTTPException(status_code=503, detail="未配置聊天模型。") from error

    chat_input = {"question": request.question, "history": request.history}

    def event_stream():
        yield f"data: {json.dumps({'type': 'status', 'message': f'正在检索 {request.k} 个片段...'}, ensure_ascii=False)}\n\n"
        try:
            context = rag.prepare_answer_context(vectorstore, request.question, request.k)
            if context["mode"] == "web":
                yield f"data: {json.dumps({'type': 'status', 'message': '知识库未找到足够资料，正在联网搜索...'}, ensure_ascii=False)}\n\n"
                results = rag.web_search(request.question)
                if not results:
                    # 搜索失败或无结果：降级为普通知识库回答
                    logger.warning("联网搜索无结果，降级为知识库回答")
                    for token in chain.stream(chat_input):
                        yield f"data: {json.dumps({'type': 'token', 'content': token}, ensure_ascii=False)}\n\n"
                    references = rag.get_source_references(vectorstore, request.question, request.k)
                    yield f"data: {json.dumps({'type': 'sources', 'references': references}, ensure_ascii=False)}\n\n"
                else:
                    yield f"data: {json.dumps({'type': 'status', 'message': '正在基于网络搜索结果生成回答...'}, ensure_ascii=False)}\n\n"
                    web_chain = rag.build_web_answer_chain(request.question, results, request.history)
                    answer_parts = []
                    for token in web_chain.stream(request.question):
                        answer_parts.append(token)
                        yield f"data: {json.dumps({'type': 'token', 'content': token}, ensure_ascii=False)}\n\n"
                    yield f"data: {json.dumps({'type': 'web_result', 'question': request.question, 'answer': ''.join(answer_parts), 'sources': results}, ensure_ascii=False)}\n\n"
            else:
                for token in chain.stream(chat_input):
                    yield f"data: {json.dumps({'type': 'token', 'content': token}, ensure_ascii=False)}\n\n"
                references = rag.get_source_references(vectorstore, request.question, request.k)
                yield f"data: {json.dumps({'type': 'sources', 'references': references}, ensure_ascii=False)}\n\n"
            yield "data: {\"type\": \"done\"}\n\n"
        except Exception as error:
            logger.exception("生成回答失败")
            yield f"data: {json.dumps({'type': 'error', 'message': str(error)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@api.post("/api/web-search/save")
def save_web_result(request: SaveWebResultRequest):
    try:
        filename = rag.save_web_result_to_knowledge_base(
            request.question, request.answer, request.sources
        )
    except SystemExit as error:
        raise HTTPException(status_code=503, detail="知识库尚未就绪，请先导入文档。") from error
    except Exception as error:
        logger.exception("保存联网搜索结果失败")
        raise HTTPException(status_code=503, detail=f"保存失败：{error}") from error
    return {"filename": filename, "message": f"已保存到知识库：{filename}"}


@api.post("/api/web-search")
def web_search(request: WebSearchRequest):
    """通过 MCP 搜索服务器联网搜索，返回 [{title, link, snippet}]。"""
    results = rag.web_search(request.query)
    return {"query": request.query, "results": results}


@api.post("/api/web-search/save-results")
def save_web_search_results(request: SaveWebSearchRequest):
    """把一次 MCP 搜索的结果直接格式化并保存到知识库（docs/联网搜索/ 并增量索引）。"""
    if not request.results:
        raise HTTPException(status_code=400, detail="没有可保存的搜索结果。")
    answer_lines = []
    for index, item in enumerate(request.results, start=1):
        title = item.get("title") or "无标题"
        link = item.get("link", "")
        snippet = item.get("snippet", "")
        answer_lines.append(f"{index}. {title}\n链接：{link}\n摘要：{snippet}".strip())
    answer = "\n\n".join(answer_lines)
    try:
        filename = rag.save_web_result_to_knowledge_base(request.query, answer, request.results)
    except SystemExit as error:
        raise HTTPException(status_code=503, detail="知识库尚未就绪，请先导入文档。") from error
    except Exception as error:
        logger.exception("保存联网搜索结果失败")
        raise HTTPException(status_code=503, detail=f"保存失败：{error}") from error
    return {"filename": filename, "message": f"已添加到知识库：{filename}"}
