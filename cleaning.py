"""文档清洗管道。

入库时自动执行（加载后行级清洗 + 切分后片段级清洗），并产出可持久化
的清洗报告。模块仅依赖标准库；文档对象按鸭子类型处理（需要
`page_content` 与 `metadata` 属性），避免与 LangChain 强耦合。

清洗规则一览（CLEANING_RULES）：
- normalize_text    文本规范化：全角转半角、合并连续空白与空行
- remove_noise_lines 行级噪声过滤：装饰分隔线、独立页码、目录点线行
- filter_short      片段级过滤：丢弃过短片段（默认 < 15 字符）
- deduplicate       片段级去重：按规范化内容哈希去重（含跨文档）
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# 清洗后保留片段的最小字符数
MIN_SEGMENT_CHARS = 15

# 装饰分隔线（Markdown 水平线等纯符号行）
_DECOR_LINE = re.compile(r"^\s*[-=—_~*#·.]{3,}\s*$")
# 独立页码行：纯数字、"第 X 页"、"- 12 -"、"-12-"
_PAGE_NUMBER_LINE = re.compile(
    r"^\s*(?:"
    r"第\s*[0-9一二三四五六七八九十百]+\s*[页pP]"
    r"|[-–—]?\s*\d{1,4}\s*[-–—]?"
    r"|[pP]age\s*\d{1,4}"
    r"|[pP]age\s*\d{1,4}\s*of\s*\d{1,4}"
    r")\s*$"
)
# 目录点线行：行中含连续 4 个以上的点（且行首行尾均有内容，如 "1.1 概述 .... 12"）
_TOC_DOTTED_LINE = re.compile(r"^\s*\S.*\.{4,}.*\S\s*$")
# 行内连续空白
_WHITESPACE_RUNS = re.compile(r"[ \t\u3000]+")
# 连续空行
_BLANK_RUNS = re.compile(r"\n{3,}")
# 全角标点（ASCII 区间），全角空格单独处理
_FULLWIDTH_RANGE = (0xFF01, 0xFF5E)
_FULLWIDTH_OFFSET = 0xFEE0

CLEANING_RULES = [
    {
        "id": "normalize_text",
        "name": "文本规范化",
        "description": "全角字符转半角（字母/数字/标点），合并连续空白与空行",
        "default": True,
    },
    {
        "id": "remove_noise_lines",
        "name": "行级噪声过滤",
        "description": "删除装饰分隔线、独立页码行与目录点线行",
        "default": True,
    },
    {
        "id": "filter_short",
        "name": "短片段过滤",
        "description": f"丢弃清洗后不足 {MIN_SEGMENT_CHARS} 字符的片段",
        "default": True,
    },
    {
        "id": "deduplicate",
        "name": "片段去重",
        "description": "按规范化内容哈希去除重复片段（含跨文档重复）",
        "default": True,
    },
]


def _to_halfwidth(text: str) -> str:
    """全角空格与 ASCII 区全角字符转半角；中文引号等保留。"""
    output = []
    for char in text:
        code = ord(char)
        if code == 0x3000:
            output.append(" ")
        elif _FULLWIDTH_RANGE[0] <= code <= _FULLWIDTH_RANGE[1]:
            output.append(chr(code - _FULLWIDTH_OFFSET))
        else:
            output.append(char)
    return "".join(output)


def normalize_text(text: str) -> str:
    """半角化 + 合并连续空白与空行，保留行结构。"""
    text = _to_halfwidth(text)
    text = _WHITESPACE_RUNS.sub(" ", text)
    text = _BLANK_RUNS.sub("\n\n", text)
    return text.strip()


def _is_noise_line(line: str) -> bool:
    """判断单行是否为页眉页脚、分隔线、页码等噪声。"""
    if not line.strip():
        return False
    if _DECOR_LINE.match(line):
        return True
    if _PAGE_NUMBER_LINE.match(line):
        return True
    if _TOC_DOTTED_LINE.match(line):
        return True
    return False


def _normalize_key(text: str) -> str:
    """去重键：小写、去空白后的稳定哈希。"""
    compact = re.sub(r"\s+", "", text).lower()
    return hashlib.sha1(compact.encode("utf-8")).hexdigest()


@dataclass
class DocumentCleaningStat:
    """单个文档的清洗统计。"""

    source: str
    loaded_segments: int = 0
    kept_segments: int = 0
    removed_noise_lines: int = 0
    removed_short: int = 0
    deduplicated: int = 0
    original_chars: int = 0
    kept_chars: int = 0


@dataclass
class CleaningTotals:
    """全库清洗汇总。"""

    documents: int = 0
    loaded_segments: int = 0
    kept_segments: int = 0
    removed_noise_lines: int = 0
    removed_short: int = 0
    deduplicated: int = 0
    original_chars: int = 0
    kept_chars: int = 0


@dataclass
class CleaningReport:
    """一次完整索引构建的清洗报告。"""

    generated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    rules: list = field(default_factory=list)
    documents: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def clean_loaded_documents(docs: list) -> tuple[list, dict]:
    """阶段一：加载后的行级清洗（规范化 + 噪声行过滤）。

    返回 (清洗后的文档列表, 统计字典)：
        {
          "noise_lines_removed": int,
          "original_chars": int,
          "per_source": {source: {"segments": int, "noise_lines_removed": int, "original_chars": int}},
        }
    """
    cleaned: list = []
    stats = {"noise_lines_removed": 0, "original_chars": 0, "per_source": {}}
    for doc in docs:
        source = str((doc.metadata or {}).get("source", "未命名文档"))
        per = stats["per_source"].setdefault(
            source, {"segments": 0, "noise_lines_removed": 0, "original_chars": 0}
        )
        per["segments"] += 1
        original = doc.page_content or ""
        stats["original_chars"] += len(original)
        per["original_chars"] += len(original)

        normalized = normalize_text(original)
        kept_lines = []
        removed = 0
        for line in normalized.split("\n"):
            if _is_noise_line(line):
                removed += 1
                continue
            kept_lines.append(line)
        if removed:
            stats["noise_lines_removed"] += removed
            per["noise_lines_removed"] += removed

        doc.page_content = "\n".join(kept_lines).strip()
        cleaned.append(doc)
    return cleaned, stats


def filter_split_documents(
    splits: list,
    *,
    min_chars: int = MIN_SEGMENT_CHARS,
    deduplicate: bool = True,
) -> tuple[list, dict]:
    """阶段二：切分后的片段级清洗（短片段过滤 + 去重）。

    返回 (保留的片段列表, 统计字典)：
        {
          "removed_short": int,
          "deduplicated": int,
          "kept_chars": int,
          "per_source": {source: {"kept": int, "removed_short": int, "deduplicated": int, "kept_chars": int}},
        }
    """
    kept: list = []
    stats = {"removed_short": 0, "deduplicated": 0, "kept_chars": 0, "per_source": {}}
    seen_keys: set[str] = set()

    for split in splits:
        content = (split.page_content or "").strip()
        source = str((split.metadata or {}).get("source", "未命名文档"))
        per = stats["per_source"].setdefault(
            source, {"kept": 0, "removed_short": 0, "deduplicated": 0, "kept_chars": 0}
        )
        if len(content) < min_chars:
            stats["removed_short"] += 1
            per["removed_short"] += 1
            continue
        if deduplicate:
            key = _normalize_key(content)
            if key in seen_keys:
                stats["deduplicated"] += 1
                per["deduplicated"] += 1
                continue
            seen_keys.add(key)
        split.page_content = content
        kept.append(split)
        stats["kept_chars"] += len(content)
        per["kept_chars"] += len(content)
        per["kept"] += 1

    return kept, stats


def build_report(stage1: dict, stage2: dict) -> CleaningReport:
    """合并两个阶段的统计，生成清洗报告。"""
    documents: list[DocumentCleaningStat] = []
    all_sources = sorted(set(stage1["per_source"]) | set(stage2["per_source"]))
    for source in all_sources:
        s1 = stage1["per_source"].get(source, {})
        s2 = stage2["per_source"].get(source, {})
        documents.append(
            DocumentCleaningStat(
                source=source,
                loaded_segments=s1.get("segments", 0),
                kept_segments=s2.get("kept", 0),
                removed_noise_lines=s1.get("noise_lines_removed", 0),
                removed_short=s2.get("removed_short", 0),
                deduplicated=s2.get("deduplicated", 0),
                original_chars=s1.get("original_chars", 0),
                kept_chars=s2.get("kept_chars", 0),
            )
        )

    totals = CleaningTotals(
        documents=len(documents),
        loaded_segments=sum(d.loaded_segments for d in documents),
        kept_segments=sum(d.kept_segments for d in documents),
        removed_noise_lines=sum(d.removed_noise_lines for d in documents),
        removed_short=sum(d.removed_short for d in documents),
        deduplicated=sum(d.deduplicated for d in documents),
        original_chars=sum(d.original_chars for d in documents),
        kept_chars=sum(d.kept_chars for d in documents),
    )

    return CleaningReport(
        rules=[rule for rule in CLEANING_RULES if rule["default"]],
        documents=documents,
        totals=asdict(totals),
    )


def save_report(report: CleaningReport, path: Path) -> None:
    """将清洗报告写入 JSON 文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(f"清洗报告已保存: {path}（保留 {report.totals['kept_segments']}/{report.totals['loaded_segments']} 片段）")


def load_report(path: Path) -> dict | None:
    """读取清洗报告；不存在或损坏时返回 None。"""
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        logger.warning(f"读取清洗报告失败: {error}")
        return None
