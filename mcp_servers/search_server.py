"""MCP 搜索服务器：基于 Bing 网页版（cn.bing.com）提供 web_search 工具。

通过 stdio 协议供 LangChain（langchain-mcp-adapters）加载，绕开
DuckDuckGo 在部分网络环境不可达的问题。Bing 网页版国内可直接访问，
无需 API Key 与代理。

启动方式：
    venv\\Scripts\\python.exe -m mcp_servers.search_server
"""
from __future__ import annotations

import json
import logging

import httpx
from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

BING_SEARCH_URL = "https://cn.bing.com/search"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

mcp = FastMCP("kb-search-server")


def _parse_bing_html(html: str, max_results: int) -> list[dict]:
    """从 Bing 搜索结果页 HTML 中提取标题/链接/摘要。"""
    if not html or not html.strip():
        return []
    from lxml import html as lxml_html

    tree = lxml_html.fromstring(html)
    results = []
    for li in tree.xpath('//li[contains(concat(" ", normalize-space(@class), " "), " b_algo ")]'):
        if len(results) >= max_results:
            break
        anchors = li.xpath(".//h2/a")
        if not anchors:
            continue
        link = anchors[0].get("href") or ""
        title = " ".join(anchors[0].text_content().split())
        snippet = ""
        paragraphs = li.xpath(".//p")
        if paragraphs:
            snippet = " ".join(paragraphs[0].text_content().split())
        results.append({"title": title, "link": link, "snippet": snippet})
    return results


def _bing_search(query: str, max_results: int) -> list[dict]:
    """请求 Bing 网页版搜索并解析结果。失败时抛异常由上层降级。"""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    params = {"q": query, "count": max_results}
    with httpx.Client(timeout=15, follow_redirects=True, headers=headers) as client:
        response = client.get(BING_SEARCH_URL, params=params)
        response.raise_for_status()
    return _parse_bing_html(response.text, max_results)


@mcp.tool()
def web_search(query: str, max_results: int = 5) -> str:
    """通过网络搜索查询问题，返回 JSON 数组：[{"title", "link", "snippet"}]。

    参数:
        query: 搜索关键词（用户问题原文即可）
        max_results: 最多返回的结果条数（1-10）
    """
    try:
        results = _bing_search(query, max(1, min(int(max_results), 10)))
    except Exception as error:  # noqa: BLE001 - 搜索失败必须降级而非中断
        logger.warning("Bing 搜索失败: %s", error)
        return json.dumps([], ensure_ascii=False)
    return json.dumps(results, ensure_ascii=False)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    mcp.run(transport="stdio")
