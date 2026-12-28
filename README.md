# 个人知识库（Personal Knowledge Base）

> 本地运行的 RAG 知识库问答系统：把 Markdown / 文本 / PDF / Word 文档放进来，自动清洗、切分、建索引；提问时用**混合检索**找出最相关的资料，让大语言模型基于资料回答，并标出引用来源。

Vue 3 前端 + FastAPI 后端 + LangChain / Chroma，内置文档清洗管理、检索评测与日志、会话记忆、MCP 联网搜索与一键入库。

## 功能特性

- **多格式文档解析**：支持 Markdown（`.md`）、纯文本（`.txt`）、PDF（`.pdf`）、Word（`.docx`），递归扫描 `docs/` 子目录自动入库；**扫描版 PDF 自动 OCR**（PyMuPDF 渲染 + RapidOCR 识别，结果缓存）
- **文档清洗管理**：入库自动执行两阶段清洗（文本规范化、噪声行过滤、短片段过滤、去重），产出按文档统计的清洗报告，支持一键重清洗
- **混合检索**：向量检索 + 自研 Okapi BM25 关键词检索，用 RRF（Reciprocal Rank Fusion）按排名融合
- **启发式重排与来源多样化**：按查询词覆盖率、词密度、来源匹配做本地重排；同一来源的片段数量受限（按 k 自适应），避免单个文档占满结果
- **检索评测与日志**：24 条内置评测样例（覆盖全部文档与多种问法），计算 hit-rate@k / MRR@k；每次检索写入日志（内存 + `reports/retrieval_log.jsonl`）
- **会话内多轮记忆**：同一会话携带最近 12 条历史消息进入提示词，支持「它 / 刚才那个」等追问指代
- **联网搜索（MCP）**：知识库资料不足时自动联网搜索兜底；也可在检索服务页直接调用 MCP 搜索，**结果一键保存为知识库文档并增量索引**
- **现代双主题 UI**：Vue 3 前端六个视图（对话 / 文档库 / 检索测试 / 检索服务 / 清洗管理 / 设置），深色与浅色主题、Markdown 回答渲染、侧边栏固定
- **纯标准库核心模块**：`cleaning.py` 与 `retrieval.py` 不依赖第三方库，可脱离 LangChain 独立测试

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | Vue 3、Vite（单页应用，SSE 流式渲染，手写 Markdown 渲染器） |
| 后端 | FastAPI、Uvicorn、Pydantic（REST + SSE） |
| RAG | LangChain（Loader / TextSplitter / PromptTemplate / Runnable）、Chroma 向量库 |
| 模型 | 对话：OpenAI 兼容 API（`ChatOpenAI`）；嵌入：本地 ModelScope `bge-small-zh-v1.5`（sentence-transformers）或 OpenAI 兼容 API |
| 文档解析 | `pypdf`（PDF）、`docx2txt`（Word）、`TextLoader`（md / txt）、PyMuPDF + RapidOCR（扫描版 PDF OCR） |
| 检索 | 自研 BM25 + RRF + 启发式重排 + 评测（`retrieval.py`，纯标准库） |
| 联网搜索 | MCP（`mcp` + `langchain-mcp-adapters`，自建 Bing 搜索服务器） |
| 测试 | `unittest`（119 个用例） |

## 架构

```
┌──────────────── Vue 3 前端（frontend/）─────────────────┐
│  对话 / 文档库 / 检索测试 / 检索服务 / 清洗管理 / 设置    │
└───────────────────────┬────────────────────────────────┘
                        │ HTTP + SSE（Vite 代理 /api → 8000）
┌───────────────────────▼────────────────────────────────┐
│                FastAPI 后端（backend.py）                │
└───────────────────────┬────────────────────────────────┘
                        │ import app as rag
┌───────────────────────▼────────────────────────────────┐
│                 RAG 核心（app.py）                       │
│  文档加载 → 清洗（cleaning.py）→ 切分 → 向量化 → Chroma   │
│  对话链 / 联网兜底 / 会话记忆 / 检索封装（retrieval.py）  │
└──────────┬───────────────────────────┬─────────────────┘
           │                           │
      docs/ + chroma_db/        MCP 搜索服务器（Bing）
      + models/ 本地模型          mcp_servers/search_server.py
```

