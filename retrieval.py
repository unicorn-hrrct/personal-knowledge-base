"""检索服务：混合检索、启发式重排、评测与日志。

- 分词：英文/数字按词、中文按 bigram，无词典依赖
- BM25Index：标准库实现的 Okapi BM25（含 postings 正排索引）
- hybrid_search：向量检索与 BM25 检索经 RRF 融合，支持启发式重排与扩展名过滤
- evaluate_retrieval：hit-rate@k 与 MRR@k 评测
- 检索日志：内存环形缓冲 + jsonl 持久化（可选）

模块仅依赖标准库。vectorstore 按鸭子类型处理：
- `similarity_search_with_relevance_scores(query, k)` -> [(doc, score)]
- `_collection.get(include=["documents", "metadatas"])` -> dict
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from collections import Counter, defaultdict, deque
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+")
_RRF_K = 60

# ---------- 评测样例（基于 docs/ 内置文档，可在检索服务视图中一键运行） ----------
# 设计原则：
# - 覆盖 docs/ 下全部可检索文档（Android 系列 14 篇 + 运维知识手册/故障案例集 + 联网搜索文档）
# - 问题类型多样：直接提问、专业术语、跨文档多来源（relevant_sources 可多个）、口语化同义改写
# - 注意：docs/ 下两份网络学习 PDF 为扫描版（无文本层），未进入索引，不作为评测来源
SAMPLE_EVAL_CASES = [
    # —— Android 系列：基础直问 ——
    {"query": "Android 应用开发的核心组件有哪些？", "relevant_sources": ["01_android_overview.md"]},
    {"query": "Kotlin 的空安全是怎么实现的？", "relevant_sources": ["02_kotlin_basics.md"]},
    {"query": "Activity 的生命周期回调有哪些？", "relevant_sources": ["03_activity_fragment_lifecycle.md"]},
    {"query": "Android 有哪两种 UI 开发方式？", "relevant_sources": ["04_ui_development.md"]},
    {"query": "Jetpack Compose 是什么？", "relevant_sources": ["05_jetpack_compose.md"]},
    {"query": "MVVM 架构和 Repository 模式怎么用？", "relevant_sources": ["06_architecture_components.md"]},
    {"query": "Android 数据存储有哪些方案？", "relevant_sources": ["07_data_storage.md"]},
    {"query": "Android 网络请求怎么做？", "relevant_sources": ["08_networking.md"]},
    {"query": "Android 后台任务有哪些实现方式？", "relevant_sources": ["09_background_processing.md"]},
    {"query": "如何提升 Android 应用的性能？", "relevant_sources": ["10_performance.md"]},
    {"query": "Android 单元测试怎么做？", "relevant_sources": ["11_testing.md"]},
    {"query": "如何用 Gradle 构建项目？", "relevant_sources": ["12_build_system_gradle.md"]},
    {"query": "Android 常用的第三方库有哪些？", "relevant_sources": ["13_common_libraries.md"]},
    {"query": "Android 开发有哪些最佳实践？", "relevant_sources": ["14_best_practices.md"]},
    # —— 运维知识 / 故障案例（新增文档）——
    {"query": "运维故障处理的五步法是什么？", "relevant_sources": ["运维知识手册.md"]},
    {"query": "监控告警的黄金四指标是什么？", "relevant_sources": ["运维知识手册.md"]},
    {"query": "服务器磁盘写满导致服务不可用，怎么排查？", "relevant_sources": ["运维故障案例集.md"]},
    {"query": "Kubernetes Pod 一直 CrashLoopBackOff 怎么处理？", "relevant_sources": ["运维故障案例集.md"]},
    {"query": "HTTPS 证书过期有什么现象，怎么预防？", "relevant_sources": ["运维故障案例集.md"]},
    # —— 跨文档 / 多来源 ——
    {"query": "Nginx 502 排查步骤", "relevant_sources": ["运维故障案例集.md", "联网搜索/2026-12-28-Nginx-502-排查步骤.md"]},
    {"query": "Room 数据库在数据存储和架构组件里怎么用？", "relevant_sources": ["07_data_storage.md", "06_architecture_components.md"]},
    # —— 口语化改写 / 同义提问 ——
    {"query": "手机 App 内存泄漏和卡顿怎么优化？", "relevant_sources": ["10_performance.md"]},
    {"query": "App 退到后台之后任务怎么保证可靠执行？", "relevant_sources": ["09_background_processing.md"]},
    {"query": "用 Retrofit 和 OkHttp 做网络请求、解析 JSON", "relevant_sources": ["08_networking.md", "13_common_libraries.md"]},
]


def tokenize(text: str) -> list[str]:
    """中英文分词：ASCII 词转小写，中文按 bigram（单字保留）。"""
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(text or ""):
        word = match.group(0)
        if word.isascii():
            tokens.append(word.lower())
        elif len(word) == 1:
            tokens.append(word)
        else:
            tokens.extend(word[i : i + 2] for i in range(len(word) - 1))
    return tokens


class BM25Index:
    """Okapi BM25 检索索引（纯标准库实现）。"""

    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75):
        self.documents = list(documents)
        self.k1 = k1
        self.b = b
        self.corpus = [tokenize(doc) for doc in self.documents]
        self.doc_count = len(self.corpus)
        self.doc_lengths = [len(tokens) for tokens in self.corpus]
        self.avg_length = sum(self.doc_lengths) / max(1, self.doc_count)
        # postings: term -> {doc_id: tf}
        self.postings: dict[str, dict[int, int]] = {}
        for doc_id, tokens in enumerate(self.corpus):
            for term, tf in Counter(tokens).items():
                self.postings.setdefault(term, {})[doc_id] = tf
        # idf（平滑版）
        self.idf = {
            term: math.log(1 + (self.doc_count - len(docs) + 0.5) / (len(docs) + 0.5))
            for term, docs in self.postings.items()
        }

    def search(self, query: str, k: int = 10) -> list[tuple[int, float]]:
        """返回 [(corpus 下标, BM25 分数)]，按分数降序，最多 k 条。"""
        scores: defaultdict[int, float] = defaultdict(float)
        for term in tokenize(query):
            idf = self.idf.get(term)
            if not idf:
                continue
            for doc_id, tf in self.postings.get(term, {}).items():
                length = self.doc_lengths[doc_id]
                denominator = tf + self.k1 * (1 - self.b + self.b * length / self.avg_length)
                scores[doc_id] += idf * tf * (self.k1 + 1) / denominator
        ranked = sorted(scores.items(), key=lambda item: -item[1])
        return ranked[:k]


def rrf_fuse(ranked_lists: list[list[tuple[int, float]]], k: int = _RRF_K) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion：融合多路排序结果，返回 [(doc_id, 融合分)] 降序。"""
    fused: defaultdict[int, float] = defaultdict(float)
    for ranked in ranked_lists:
        for rank, (doc_id, _score) in enumerate(ranked):
            fused[doc_id] += 1.0 / (k + rank + 1)
    return sorted(fused.items(), key=lambda item: -item[1])


