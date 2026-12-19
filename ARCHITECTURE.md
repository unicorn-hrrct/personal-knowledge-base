# 个人知识库架构设计

本项目是一个本地运行的个人知识库 RAG 应用。Vue 3 前端通过 FastAPI 调用 LangChain 服务，使用 Chroma 持久化文本向量，并使用 OpenAI 兼容接口或本地 HuggingFace/ModelScope 模型进行嵌入和回答生成。

## 整体架构

```mermaid
flowchart TB
    User[用户]

    subgraph Startup[本地启动层]
        Start[start.py]
        Uvicorn[Uvicorn<br/>FastAPI :8000]
        Vite[Vite<br/>Vue Dev Server :5173]
        Browser[浏览器<br/>http://127.0.0.1:5173]
    end

    subgraph Frontend[前端层：Vue 3]
        VueEntry[main.js]
        App[App.vue]
        ChatUI[对话界面]
        LibraryUI[文档库]
        SearchUI[检索测试]
        SettingsUI[设置展示]
        SSE[SSE 流式响应解析]
    end

    subgraph Backend[服务层：FastAPI / backend.py]
        Health[GET /health]
        Status[GET /api/status]
        Documents[GET /api/documents]
        Upload[POST /api/documents]
        Rebuild[POST /api/rebuild]
        Search[POST /api/search]
        Chat[POST /api/chat<br/>StreamingResponse]
    end

    subgraph RAG[RAG 核心层：app.py]
        Config[.env 配置<br/>模型、API、路径]
        FileStore[docs/<br/>Markdown 原始文档]
        Loader[TextLoader<br/>递归读取 Markdown]
        Splitter[RecursiveCharacterTextSplitter<br/>chunk_size=500<br/>chunk_overlap=50]
        Embeddings{嵌入模型提供商}
        OpenAIEmbedding[OpenAIEmbeddings<br/>OpenAI 兼容接口]
        LocalEmbedding[HuggingFaceEmbeddings<br/>ModelScope 本地模型]
        Chroma[Chroma 向量数据库<br/>chroma_db/]
        Retriever[Retriever<br/>相似度检索 Top K]
        Prompt[ChatPromptTemplate<br/>参考资料 + 用户问题]
        LLM[ChatOpenAI<br/>流式生成]
        Parser[StrOutputParser]
        Sources[来源引用提取<br/>similarity_search]
    end

    subgraph External[外部依赖]
        OpenAIAPI[OpenAI 兼容 API<br/>嵌入 / 对话模型]
        ModelScope[ModelScope<br/>下载本地嵌入模型]
    end

    User --> Browser
    Start --> Uvicorn
    Start --> Vite
    Start --> Browser

    Browser --> VueEntry
    VueEntry --> App
    App --> ChatUI
    App --> LibraryUI
    App --> SearchUI
    App --> SettingsUI

    ChatUI -->|POST /api/chat| Chat
    LibraryUI -->|GET /api/documents| Documents
    LibraryUI -->|POST /api/documents| Upload
    LibraryUI -->|POST /api/rebuild| Rebuild
    SearchUI -->|POST /api/search| Search
    App -->|GET /api/status| Status
    Vite -->|开发环境代理 /api| Uvicorn

    Health --> Config
    Status --> Chroma
    Documents --> FileStore
    Upload --> FileStore
    Upload -->|清理缓存与旧集合| Chroma
    Rebuild -->|删除并重建| Chroma

    FileStore --> Loader
    Loader --> Splitter
    Splitter --> Embeddings
    Embeddings --> OpenAIEmbedding
    Embeddings --> LocalEmbedding
    OpenAIEmbedding --> Chroma
    LocalEmbedding --> Chroma

    OpenAIEmbedding --> OpenAIAPI
    LocalEmbedding --> ModelScope

    Search --> Retriever
    Chat --> Retriever
    Chroma --> Retriever
    Retriever --> Prompt
    Chat --> Prompt
    Prompt --> LLM
    LLM --> Parser
    Parser -->|Token SSE 事件| Chat
    Chat --> SSE
    SSE --> ChatUI

    Chroma --> Sources
    Sources -->|来源 SSE 事件| Chat
```

