<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { renderMarkdown } from './markdown'

const views = [
  { id: 'chat', label: '对话', icon: ['M7.9 20A9 9 0 1 0 4 16.1L2 22Z'] },
  { id: 'library', label: '文档库', icon: ['M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z'] },
  { id: 'search', label: '检索测试', icon: ['M11 20a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z', 'M21 21l-4.35-4.35'] },
  { id: 'retrieval', label: '检索服务', icon: ['m12 14 4-4', 'M3.34 19a10 10 0 1 1 17.32 0'] },
  { id: 'cleaning', label: '清洗管理', icon: ['M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z'] },
  { id: 'settings', label: '设置', icon: ['M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z', 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z'] },
]
// 界面小图标（lucide 风格 stroke 路径）
const uiIcons = {
  sun: ['M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41'],
  moon: ['M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z'],
  upload: ['M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4', 'M17 8l-5-5-5 5', 'M12 3v12'],
  refresh: ['M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8', 'M21 3v5h-5', 'M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16', 'M8 16H3v5'],
  send: ['M12 19V5', 'm5 12 7-7 7 7'],
}
const suggestedQuestions = [
  'Android 应用开发的核心组件有哪些？',
  '如何提升 Android 应用的性能？',
  '整理一下文档中的最佳实践。',
  '文档中有哪些值得优先实践的建议？',
]

const activeView = ref('chat')
const theme = ref(localStorage.getItem('kb-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
const status = ref({ document_count: 0, chunk_count: 0, chat_model: '加载中...', embedding_model: '加载中...', embedding_provider: '', rag_ready: false, index_status: '正在连接知识库', supported_extensions: [] })
const documents = ref([])
const messages = ref([])
const prompt = ref('')
const retrievalK = ref(3)
const rerank = ref(true)
const selectedModel = ref('')
const selectedEmbedding = ref('')
const selectedProvider = ref('ModelScope')
const loading = ref(false)
const libraryNotice = ref('索引正常')
const searchQuery = ref('')
const searchResults = ref([])
const searchLoading = ref(false)
const searchHybrid = ref(true)
const searchRerank = ref(true)
const searchExtensions = ref([])
const searchMeta = ref(null)

async function runSearch() {
  if (!searchQuery.value.trim()) return
  searchLoading.value = true
  try {
    const result = await request('/api/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query: searchQuery.value,
        k: retrievalK.value,
        hybrid: searchHybrid.value,
        rerank: searchRerank.value,
        extensions: searchExtensions.value,
      }),
    })
    searchResults.value = result.hits
    searchMeta.value = { count: result.hits.length, method: result.method, elapsed_ms: result.elapsed_ms }
  } catch (error) {
    libraryNotice.value = error.message
  } finally {
    searchLoading.value = false
  }
}

// ---------- 检索服务：评测与日志 ----------
const evalCases = ref([])
const evalResult = ref(null)
const evalRunning = ref(false)
const retrievalLogs = ref([])

async function loadEvalSamples() {
  try {
    evalCases.value = (await request('/api/retrieval/samples')).cases
  } catch (error) {
    libraryNotice.value = error.message
  }
}

async function runEval() {
  if (!evalCases.value.length) return
  evalRunning.value = true
  try {
    evalResult.value = await request('/api/retrieval/evaluate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        cases: evalCases.value,
        k: retrievalK.value,
        hybrid: searchHybrid.value,
        rerank: searchRerank.value,
      }),
    })
    await loadLogs()
  } catch (error) {
    libraryNotice.value = error.message
  } finally {
    evalRunning.value = false
  }
}

async function loadLogs() {
  try {
    retrievalLogs.value = (await request('/api/retrieval/logs?limit=50')).logs
  } catch (error) {
    // 日志加载失败不影响主流程
  }
}

// ---------- 联网搜索（MCP） ----------
const mcpQuery = ref('')
const mcpResults = ref([])
const mcpLoading = ref(false)
const mcpSaving = ref(false)
const mcpNotice = ref('')

async function runMcpSearch() {
  if (!mcpQuery.value.trim() || mcpLoading.value) return
  mcpLoading.value = true
  mcpNotice.value = ''
  try {
    const result = await request('/api/web-search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: mcpQuery.value }),
    })
    mcpResults.value = result.results || []
    if (!mcpResults.value.length) mcpNotice.value = '未找到搜索结果。'
  } catch (error) {
    mcpNotice.value = error.message
  } finally {
    mcpLoading.value = false
  }
}