def heuristic_rerank(hits: list[dict], query: str) -> list[dict]:
    """启发式轻量重排：融合检索分数 + 查询词覆盖率 + 词密度 + 来源匹配。

    纯本地计算，无额外依赖与延迟。修改 hit 的 score 为重排综合分，
    原始检索分数保留在 retrieval_score。
    """
    query_tokens = set(tokenize(query))
    if not query_tokens:
        return hits
    for hit in hits:
        content_tokens = tokenize(hit["content"])
        content_set = set(content_tokens)
        overlap = len(query_tokens & content_set)
        coverage = overlap / len(query_tokens)
        density = overlap / max(1, len(content_tokens))
        source_lower = str(hit.get("source", "")).lower()
        source_bonus = 0.15 * sum(
            1 for token in query_tokens if token.isascii() and len(token) > 2 and token in source_lower
        )
        hit["retrieval_score"] = round(float(hit.get("retrieval_score", hit.get("score", 0.0))), 4)
        hit["score"] = round(hit["retrieval_score"] + coverage * 0.8 + density * 0.5 + source_bonus, 4)
    hits.sort(key=lambda item: -item["score"])
    return hits


# ---------- BM25 索引缓存（按 vectorstore 身份与文档数缓存） ----------
_bm25_cache: dict[tuple, dict] = {}
_cache_lock = threading.Lock()


def clear_bm25_cache() -> None:
    """清空 BM25 索引缓存（文档变更后调用）。"""
    with _cache_lock:
        _bm25_cache.clear()
    logger.info("BM25 索引缓存已清空")


