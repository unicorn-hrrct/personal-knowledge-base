// 轻量 Markdown 渲染器（无第三方依赖）。
// 用于把模型回答渲染成加粗、列表、代码块、表格等排版。
// 安全策略：所有文本先做 HTML 转义，再按固定规则替换为固定标签，避免 XSS。

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInline(text) {
  let value = escapeHtml(text)
  // 先占位保护行内代码，避免其中的星号等被当成格式解析
  const codeSpans = []
  value = value.replace(/`([^`]+)`/g, (_, code) => {
    codeSpans.push(code)
    return `\u0000${codeSpans.length - 1}\u0000`
  })
  value = value
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/(^|[\s(（])(https?:\/\/[^\s<)）]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>')
  return value.replace(/\u0000(\d+)\u0000/g, (_, index) => `<code>${codeSpans[Number(index)]}</code>`)
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line)
}

function splitTableRow(line) {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim())
}

function renderBlocks(text) {
  const lines = text.split('\n')
  const output = []
  let paragraph = []
  const flushParagraph = () => {
    if (paragraph.length) {
      output.push(`<p>${paragraph.map(renderInline).join('<br>')}</p>`)
      paragraph = []
    }
  }

  let index = 0
  while (index < lines.length) {
    const line = lines[index]
    if (!line.trim()) {
      flushParagraph()
      index += 1
      continue
    }

    // 标题
    const heading = line.match(/^\s{0,3}(#{1,5})\s+(.*)$/)
    if (heading) {
      flushParagraph()
      const level = Math.min(heading[1].length + 1, 5) // 气泡内标题缩小一级
      output.push(`<h${level}>${renderInline(heading[2])}</h${level}>`)
      index += 1
      continue
    }

    // 水平线
    if (/^\s{0,3}([-*_])\s*(\1\s*){2,}$/.test(line)) {
      flushParagraph()
      output.push('<hr>')
      index += 1
      continue
    }

    // 引用
    if (/^\s*>\s?/.test(line)) {
      flushParagraph()
      const quote = []
      while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
        quote.push(lines[index].replace(/^\s*>\s?/, ''))
        index += 1
      }
      output.push(`<blockquote>${renderBlocks(quote.join('\n'))}</blockquote>`)
      continue
    }

    // 无序列表
    if (/^\s*[-*+]\s+/.test(line)) {
      flushParagraph()
      const items = []
      while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
        items.push(lines[index].replace(/^\s*[-*+]\s+/, ''))
        index += 1
      }
      output.push(`<ul>${items.map((item) => `<li>${renderInline(item)}</li>`).join('')}</ul>`)
      continue
    }

    // 有序列表
    if (/^\s*\d+[.)]\s+/.test(line)) {
      flushParagraph()
      const items = []
      while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
        items.push(lines[index].replace(/^\s*\d+[.)]\s+/, ''))
        index += 1
      }
      output.push(`<ol>${items.map((item) => `<li>${renderInline(item)}</li>`).join('')}</ol>`)
      continue
    }

    // 表格：当前行含 | 且下一行是分隔行
    if (line.includes('|') && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
      flushParagraph()
      const headerCells = splitTableRow(line)
      index += 2
      const rows = []
      while (index < lines.length && lines[index].includes('|') && lines[index].trim()) {
        rows.push(splitTableRow(lines[index]))
        index += 1
      }
      const thead = `<thead><tr>${headerCells.map((cell) => `<th>${renderInline(cell)}</th>`).join('')}</tr></thead>`
      const tbody = `<tbody>${rows
        .map((cells) => `<tr>${cells.map((cell) => `<td>${renderInline(cell)}</td>`).join('')}</tr>`)
        .join('')}</tbody>`
      output.push(`<table>${thead}${tbody}</table>`)
      continue
    }

    // 普通段落
    paragraph.push(line)
    index += 1
  }
  flushParagraph()
  return output.join('')
}

export function renderMarkdown(source) {
  const text = String(source ?? '')
  const output = []
  let rest = text

  while (rest.length) {
    const fence = rest.indexOf('```')
    if (fence === -1) {
      output.push(renderBlocks(rest))
      break
    }
    output.push(renderBlocks(rest.slice(0, fence)))
    const after = rest.slice(fence + 3)
    const close = after.indexOf('```')
    if (close === -1) {
      // 流式输出时未闭合的代码块：先按代码块显示
      const code = after.replace(/^[\w+-]*\n/, '')
      output.push(`<pre><code>${escapeHtml(code)}</code></pre>`)
      break
    }
    const inner = after.slice(0, close)
    const language = inner.match(/^[\w+-]*\n/)
    const code = language ? inner.slice(language[0].length) : inner
    output.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ''))}</code></pre>`)
    rest = after.slice(close + 3)
  }
  return output.join('')
}