async function saveMcpResults() {
  if (!mcpResults.value.length || mcpSaving.value) return
  mcpSaving.value = true
  mcpNotice.value = ''
  try {
    const result = await request('/api/web-search/save-results', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: mcpQuery.value, results: mcpResults.value }),
    })
    mcpNotice.value = result.message
    libraryNotice.value = result.message
    await Promise.all([loadStatus(), loadDocuments()])
  } catch (error) {
    mcpNotice.value = error.message
  } finally {
    mcpSaving.value = false
  }
}

// ---------- 清洗管理 ----------
const cleaningReport = ref(null)
const cleaningRules = ref([])
const cleaningNotice = ref('')
const cleaningRunning = ref(false)

async function loadCleaning() {
  try {
    const result = await request('/api/cleaning/report')
    cleaningReport.value = result.report
    cleaningNotice.value = result.message
  } catch (error) {
    cleaningNotice.value = error.message
  }
  try {
    cleaningRules.value = (await request('/api/cleaning/rules')).rules
  } catch (error) {
    // 规则加载失败不影响主流程
  }
}

async function runCleaning() {
  cleaningRunning.value = true
  cleaningNotice.value = '正在重新清洗并重建索引...'
  try {
    const result = await request('/api/cleaning/run', { method: 'POST' })
    cleaningNotice.value = result.message
    libraryNotice.value = result.message
  } catch (error) {
    cleaningNotice.value = error.message
  } finally {
    cleaningRunning.value = false
  }
}
const fileInput = ref(null)
const messagePanel = ref(null)

const chatModels = computed(() => [...new Set([status.value.chat_model, 'gpt-5.6-mini', 'gpt-5.2-pro'].filter(Boolean))])
const embeddingModels = computed(() => [...new Set([status.value.embedding_model, 'bge-large-zh-v1.5', 'm3e-base'].filter(Boolean))])
const currentView = computed(() => views.find((view) => view.id === activeView.value))
// 由后端 /api/status 返回，保证与后端支持格式一致
const acceptedExtensions = computed(() => (status.value.supported_extensions?.length
  ? status.value.supported_extensions.map((extension) => `.${extension}`).join(',')
  : '.md,.txt,.pdf,.docx'))

function extensionOf(name) {
  return (name.split('.').pop() || '').toUpperCase()
}

watch(theme, (value) => {
  document.documentElement.dataset.theme = value
  localStorage.setItem('kb-theme', value)
})

async function request(path, options) {
  const response = await fetch(path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || '请求失败，请稍后重试。')
  }
  return response.json()
}

async function loadStatus() {
  try {
    status.value = await request('/api/status')
    selectedModel.value ||= status.value.chat_model
    selectedEmbedding.value ||= status.value.embedding_model
    selectedProvider.value = status.value.embedding_provider === 'huggingface' ? 'ModelScope' : 'OpenAI'
  } catch (error) {
    status.value.index_status = error.message
  }
}

async function loadDocuments() {
  try {
    documents.value = (await request('/api/documents')).documents
  } catch (error) {
    libraryNotice.value = error.message
  }
}

function scrollMessages() {
  nextTick(() => messagePanel.value?.scrollTo({ top: messagePanel.value.scrollHeight, behavior: 'smooth' }))
}