def _get_bm25(vectorstore, corpus: list[dict]) -> BM25Index:
    key = (id(vectorstore), len(corpus))
    with _cache_lock:
        cached = _bm25_cache.get(key)
        if cached is not None and cached["size"] == len(corpus):
            return cached["index"]
    index = BM25Index([item["content"] for item in corpus])
    with _cache_lock:
        _bm25_cache[key] = {"size": len(corpus), "index": index}
    return index


# ---------- vectorstore 适配 ----------
def _get_corpus(vectorstore) -> list[dict]:
    """从 vectorstore 拉取全部片段（content/source/metadata）。"""
    collection = getattr(vectorstore, "_collection", None)
    if collection is None:
        return []
    data = collection.get(include=["documents", "metadatas"])
    documents = data.get("documents") or []
    metadatas = data.get("metadatas") or []
    corpus = []
    for content, metadata in zip(documents, metadatas):
        metadata = metadata or {}
        corpus.append(
            {
                "content": content or "",
                "source": str(metadata.get("source", "")),
                "metadata": dict(metadata),
            }
        )
    return corpus


def _corpus_key(corpus: list[dict]) -> dict[tuple, int]:
    """(content, source) -> corpus 下标，用于对齐向量检索结果。"""
    return {(item["content"], item["source"]): index for index, item in enumerate(corpus)}


def _hit_from_corpus(item: dict, score: float, origin: str) -> dict:
    return {
        "content": item["content"],
        "source": item["source"],
        "metadata": item["metadata"],
        "score": round(float(score), 4),
        "retrieval_score": round(float(score), 4),
        "origin": origin,
    }


def _hit_from_doc(doc, score: float, origin: str) -> dict:
    metadata = dict(getattr(doc, "metadata", None) or {})
    return {
        "content": getattr(doc, "page_content", "") or "",
        "source": str(metadata.get("source", "")),
        "metadata": metadata,
        "score": round(float(score), 4),
        "retrieval_score": round(float(score), 4),
        "origin": origin,
    }


def _normalize_extensions(extensions) -> set[str]:
    if not extensions:
        return set()
    normalized = set()
    for extension in extensions:
        extension = str(extension).strip().lower()
        if not extension:
            continue
        normalized.add(extension if extension.startswith(".") else f".{extension}")
    return normalized


def diversify_by_source(hits: list[dict], max_per_source: int = 1) -> list[dict]:
    """同一来源最多保留 max_per_source 条（保持原顺序），避免单个文档占满 top-k。"""
    if max_per_source <= 0:
        return hits
    counts: dict[str, int] = {}
    kept: list[dict] = []
    for hit in hits:
        source = str(hit.get("source", ""))
        if counts.get(source, 0) >= max_per_source:
            continue
        counts[source] = counts.get(source, 0) + 1
        kept.append(hit)
    return kept