## 快速开始

### 环境要求

- Python 3.12+（推荐 3.12）
- Node.js 18+
- Windows / Linux / macOS（示例命令以 Windows 为例）

### 1. 安装后端依赖

```bash
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

> Linux / macOS 使用 `venv/bin/python` 代替 `venv\Scripts\python.exe`。

### 2. 配置环境变量

复制 `.env.example` 为 `.env` 并填入配置（`.env` 已被 `.gitignore` 排除，不会上传）：

```bash
copy .env.example .env
```

### 3. 安装前端依赖

```bash
cd frontend
npm install
cd ..
```

### 4. 启动

```bash
venv\Scripts\python.exe start.py
```

`start.py` 会同时启动 FastAPI（`8000`）与 Vite（`5173`）并自动打开浏览器；终端按 `Ctrl+C` 停止两个服务。首次启动需要下载/加载嵌入模型，可能等待数十秒。

## 配置说明（`.env`）

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `OPENAI_API_KEY` | 对话/嵌入 API Key | — |
| `OPENAI_API_BASE` | OpenAI 兼容 API 地址（可指向第三方中转或私有部署） | `https://api.openai.com/v1` |
| `CHAT_MODEL` | 对话模型名 | `gpt-4o-mini` |
| `EMBEDDING_PROVIDER` | 嵌入来源：`openai` 或 `huggingface`（本地 ModelScope） | `openai` |
| `EMBEDDING_MODEL` | OpenAI 嵌入模型名 | `text-embedding-3-small` |
| `MODELSCOPE_MODEL` | 本地嵌入模型 | `AI-ModelScope/bge-small-zh-v1.5` |
| `MODELSCOPE_CACHE_DIR` | 本地模型缓存目录 | `models` |
| `WEB_SEARCH_ENABLED` | 是否启用联网搜索兜底 | `true` |
| `WEB_SEARCH_THRESHOLD` | 相似度低于该值触发联网判定 | `0.5` |
| `WEB_SEARCH_TOP_K` | 联网搜索返回结果数 | `5` |
| `WEB_SEARCH_PROVIDER` | 搜索实现：`mcp`（Bing）或 `duckduckgo` | `mcp` |
| `WEB_SEARCH_SAVE_DIR` | 联网结果保存目录（相对 `docs/`） | `联网搜索` |

## 知识库文档（`docs/`）

仓库自带示例文档，可直接用来体验检索与问答：

- `01_android_overview.md` ～ `14_best_practices.md`：Android 开发系列（Kotlin、Compose、架构组件、性能优化、测试、Gradle 等）
- `运维知识手册.md`：运维基础（Linux 排查、监控告警、发布回滚、备份、K8s、安全、故障处理五步法）
- `运维故障案例集.md`：9 个典型故障案例（磁盘写满、OOM、CPU 100%、连接池耗尽、Nginx 502、证书过期、CrashLoopBackOff 等）
- `01+数据通信和网络参考模型（三色笔记）.pdf`、`网络学习——行业术语英文简写对照表.pdf`：扫描版 PDF（无文本层，入库时自动 OCR 识别文字）
- `联网搜索/`：联网搜索保存的问答文档（如 `2026-12-28-Nginx-502-排查步骤.md`）

投放自己的文档：直接放到 `docs/` 下任意子目录，或在界面点击「导入文档」/「重新加载知识库」。

## API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查 |
| GET | `/api/status` | 模型、索引、文档/片段数、`supported_extensions` |
| GET | `/api/documents` | 已索引文档列表 |
| POST | `/api/documents` | 上传文档（`multipart/form-data`，字段 `files`） |
| POST | `/api/rebuild` | 重建 Chroma 索引 |
| POST | `/api/search` | 混合检索：`{ query, k, hybrid, rerank, extensions }` → `hits / method / elapsed_ms`（兼容 `references`） |
| POST | `/api/chat` | SSE 流式问答：`{ question, k, rerank, history }`，事件 `status / token / sources / web_result / done / error` |
| POST | `/api/web-search` | MCP 联网搜索：`{ query }` → `results[{title, link, snippet}]` |
| POST | `/api/web-search/save-results` | 将 MCP 搜索结果一键保存入库：`{ query, results }` → `filename` |
| POST | `/api/web-search/save` | 保存对话中的联网问答：`{ question, answer, sources }` |
| GET | `/api/cleaning/report` | 最近一次清洗报告 |
| GET | `/api/cleaning/rules` | 清洗规则说明 |
| POST | `/api/cleaning/run` | 重新清洗（失效索引与旧报告，下次请求时重建） |
| GET | `/api/retrieval/samples` | 内置评测样例集（24 条） |
| POST | `/api/retrieval/evaluate` | 检索评测：`{ cases, k, hybrid, rerank }` → `hit_rate@k / mrr@k / 明细` |
| GET | `/api/retrieval/logs?limit=50` | 最近检索日志 |