async function sendQuestion(question = prompt.value) {
  const text = question.trim()
  if (!text || loading.value) return

  // 会话内多轮记忆：把本次之前的历史消息（最近 12 条）随请求带给后端
  const history = messages.value
    .filter((message) => !message.pending && (message.content || message.webResult?.answer))
    .slice(-12)
    .map((message) => ({ role: message.role, content: message.content || message.webResult?.answer || '' }))

  prompt.value = ''
  messages.value.push({ id: crypto.randomUUID(), role: 'user', content: text })
  const answer = { id: crypto.randomUUID(), role: 'assistant', content: '', references: [], status: `正在检索 ${retrievalK.value} 个片段...`, pending: true, webResult: null }
  messages.value.push(answer)
  loading.value = true
  scrollMessages()

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: text, k: retrievalK.value, rerank: rerank.value, history }),
    })
    if (!response.ok || !response.body) throw new Error('无法连接到知识库服务。')

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const events = buffer.split('\n\n')
      buffer = events.pop()
      for (const event of events) {
        const line = event.split('\n').find((item) => item.startsWith('data: '))
        if (!line) continue
        const payload = JSON.parse(line.slice(6))
        if (payload.type === 'status') answer.status = payload.message
        if (payload.type === 'token') answer.content += payload.content
        if (payload.type === 'sources') answer.references = payload.references
        if (payload.type === 'web_result') { answer.webResult = payload; answer.status = '知识库助手 · 网络搜索' }
        if (payload.type === 'error') throw new Error(payload.message)
        scrollMessages()
      }
    }
    answer.status = '知识库助手 · 已完成检索'
  } catch (error) {
    answer.content = `抱歉，生成回答时出现问题：${error.message}`
    answer.status = '回答失败'
  } finally {
    answer.pending = false
    loading.value = false
    scrollMessages()
  }
}

async function saveWebResult(message) {
  if (!message.webResult || message.webSaving) return
  message.webSaving = true
  message.webSaveError = ''
  try {
    const result = await request('/api/web-search/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: message.webResult.question, answer: message.webResult.answer, sources: message.webResult.sources }),
    })
    message.webSaved = true
    message.webFilename = result.filename
    libraryNotice.value = result.message
    await Promise.all([loadStatus(), loadDocuments()])
  } catch (error) {
    message.webSaveError = error.message
  } finally {
    message.webSaving = false
  }
}

async function uploadFiles(event) {
  const files = [...event.target.files]
  if (!files.length) return
  const form = new FormData()
  files.forEach((file) => form.append('files', file))
  libraryNotice.value = '正在导入并更新索引...'
  try {
    const result = await request('/api/documents', { method: 'POST', body: form })
    libraryNotice.value = result.message
    await Promise.all([loadStatus(), loadDocuments()])
  } catch (error) {
    libraryNotice.value = error.message
  } finally {
    event.target.value = ''
  }
}

async function rebuildIndex() {
  libraryNotice.value = '正在重建索引...'
  try {
    const result = await request('/api/rebuild', { method: 'POST' })
    status.value = result
    libraryNotice.value = result.message
  } catch (error) {
    libraryNotice.value = error.message
  }
}

onMounted(async () => {
  document.documentElement.dataset.theme = theme.value
  await Promise.all([loadStatus(), loadDocuments()])
  loadCleaning()
  loadEvalSamples()
  loadLogs()
})
</script>