def hybrid_search(
    vectorstore,
    query: str,
    k: int = 3,
    *,
    hybrid: bool = True,
    rerank: bool = True,
    extensions: list[str] | None = None,
    max_per_source: int | None = None,
) -> dict:
    """混合检索主入口。

    流程：向量召回（k*2）→ 可选 BM25 召回 + RRF 融合 → 可选启发式重排
    → 扩展名过滤 → 来源多样化（同一来源最多 max_per_source 条）→ 截断 k。
    max_per_source 为 None 时按 k 自适应（max(1, k // 2)），传 0 关闭多样化。返回：
    {
      "query", "k", "method", "elapsed_ms",
      "hits": [{"content", "source", "metadata", "score", "retrieval_score", "origin"}],
    }
    """
    started = time.perf_counter()
    fetch_k = max(k * 2, 8)
    allowed = _normalize_extensions(extensions)

    scored = vectorstore.similarity_search_with_relevance_scores(query, k=fetch_k)
    hits: list[dict] = []
    method = "vector"

    # hybrid 模式下取全库语料；语料不可用（无 _collection 或为空）时降级为纯向量检索
    corpus = _get_corpus(vectorstore) if hybrid else []
    if corpus and scored:
        index_by_key = _corpus_key(corpus)
        bm25 = _get_bm25(vectorstore, corpus)
        vector_ranked: list[tuple[int, float]] = []
        for doc, score in scored:
            key = (getattr(doc, "page_content", "") or "", str((doc.metadata or {}).get("source", "")))
            corpus_index = index_by_key.get(key)
            if corpus_index is None:
                logger.warning("向量检索结果未能在语料中对齐，已丢弃: %s", key[1])
                continue
            vector_ranked.append((corpus_index, score))
        bm25_ranked = bm25.search(query, k=fetch_k)
        method = "hybrid(rrf)"
        for corpus_index, fused_score in rrf_fuse([vector_ranked, bm25_ranked]):
            hits.append(_hit_from_corpus(corpus[corpus_index], fused_score, "hybrid"))
    elif scored:
        for doc, score in scored:
            hits.append(_hit_from_doc(doc, score, "vector"))

    if rerank and hits:
        hits = heuristic_rerank(hits, query)
        method += "+rerank"

    if allowed:
        hits = [
            hit for hit in hits
            if Path(hit["source"]).suffix.lower() in allowed
        ]

    # 来源多样化：同一来源不超过上限（None 时按 k 自适应：小 k 更严，大 k 允许同源多段）
    limit_per_source = max(1, k // 2) if max_per_source is None else max_per_source
    if hits and limit_per_source > 0:
        hits = diversify_by_source(hits, limit_per_source)

    hits = hits[:k]
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    return {"query": query, "k": k, "method": method, "elapsed_ms": elapsed_ms, "hits": hits}


# ---------- 评测 ----------
def _source_matches(source: str, relevant: list[str]) -> bool:
    """来源是否命中评测的 relevant_sources（支持文件名或路径片段）。"""
    source = source.replace("\\", "/")
    for rel in relevant:
        rel = rel.replace("\\", "/")
        if rel in source or source in rel:
            return True
    return False


def evaluate_retrieval(
    vectorstore,
    cases: list[dict],
    k: int = 3,
    *,
    hybrid: bool = True,
    rerank: bool = True,
) -> dict:
    """对评测用例集运行检索，返回 hit-rate@k、MRR@k 与逐条明细。

    cases: [{"query": str, "relevant_sources": [str]}]
    """
    details = []
    hit_count = 0
    rr_sum = 0.0
    elapsed_sum = 0.0

    for case in cases:
        result = hybrid_search(vectorstore, case["query"], k=k, hybrid=hybrid, rerank=rerank)
        elapsed_sum += result["elapsed_ms"]
        relevant = case.get("relevant_sources") or []
        ranks = [
            rank
            for rank, hit in enumerate(result["hits"], start=1)
            if _source_matches(hit["source"], relevant)
        ]
        reciprocal_rank = 1.0 / ranks[0] if ranks else 0.0
        hit = bool(ranks)
        hit_count += int(hit)
        rr_sum += reciprocal_rank
        details.append(
            {
                "query": case["query"],
                "hit": hit,
                "rank": ranks[0] if ranks else None,
                "reciprocal_rank": round(reciprocal_rank, 4),
                "elapsed_ms": result["elapsed_ms"],
                "method": result["method"],
                "top_sources": [hit["source"] for hit in result["hits"][:k]],
            }
        )

    total = len(cases)
    return {
        "metrics": {
            "total_cases": total,
            "hits": hit_count,
            "hit_rate@k": round(hit_count / total, 4) if total else 0.0,
            "mrr@k": round(rr_sum / total, 4) if total else 0.0,
            "avg_elapsed_ms": round(elapsed_sum / total, 1) if total else 0.0,
            "k": k,
            "method": f"hybrid(rrf)+rerank" if hybrid and rerank else ("hybrid(rrf)" if hybrid else "vector"),
        },
        "details": details,
    }


# ---------- 检索日志 ----------
_logs: deque[dict] = deque(maxlen=200)
_log_dir: Path | None = None
_log_lock = threading.Lock()


def configure_log_dir(path: Path | None) -> None:
    """设置检索日志的持久化目录（None 表示仅内存）。

    目录在首次写入日志时才创建，模块导入本身无文件系统副作用。
    """
    global _log_dir
    _log_dir = Path(path) if path else None


def log_retrieval(entry: dict) -> None:
    """记录一次检索（内存环形缓冲 + jsonl 追加持久化）。"""
    entry.setdefault("time", datetime.now().isoformat(timespec="seconds"))
    with _log_lock:
        _logs.append(entry)
        if _log_dir:
            try:
                _log_dir.mkdir(parents=True, exist_ok=True)
                with (_log_dir / "retrieval_log.jsonl").open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except OSError as error:
                logger.warning(f"检索日志持久化失败: {error}")


def get_retrieval_logs(limit: int = 50) -> list[dict]:
    """返回最近的检索日志（新→旧）。"""
    with _log_lock:
        recent = list(_logs)[-limit:]
    return list(reversed(recent))