## 核心设计

### 扫描版 PDF 的 OCR 预处理（`ocr.py`，可选依赖）

- **触发时机**：`.pdf` 用 `pypdf` 提取不到文本时自动走 OCR 回退（带文本层的普通 PDF 不受影响）
- **流程**：PyMuPDF 把每页渲染为图片（150 dpi）→ RapidOCR（onnxruntime 推理，自带中英文模型）识别 → 每页生成 Document 进入常规清洗 / 切分流程
- **缓存**：识别结果按 PDF 内容哈希缓存在 `reports/ocr_cache/`，重建索引时不重复识别
- **降级**：未安装 `pymupdf` / `rapidocr-onnxruntime` 时跳过并记录日志；OCR 失败不影响其他文档入库

### 文档清洗（`cleaning.py`，纯标准库）

每次建库自动执行两阶段清洗：

1. **加载后行级清洗**：全角转半角、空白规范化；删除噪声行（装饰分隔线、独立页码行、目录点线行）——页码规则要求整行只有数字，避免误删正文
2. **切分后片段级清洗**：丢弃过短片段（默认 < 15 字符），按规范化内容哈希去重（含跨文档重复）

清洗报告按文档统计写入 `reports/cleaning_report.json`，在「清洗管理」视图展示；`POST /api/cleaning/run`（或界面按钮）可在下次建库时重跑管道。

### 检索服务（`retrieval.py`，纯标准库）

`/api/search`、对话链与来源引用共用同一检索层，流程为：

```
向量召回（k×2）→ 可选 BM25 召回（中文 bigram + 英文按词）
→ RRF 排名融合 → 可选启发式重排（覆盖率 / 词密度 / 来源匹配）
→ 扩展名过滤 → 来源多样化（同一来源上限 max(1, k//2)）→ 截断 k
```

- **评测**：hit-rate@k / MRR@k + 平均耗时 + 逐条明细；内置 24 条评测样例覆盖全部可检索文档（Android 系列、运维文档、跨文档多来源、口语化改写）
- **日志**：内存环形缓冲（200 条）+ `reports/retrieval_log.jsonl` 持久化
- **降级**：向量库无法暴露语料时，混合模式自动降级为纯向量检索

### 会话内多轮记忆

- 前端每次提问携带最近 12 条历史消息 `history: [{role, content}]`
- 后端格式化后注入提示词【对话历史】，限制：最多 12 条、单条 1000 字、总长 4000 字
- 检索仍基于当前问题，历史仅用于生成阶段的上下文理解

### 联网搜索（MCP）与一键入库

- 默认实现是项目内 MCP 服务器 `mcp_servers/search_server.py`：抓取 Bing 搜索结果页（`cn.bing.com`，国内直连，无需 API key），经 `langchain-mcp-adapters` 以 stdio 方式加载 `web_search` 工具
- **自动兜底**：知识库资料不足（相似度低 + LLM 复核）时，`/api/chat` 自动联网搜索并流式回答
- **手动搜索**：检索服务页「联网搜索（MCP）」区块输入关键词 → 查看结果 →「添加到知识库」一键保存到 `docs/联网搜索/` 并增量索引
- 保存的文档按 `{日期}-{问题 slug}.md` 命名，同一问题重复保存自动跳过

### 前端界面

