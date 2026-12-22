# 个人知识库（Personal Knowledge Base）

本地运行的 LangChain + Chroma 个人知识库，Vue 3 前端 + FastAPI 后端，支持多格式文档解析、混合检索与文档清洗管理。

## 功能特性

- **多格式文档解析**：支持 Markdown（`.md`）、纯文本（`.txt`）、PDF（`.pdf`）、Word（`.docx`），递归扫描 `docs/` 子目录自动入库
- **文档清洗管理**：入库自动执行两阶段清洗（文本规范化、噪声行过滤、短片段过滤、去重），提供按文档统计的清洗报告与一键重清洗
- **混合检索服务**：向量检索 + Okapi BM25 关键词检索经 RRF 融合，支持启发式轻量重排、按文档类型过滤，返回分数与耗时
- **检索评测与日志**：hit-rate@k / MRR@k 评测（内置样例评测集）、检索日志（内存环形缓冲 + jsonl 持久化）
- **会话内多轮记忆**：同一会话自动携带最近 12 条历史消息参与回答（支持指代与追问）；历史随请求由前端传给 `/api/chat`，提示词注入前做长度限制
- **联网搜索回退**：知识库资料不足时自动联网搜索并流式回答，确认后可一键保存回知识库
- **双主题现代化 UI**：Vue 3 前端（对话 / 文档库 / 检索测试 / 检索服务 / 清洗管理 / 设置六个视图），支持深色/浅色主题；`app.py` 保留 Streamlit 过渡界面

## 本地运行

1. 创建虚拟环境并安装后端依赖：

   ```
   python -m venv venv
   venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. 配置环境变量：复制 `.env.example` 为 `.env` 并填入你的配置（`.env` 已被 Git 忽略）

3. 安装前端依赖并启动：

   ```
   cd frontend
   npm install
   cd ..
   venv\Scripts\python.exe start.py
   ```

`start.py` 同时启动 FastAPI（端口 `8000`）与 Vite（端口 `5173`），在其终端按 `Ctrl+C` 即可停止两个服务。开发模式下前端将 `/api` 请求代理到 `http://127.0.0.1:8000`。

## 配置

RAG 配置集中在 `.env`（模板见 `.env.example`）：

- `OPENAI_API_KEY` / `OPENAI_API_BASE` / `CHAT_MODEL`：OpenAI 兼容对话模型
- `EMBEDDING_PROVIDER`：`openai`（API 嵌入）或 `huggingface`（本地 ModelScope 模型）
- `MODELSCOPE_MODEL` / `MODELSCOPE_CACHE_DIR`：本地嵌入模型与缓存目录
- `WEB_SEARCH_ENABLED` / `WEB_SEARCH_THRESHOLD` / `WEB_SEARCH_PROVIDER`：联网搜索开关、触发阈值与实现（`mcp` / `duckduckgo`）

## API

- `GET /health` 健康检查
- `GET /api/status` 当前模型、索引、文档与片段状态，含 `supported_extensions`（导入 UI 使用）
- `GET /api/documents` 已索引源文件列表
- `POST /api/documents` 以 `multipart/form-data` 的 `files` 字段导入文档
- `POST /api/rebuild` 重建 Chroma 索引
- `POST /api/search` 检索：`{ "query", "k", "hybrid", "rerank", "extensions" }`，返回 `hits`（content/source/score/origin）、`method`、`elapsed_ms`，并保留兼容字段 `references`
- `POST /api/chat` Server-Sent Events 流式回答与来源引用；请求体 `{ "question", "k", "rerank", "history" }`，`history` 为最近对话消息 `[{"role": "user"|"assistant", "content": "..."}]`（会话内多轮记忆）
- `POST /api/web-search/save` 将确认的联网问答保存入库（`{ "question", "answer", "sources" }`）
- `GET /api/cleaning/report` 最近一次清洗报告（首次建库前 `report: null`）
- `GET /api/cleaning/rules` 入库时应用的清洗规则说明
- `POST /api/cleaning/run` 重清洗：失效索引与旧报告，下次建库时重新清洗并生成新报告
- `GET /api/retrieval/samples` 内置评测样例集
- `POST /api/retrieval/evaluate` 检索评测：`{ "cases", "k", "hybrid", "rerank" }`，返回 `hit_rate@k`、`mrr@k`、平均耗时与逐条明细
- `GET /api/retrieval/logs?limit=50` 最近检索记录（query/method/hits/elapsed）