## 对话流程

```mermaid
sequenceDiagram
    participant U as 用户
    participant V as Vue 前端
    participant A as FastAPI
    participant R as LangChain RAG
    participant C as Chroma
    participant L as Chat 模型
    participant W as 网络搜索

    U->>V: 输入问题并发送
    V->>A: POST /api/chat (question, k)
    A->>R: 获取向量库与 RAG Chain
    R->>C: similarity search Top K
    C-->>R: 返回相关文档片段
    alt 资料足够（相似度≥阈值或 LLM 复核通过）
        R->>L: 提示词 + 参考资料 + 问题
        L-->>R: 流式生成回答 Token
    else 资料不足且开启联网搜索
        A-->>V: SSE: status 正在联网搜索
        R->>W: MCP 搜索服务器（Bing 网页版）
        W-->>R: 搜索结果摘要
        R->>L: 提示词 + 搜索结果 + 问题
        L-->>R: 流式生成回答 Token
        A-->>V: SSE: web_result（question/answer/sources）
        V->>A: POST /api/web-search/save（用户确认）
        A->>R: 写入 docs/联网搜索/ 并增量索引
        R->>C: add_documents（稳定 id 防重复）
    end
    R-->>A: Token 流
    A-->>V: SSE: status / token
    A-->>V: SSE: sources / done
    V-->>U: 实时展示答案和来源
```

## 文档导入与索引重建流程

```mermaid
flowchart LR
    Upload[用户上传 .md 文件] --> Validate[校验文件扩展名]
    Validate --> Save[保存至 docs/]
    Save --> Clear[清除 LangChain 缓存]
    Clear --> Delete[删除 Chroma 旧集合]
    Delete --> Request[下一次状态、检索或对话请求]
    Request --> Load[递归加载 Markdown]
    Load --> Split[文本切分]
    Split --> Embed[生成文本向量]
    Embed --> Store[写入 chroma_db/]
    Store --> Ready[知识库可检索]
```

## 模块职责

| 模块 | 职责 |
| --- | --- |
| `start.py` | 同时启动 FastAPI 和 Vite 开发服务器，并在服务就绪后打开浏览器。 |
| `frontend/src/App.vue` | 提供对话、文档管理、检索测试、状态展示和 SSE 消费界面。 |
| `backend.py` | 提供 REST API 与 SSE 流式对话接口，协调前端和 RAG 服务。 |
| `app.py` | 加载文档、切分文本、创建嵌入、维护 Chroma、构建 LangChain RAG Chain。 |
| `docs/` | 保存用户导入的 Markdown 原始文档。 |
| `chroma_db/` | 保存 Chroma 向量数据库及索引数据。 |
| `.env` | 配置聊天模型、嵌入模型、嵌入提供商及 OpenAI 兼容服务地址。 |

## API 概览

| 方法与路径 | 用途 |
| --- | --- |
| `GET /health` | 检查 FastAPI 服务是否可用。 |
| `GET /api/status` | 获取文档数、切片数、模型配置和索引状态。 |
| `GET /api/documents` | 获取已导入的 Markdown 文档列表。 |
| `POST /api/documents` | 上传 Markdown 文档，清理旧索引以等待重建。 |
| `POST /api/rebuild` | 立即重建 Chroma 向量索引。 |
| `POST /api/search` | 测试相似度检索并返回来源引用。 |
| `POST /api/chat` | 执行 RAG 对话，并通过 SSE 返回生成 Token 和来源引用；资料不足时自动联网搜索并发送 `web_result` 事件。 |
| `POST /api/web-search/save` | 将用户确认的联网问答写入 `docs/联网搜索/` 并增量索引到 Chroma。 |
