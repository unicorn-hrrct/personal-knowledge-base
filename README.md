# Personal Knowledge Base

Vue 3 frontend and FastAPI backend for a local LangChain/Chroma knowledge base.

## Run locally

1. Install backend dependencies: `venv\Scripts\python.exe -m pip install -r requirements.txt`
2. Install frontend dependencies: `cd frontend; npm install`
3. Start both services and open the app: `venv\Scripts\python.exe start.py`

`start.py` starts FastAPI on port `8000` and Vite on port `5173`. Press `Ctrl+C` in its terminal to stop both services.

The frontend proxies `/api` requests to `http://127.0.0.1:8000` during development.

## API

- `GET /health` checks API availability.
- `GET /api/status` returns current model, index, document and chunk status, plus `supported_extensions` for the import UI.
- `GET /api/documents` lists indexed source files.
- `POST /api/documents` imports documents as `multipart/form-data` under `files`.
- `POST /api/rebuild` rebuilds the Chroma index.
- `POST /api/search` runs retrieval with `{ "query", "k", "hybrid", "rerank", "extensions" }` and returns `hits` (content, source, score, origin), `method` and `elapsed_ms`, plus a legacy `references` list.
- `POST /api/chat` streams Server-Sent Events with generated tokens and source references.
- `POST /api/web-search/save` saves a confirmed web-search Q&A into the knowledge base (`{ "question", "answer", "sources" }`).
- `GET /api/cleaning/report` returns the latest cleaning report (or `report: null` before the first index build).
- `GET /api/cleaning/rules` lists the cleaning rules applied at ingest time.
- `POST /api/cleaning/run` invalidates the index and old report; documents are re-cleaned and the report regenerated on the next index build.
- `GET /api/retrieval/samples` returns the built-in evaluation cases.
- `POST /api/retrieval/evaluate` evaluates retrieval with `{ "cases", "k", "hybrid", "rerank" }` and returns `hit_rate@k`, `mrr@k`, average latency and per-case details.
- `GET /api/retrieval/logs?limit=50` returns recent retrieval records (query, method, hits, elapsed).

## Supported document formats

Markdown (`.md`), plain text (`.txt`), PDF (`.pdf`) and Word (`.docx`) files under `docs/` are parsed and indexed recursively. PDFs are extracted with `pypdf` and Word documents with `docx2txt` (both installed via `requirements.txt`); if a dependency is missing, that format is skipped with an install hint instead of failing the whole index.

Limitations: scanned PDFs without a text layer cannot be extracted (run OCR first), and legacy Word `.doc` files are not supported — save them as `.docx`.

## Document cleaning

Every index build runs a two-stage cleaning pipeline (`cleaning.py`, standard library only):

1. Line-level cleaning after loading: full-width-to-half-width normalization, whitespace collapsing, and removal of noise lines (decorative separators, standalone page numbers, dotted table-of-contents lines).
2. Segment-level cleaning after splitting: short segments (default < 15 chars) are dropped and duplicates are removed by normalized-content hash, including duplicates across documents.

The pipeline writes a per-document cleaning report to `reports/cleaning_report.json` (shown in the 清洗管理 view). `POST /api/cleaning/run` (or the "重新清洗并重建索引" button) re-runs the pipeline on the next index build.

## Retrieval service

`retrieval.py` (standard library only) provides the retrieval layer used by `/api/search`, the chat chain and source references:

- Hybrid retrieval: vector recall and Okapi BM25 keyword search (English words + Chinese bigrams) fused with Reciprocal Rank Fusion.
- Heuristic rerank: local rescoring by query-token coverage, density and source-name match — no extra dependency, no LLM call.
- Evaluation: `POST /api/retrieval/evaluate` computes hit-rate@k and MRR@k over a case set; `GET /api/retrieval/samples` loads the built-in sample cases for the bundled `docs/`.
- Observability: every retrieval is logged to an in-memory ring buffer and appended to `reports/retrieval_log.jsonl` (shown in the 检索服务 view).

If the vector store cannot expose its corpus (e.g. missing `_collection`), hybrid mode degrades gracefully to plain vector search.

## Web search fallback

When the knowledge base has no answer for a question (retrieval similarity below `WEB_SEARCH_THRESHOLD`, confirmed by the LLM), `/api/chat` automatically searches the web and streams an answer, emitting a `web_result` SSE event carrying `question`, `answer` and `sources`. The UI then offers a "保存到知识库" button that calls `POST /api/web-search/save`, which writes the Q&A as a Markdown document under `docs/联网搜索/` and incrementally indexes it into Chroma. Toggle with `WEB_SEARCH_ENABLED` in `.env`.

The default search implementation (`WEB_SEARCH_PROVIDER=mcp`) is an in-project MCP server (`mcp_servers/search_server.py`) that scrapes the Bing web results page (`cn.bing.com`, reachable in mainland China without a proxy or API key). LangChain loads its `web_search` tool via `langchain-mcp-adapters` over stdio. The legacy `duckduckgo` provider remains available for networks where DuckDuckGo is reachable.

Existing RAG configuration remains in `.env`. The legacy `app.py` remains available during the transition, while `backend.py` is the Vue application API entry point.