## 支持的文档格式

`docs/` 下的 Markdown（`.md`）、纯文本（`.txt`）、PDF（`.pdf`）、Word（`.docx`）会被递归解析并入库。PDF 用 `pypdf` 提取文本，Word 用 `docx2txt` 提取（均随 `requirements.txt` 安装）；若某依赖缺失，对应格式会被跳过并提示安装，不影响整体索引。

已知限制：扫描版 PDF（无文本层）无法提取，需先 OCR；旧版 Word `.doc`（97-2003）不支持，请另存为 `.docx`。

## 文档清洗

每次建库运行两阶段清洗管道（`cleaning.py`，仅标准库）：

1. **加载后行级清洗**：全角转半角、空白规范化，删除噪声行（装饰分隔线、独立页码行、目录点线行）
2. **切分后片段级清洗**：丢弃过短片段（默认 < 15 字符），按规范化内容哈希去重（含跨文档重复）

管道将按文档统计的清洗报告写入 `reports/cleaning_report.json`（前端「清洗管理」视图展示）。`POST /api/cleaning/run`（或界面上的「重新清洗并重建索引」按钮）可在下次建库时重跑管道。

## 检索服务

`retrieval.py`（仅标准库）提供 `/api/search`、对话链与来源引用共用的检索层：

- **混合检索**：向量召回与 Okapi BM25 关键词检索（英文按词、中文按 bigram）经 Reciprocal Rank Fusion（RRF）融合
- **启发式重排**：按查询词覆盖率、词密度与来源匹配进行本地二次打分——无额外依赖、无 LLM 调用
- **评测**：`POST /api/retrieval/evaluate` 计算 hit-rate@k 与 MRR@k；`GET /api/retrieval/samples` 加载基于内置 `docs/` 的样例评测集
- **可观测性**：每次检索写入内存环形缓冲并追加到 `reports/retrieval_log.jsonl`（前端「检索服务」视图展示）

向量库无法暴露全量语料时（如缺少 `_collection`），混合模式会优雅降级为纯向量检索。

## 联网搜索回退

当知识库不足以回答问题（检索相似度低于 `WEB_SEARCH_THRESHOLD`，并经 LLM 复核）时，`/api/chat` 自动联网搜索并流式回答，发出携带 `question`、`answer`、`sources` 的 `web_result` SSE 事件。界面随后提供「保存到知识库」按钮，调用 `POST /api/web-search/save` 将问答以 Markdown 文档写入 `docs/联网搜索/` 并增量入库。开关由 `.env` 的 `WEB_SEARCH_ENABLED` 控制。

默认实现（`WEB_SEARCH_PROVIDER=mcp`）是项目内的 MCP 服务器（`mcp_servers/search_server.py`），抓取 Bing 搜索结果页（`cn.bing.com`，国内可直连，无需代理或 API key）；LangChain 通过 `langchain-mcp-adapters` 经 stdio 加载其 `web_search` 工具。`duckduckgo` 实现保留给可访问 DuckDuckGo 的网络环境。

## 项目结构

| 路径 | 说明 |
| --- | --- |
| `backend.py` | FastAPI 应用入口（Vue 前端的 API 服务） |
| `app.py` | RAG 核心与 Streamlit 过渡界面 |
| `cleaning.py` | 文档清洗管道（纯标准库） |
| `retrieval.py` | 混合检索 / 重排 / 评测 / 日志（纯标准库） |
| `frontend/` | Vue 3 前端 |
| `mcp_servers/` | 自建 Bing 搜索 MCP 服务器 |
| `docs/` | 知识库源文档 |
| `tests/` | 单元测试（`python -m unittest tests.test_app tests.test_backend tests.test_cleaning tests.test_retrieval tests.test_search_server`） |

运行本地数据（向量库、清洗报告、检索日志、模型缓存）分别位于 `chroma_db/`、`reports/`、`models/`，均已加入 `.gitignore`。