- 参考 GitHub 开源项目 **AnythingLLM** 的设计语言重构：深炭黑主题（浅色主题对应白底灰调）、大圆角、助手回答无气泡直接排版、胶囊状快捷问题、圆形发送按钮
- 助手回答支持 Markdown 渲染（手写渲染器 `frontend/src/markdown.js`：加粗/列表/代码块/表格/链接，先转义 HTML 防 XSS）
- 侧边栏 sticky 固定；移动端自动切换为顶部导航
- 兼容只支持 `chat/completions` 的第三方中转（`ChatOpenAI(use_responses_api=False)`）

## 测试

```bash
venv\Scripts\python.exe -m unittest tests.test_app tests.test_backend tests.test_cleaning tests.test_retrieval tests.test_ocr tests.test_search_server
```

119 个单元测试，覆盖配置、文档加载与清洗、检索（BM25 / RRF / 重排 / 评测 / 日志）、OCR（扫描版 PDF 识别与缓存）、后端端点、SSE / MCP 等。`cleaning.py` 与 `retrieval.py` 为纯标准库实现，不依赖第三方库即可独立运行测试。

## 项目结构

| 路径 | 说明 |
| --- | --- |
| `backend.py` | FastAPI 应用入口（Vue 前端的 API 服务） |
| `app.py` | RAG 核心：加载/索引/对话链/联网搜索/记忆（含 Streamlit 过渡界面） |
| `cleaning.py` | 文档清洗管道（纯标准库） |
| `ocr.py` | 扫描版 PDF 的 OCR 预处理（PyMuPDF + RapidOCR，可选依赖） |
| `retrieval.py` | 混合检索 / 重排 / 评测 / 日志（纯标准库） |
| `frontend/` | Vue 3 前端（`App.vue`、`styles.css`、`markdown.js`） |
| `mcp_servers/` | 自建 Bing 搜索 MCP 服务器 |
| `docs/` | 知识库源文档 |
| `tests/` | 单元测试（含 `test_ocr.py` 扫描版 PDF 识别测试） |
| `start.py` | 一键启动 FastAPI + Vite |
| `AGENTS.md` | 项目约定（对话结束后推送 GitHub、改动需同步更新 README） |
| `reports/` | 清洗报告与检索日志（运行时生成，已忽略） |
| `chroma_db/` / `models/` | 向量库与模型缓存（运行时生成，已忽略） |

## 常见问题

**扫描版 PDF 怎么处理？**
无文本层（图片扫描件）的 PDF 入库时会自动 OCR：PyMuPDF 渲染页面 → RapidOCR 识别文字（中英文模型随 pip 安装，无需外部软件）。首次识别较慢（约数秒/页），结果按文件内容哈希缓存到 `reports/ocr_cache/`，后续建库直接复用。若未安装 `pymupdf` / `rapidocr-onnxruntime`，对应 PDF 会被跳过并记录日志。

**聊天返回 404「该模型不存在或已下线」？**
中转站上的模型可能已下线：用 `GET {OPENAI_API_BASE}/models` 查看可用模型并更新 `.env` 的 `CHAT_MODEL`。项目已强制走 `/chat/completions` 接口以兼容常见中转站。

**启动时报 `AttributeError: module 'click' has no attribute 'Choice'` 或依赖异常？**
多为依赖文件损坏（例如 uv 缓存被清理导致硬链接失效）。用 uv 以复制模式重装（避免依赖缓存硬链接）：

```bash
uv pip install --reinstall --link-mode=copy --python venv/Scripts/python.exe -r requirements.txt
```

**Windows 下启动报 DLL 相关错误（torch / onnxruntime / chromadb）？**
需要较新的 Visual C++ 运行库（如 `vcruntime140_threads.dll`），安装官方最新 **Visual C++ Redistributable (x64)** 即可根治。

**首次启动很慢？**
首次会从 ModelScope 下载嵌入模型（约 100MB）并加载，之后启动会快很多。

**`mcp` 版本问题？**
`requirements.txt` 已锁定 `mcp>=1.0,<2`（mcp 2.x API 有破坏性变更，项目按 1.x 编写）。

## 已知限制

- 扫描版 PDF 依赖 OCR 识别（较慢、识别率受图片清晰度影响）；旧版 Word `.doc`（97-2003）不支持，请另存为 `.docx`
- 无用户与权限体系（单用户本地使用场景）
- 评测样例为内置 24 条，非大规模人工标注集
- 向量库为本地 Chroma（生产可替换为 Elasticsearch / Milvus）