<template>
  <main class="app-shell">
    <aside class="sidebar">
      <div class="brand"><span class="brand-mark">KB</span><div><strong>Knowledge Base</strong><small>个人知识库</small></div></div>
      <nav aria-label="主导航">
        <button v-for="view in views" :key="view.id" class="nav-item" :class="{ active: activeView === view.id }" @click="activeView = view.id"><svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in view.icon" :key="index" :d="path" /></svg>{{ view.label }}</button>
      </nav>
      <section class="side-section"><p>模型配置</p><label>对话模型<select v-model="selectedModel"><option v-for="model in chatModels" :key="model">{{ model }}</option></select></label><label>嵌入模型<select v-model="selectedEmbedding"><option v-for="model in embeddingModels" :key="model">{{ model }}</option></select></label><label>嵌入提供商<select v-model="selectedProvider"><option>HuggingFace</option><option>ModelScope</option><option>OpenAI</option></select></label></section>
      <section class="side-section"><p>检索参数</p><label class="range-label">检索片段数 <strong>{{ retrievalK }}</strong><input v-model.number="retrievalK" type="range" min="1" max="20" /></label><label class="switch-row">重排序 (Rerank)<button class="switch" :class="{ on: rerank }" :aria-pressed="rerank" @click="rerank = !rerank"><span /></button></label><small>{{ rerank ? '已开启' : '已关闭' }}</small></section>
      <section class="side-section maintenance"><p>知识库维护</p><input ref="fileInput" class="sr-only" type="file" multiple :accept="acceptedExtensions" @change="uploadFiles" /><button class="button primary" @click="fileInput?.click()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in uiIcons.upload" :key="index" :d="path" /></svg>导入文档</button><button class="button" @click="rebuildIndex"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in uiIcons.refresh" :key="index" :d="path" /></svg>重新加载知识库</button><span class="status-line"><i />{{ libraryNotice }}</span></section>
      <button class="theme-toggle" @click="theme = theme === 'dark' ? 'light' : 'dark'"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in (theme === 'dark' ? uiIcons.sun : uiIcons.moon)" :key="index" :d="path" /></svg><span>{{ theme === 'dark' ? '切换至浅色模式' : '切换至深色模式' }}</span></button>
    </aside>

    <section class="workspace">
      <header class="topbar"><div><h1>{{ activeView === 'chat' ? '我的个人知识库' : currentView.label }}</h1><p>{{ status.document_count }} 份文档 · {{ status.chunk_count }} 个片段 · {{ status.index_status }}</p></div><div class="topbar-status"><span class="pill">{{ selectedModel }}</span><span class="pill" :class="status.rag_ready ? 'ready' : 'pending'">{{ status.rag_ready ? 'RAG 就绪' : '正在连接' }}</span></div></header>

      <section v-if="activeView === 'chat'" ref="messagePanel" class="chat-area">
        <div v-if="!messages.length" class="welcome"><span class="welcome-icon">KB</span><h2>今天想了解什么？</h2><p>我会从已索引的资料中检索答案，并为每个回答保留可追溯的来源引用。</p><div class="suggestions"><button v-for="question in suggestedQuestions" :key="question" @click="sendQuestion(question)">{{ question }}</button></div></div>
        <article v-for="message in messages" :key="message.id" class="message" :class="message.role"><div class="avatar">{{ message.role === 'user' ? '你' : 'KB' }}</div><div class="bubble"><p v-if="message.role === 'assistant'" class="message-label">{{ message.status }}</p><div v-if="message.role === 'assistant'" class="message-content markdown" v-html="renderMarkdown(message.content)"></div><p v-else class="message-content">{{ message.content }}</p><span v-if="message.pending" class="typing" /><div v-if="message.references?.length" class="references"><span v-for="reference in message.references" :key="`${reference.source}-${reference.chunk}`">{{ reference.source }} · 片段 {{ reference.chunk }}</span></div><div v-if="message.webResult" class="web-result"><p class="web-result-label">来源：网络搜索</p><a v-for="(source, index) in message.webResult.sources" :key="index" :href="source.link" target="_blank" rel="noopener">{{ source.title || source.link }}</a><button v-if="!message.webSaved" class="button save-button" :disabled="message.webSaving" @click="saveWebResult(message)">{{ message.webSaving ? '保存中...' : '保存到知识库' }}</button><span v-else class="saved-note">已保存：{{ message.webFilename }}</span><span v-if="message.webSaveError" class="error-note">{{ message.webSaveError }}</span></div></div></article>
      </section>

      <section v-else-if="activeView === 'library'" class="panel"><h2>已导入文档</h2><p class="panel-description">所有文档在导入后会被切分为可检索片段，回答将显示对应来源。</p><div v-if="documents.length" class="document-list"><div v-for="document in documents" :key="document.name" class="document-row"><span class="file-badge">{{ extensionOf(document.name) }}</span><div><strong>{{ document.name }}</strong><small>{{ Math.max(1, Math.round(document.size / 1024)) }} KB</small></div></div></div><p v-else class="empty-note">尚未导入文档。</p></section>

      <section v-else-if="activeView === 'search'" class="panel"><h2>检索测试</h2><p class="panel-description">输入问题，直接查看将用于 RAG 回答的文档来源。</p><div class="search-form"><input v-model="searchQuery" placeholder="例如：文档中的性能优化建议是什么？" @keyup.enter="runSearch" /><button class="button primary" :disabled="searchLoading" @click="runSearch">{{ searchLoading ? '检索中...' : '开始检索' }}</button></div><div v-if="searchResults.length" class="search-results"><p>命中 {{ searchResults.length }} 个片段<span v-if="searchMeta"> · {{ searchMeta.method }} · {{ searchMeta.elapsed_ms }} ms</span></p><span v-for="(hit, index) in searchResults" :key="`${hit.source}-${index}`">{{ hit.source }} · 得分 {{ hit.score }}</span></div></section>

      <section v-else-if="activeView === 'retrieval'" class="panel">
        <h2>检索服务</h2>
        <p class="panel-description">向量 + BM25 混合检索（RRF 融合）与启发式重排，可评测检索质量并查看最近检索记录。</p>
        <div class="retrieval-options">
          <label class="option-row">混合检索<button class="switch" :class="{ on: searchHybrid }" :aria-pressed="searchHybrid" @click="searchHybrid = !searchHybrid"><span /></button></label>
          <label class="option-row">启发式重排<button class="switch" :class="{ on: searchRerank }" :aria-pressed="searchRerank" @click="searchRerank = !searchRerank"><span /></button></label>
          <div class="extension-filter"><span>按类型过滤</span><label v-for="extension in status.supported_extensions" :key="extension" class="check-item"><input type="checkbox" :value="extension" v-model="searchExtensions" />{{ extension }}</label></div>
        </div>
        <div class="search-form"><input v-model="searchQuery" placeholder="输入查询，回车或点击开始检索..." @keyup.enter="runSearch" /><button class="button primary" :disabled="searchLoading" @click="runSearch">{{ searchLoading ? '检索中...' : '开始检索' }}</button></div>
        <p v-if="searchMeta" class="search-meta">命中 {{ searchMeta.count }} 条 · {{ searchMeta.method }} · {{ searchMeta.elapsed_ms }} ms</p>
        <div v-if="searchResults.length" class="hit-list"><div v-for="(hit, index) in searchResults" :key="`${hit.source}-${index}`" class="hit-row"><div class="hit-head"><span class="pill">{{ hit.source }}</span><span class="hit-score">{{ hit.score }} · {{ hit.origin }}</span></div><p class="hit-content">{{ hit.content }}</p></div></div>
        <h3 class="sub-title">检索质量评测</h3>
        <p class="panel-description">基于内置文档的样例评测集，计算 hit-rate@k 与 MRR@k。</p>
        <div class="eval-actions"><button class="button" :disabled="evalRunning" @click="loadEvalSamples">加载内置评测集</button><button class="button primary" :disabled="evalRunning || !evalCases.length" @click="runEval">{{ evalRunning ? '评测中...' : `运行评测（${evalCases.length} 条）` }}</button></div>
        <div v-if="evalResult" class="stat-cards">
          <div class="stat-card"><strong>{{ evalResult.metrics['hit_rate@k'] }}</strong><span>hit-rate@{{ evalResult.metrics.k }}</span></div>
          <div class="stat-card"><strong>{{ evalResult.metrics['mrr@k'] }}</strong><span>MRR@{{ evalResult.metrics.k }}</span></div>
          <div class="stat-card"><strong>{{ evalResult.metrics.hits }}/{{ evalResult.metrics.total_cases }}</strong><span>命中用例</span></div>
          <div class="stat-card"><strong>{{ evalResult.metrics.avg_elapsed_ms }} ms</strong><span>平均耗时</span></div>
        </div>
        <div v-if="evalResult" class="eval-details"><div v-for="detail in evalResult.details" :key="detail.query" class="eval-row"><span class="pill" :class="{ ready: detail.hit }">{{ detail.hit ? '命中' : '未命中' }}</span><span class="eval-query">{{ detail.query }}</span><span class="log-meta">{{ detail.rank ? `第 ${detail.rank} 位` : '未召回' }} · {{ detail.elapsed_ms }} ms</span></div></div>
        <h3 class="sub-title">最近检索</h3>
        <div v-if="retrievalLogs.length" class="log-list"><div v-for="(log, index) in retrievalLogs" :key="`${log.time}-${index}`" class="log-row"><span class="log-time">{{ log.time }}</span><span class="log-query">{{ log.query }}</span><span class="pill">{{ log.method }}</span><span class="log-meta">{{ log.hits }} 条 · {{ log.elapsed_ms }} ms</span></div></div>
        <p v-else class="empty-note">暂无检索记录。</p>
        <h3 class="sub-title">联网搜索（MCP）</h3>
        <p class="panel-description">通过 MCP 搜索服务器联网搜索，结果可一键添加到知识库（写入 docs/联网搜索/ 并自动增量索引）。</p>
        <div class="search-form"><input v-model="mcpQuery" placeholder="输入搜索关键词，例如：Nginx 502 排查步骤..." @keyup.enter="runMcpSearch" /><button class="button primary" :disabled="mcpLoading" @click="runMcpSearch">{{ mcpLoading ? '搜索中...' : '联网搜索' }}</button></div>
        <p v-if="mcpNotice" class="notice">{{ mcpNotice }}</p>
        <div v-if="mcpResults.length" class="hit-list">
          <div v-for="(item, index) in mcpResults" :key="index" class="hit-row">
            <div class="hit-head mcp-head"><span class="pill">{{ index + 1 }}</span><a class="hit-link" :href="item.link" target="_blank" rel="noopener">{{ item.title || item.link }}</a></div>
            <p class="hit-content">{{ item.snippet }}</p>
            <span class="hit-score hit-url">{{ item.link }}</span>
          </div>
          <div class="eval-actions"><button class="button primary" :disabled="mcpSaving" @click="saveMcpResults">{{ mcpSaving ? '保存中...' : `添加到知识库（${mcpResults.length} 条结果）` }}</button></div>
        </div>
      </section>

      <section v-else-if="activeView === 'cleaning'" class="panel">
        <h2>清洗管理</h2>
        <p class="panel-description">文档入库时自动执行清洗：文本规范化、噪声行过滤、短片段过滤与去重。重新清洗后索引会在下一次请求时重建。</p>
        <div class="cleaning-actions"><button class="button primary" :disabled="cleaningRunning" @click="runCleaning"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in uiIcons.refresh" :key="index" :d="path" /></svg>{{ cleaningRunning ? '清洗中...' : '重新清洗并重建索引' }}</button><span class="notice">{{ cleaningNotice }}</span></div>
        <div v-if="cleaningReport" class="stat-cards">
          <div class="stat-card"><strong>{{ cleaningReport.totals.documents }}</strong><span>文档数</span></div>
          <div class="stat-card"><strong>{{ cleaningReport.totals.loaded_segments }}</strong><span>原始片段</span></div>
          <div class="stat-card"><strong>{{ cleaningReport.totals.kept_segments }}</strong><span>保留片段</span></div>
          <div class="stat-card"><strong>{{ cleaningReport.totals.removed_short + cleaningReport.totals.deduplicated }}</strong><span>清理片段</span></div>
          <div class="stat-card"><strong>{{ cleaningReport.totals.removed_noise_lines }}</strong><span>噪声行</span></div>
        </div>
        <div v-if="cleaningReport" class="data-table-wrap"><table class="data-table"><thead><tr><th>文档</th><th>原始片段</th><th>保留</th><th>噪声行</th><th>短片段</th><th>去重</th></tr></thead><tbody><tr v-for="document in cleaningReport.documents" :key="document.source"><td class="mono">{{ document.source }}</td><td>{{ document.loaded_segments }}</td><td>{{ document.kept_segments }}</td><td>{{ document.removed_noise_lines }}</td><td>{{ document.removed_short }}</td><td>{{ document.deduplicated }}</td></tr></tbody></table></div>
        <p v-else class="empty-note">尚未生成清洗报告。导入文档或点击「重新清洗并重建索引」后生成。</p>
        <h3 class="sub-title">清洗规则</h3>
        <div class="rule-list"><div v-for="rule in cleaningRules" :key="rule.id" class="rule-item"><strong>{{ rule.name }}</strong><span>{{ rule.description }}</span><span class="pill" :class="{ ready: rule.default }">{{ rule.default ? '已启用' : '未启用' }}</span></div></div>
      </section>

      <section v-else class="panel"><h2>设置</h2><p class="panel-description">模型与嵌入提供商的实际配置由项目根目录的 <code>.env</code> 控制。此页面中的选择用于预览当前 UI 状态。</p><div class="setting-summary"><span>当前对话模型</span><strong>{{ status.chat_model }}</strong><span>当前嵌入模型</span><strong>{{ status.embedding_model }}</strong></div></section>

      <form v-if="activeView === 'chat'" class="composer" @submit.prevent="sendQuestion()"><input v-model="prompt" :disabled="loading" placeholder="问我任何关于你文档里的问题..." /><button type="submit" class="send" :disabled="loading || !prompt.trim()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in uiIcons.send" :key="index" :d="path" /></svg><span class="sr-only">发送</span></button><small>检索 {{ retrievalK }} 个片段 · {{ selectedEmbedding }} · {{ status.document_count }} 份文档</small></form>
    </section>
  </main>
</template>
