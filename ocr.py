"""扫描版 PDF 的 OCR 预处理（可选依赖）。

扫描版 PDF 只有图片没有文本层，pypdf 提取不到文字。本模块用
PyMuPDF 把页面渲染成图片，再用 RapidOCR（onnxruntime 推理，
随 pip 安装自带中英文模型）识别文字。

依赖：pymupdf、rapidocr-onnxruntime
未安装时 `available()` 返回 False，调用方跳过 OCR 并记录日志。

注意：在 Windows 上必须先导入 rapidocr（或其依赖 cv2/onnxruntime）
再导入 pymupdf，否则可能发生 DLL 加载冲突导致进程崩溃——
本模块及调用方均保证这一导入顺序。
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

# OCR 结果缓存目录（默认在项目 reports/ocr_cache，避免每次重建重复识别）
CACHE_DIR: Path | None = Path(__file__).resolve().parent / "reports" / "ocr_cache"

_engine = None
_engine_lock = threading.Lock()


def _import_backend():
    """按安全顺序导入 OCR 后端。

    先导入 rapidocr_onnxruntime（会间接加载 cv2/onnxruntime），
    再导入 pymupdf，避免 Windows 下的 DLL 冲突。
    """
    import rapidocr_onnxruntime  # noqa: F401
    import pymupdf

    return rapidocr_onnxruntime, pymupdf


def available() -> bool:
    """检查 OCR 依赖（pymupdf + rapidocr-onnxruntime）是否可用。"""
    try:
        _import_backend()
    except Exception as error:  # noqa: BLE001 - 依赖缺失/不可用时降级
        logger.debug("OCR 依赖不可用: %s", error)
        return False
    return True


def _get_engine():
    """懒加载并复用 RapidOCR 引擎（模型加载较慢，只初始化一次）。"""
    global _engine
    with _engine_lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR

            logger.info("正在初始化 OCR 引擎（RapidOCR）...")
            _engine = RapidOCR()
        return _engine


def _cache_path(pdf_path: str) -> Path | None:
    if CACHE_DIR is None:
        return None
    try:
        digest = hashlib.sha1(Path(pdf_path).read_bytes()).hexdigest()
    except OSError:
        return None
    return Path(CACHE_DIR) / f"{digest}.json"


def _load_cache(pdf_path: str) -> list[str] | None:
    path = _cache_path(pdf_path)
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        pages = data.get("pages")
        if isinstance(pages, list) and all(isinstance(item, str) for item in pages):
            return pages
    except (OSError, ValueError) as error:
        logger.debug("读取 OCR 缓存失败: %s", error)
    return None


def _save_cache(pdf_path: str, pages: list[str]) -> None:
    path = _cache_path(pdf_path)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pages": pages}, ensure_ascii=False), encoding="utf-8")
    except OSError as error:
        logger.debug("写入 OCR 缓存失败: %s", error)


def ocr_page_images(pdf_path: str, dpi: int = 150, max_pages: int | None = None) -> list[str]:
    """把 PDF 逐页渲染为图片并 OCR，返回每页识别出的文本（识别不到则为空串）。"""
    _, pymupdf = _import_backend()
    engine = _get_engine()

    document = pymupdf.open(pdf_path)
    try:
        page_count = len(document)
        limit = page_count if max_pages is None else min(max_pages, page_count)
        texts: list[str] = []
        for page_index in range(limit):
            page = document[page_index]
            image_bytes = page.get_pixmap(dpi=dpi).tobytes("png")
            result, _ = engine(image_bytes)
            if result:
                lines = [str(line[1]).strip() for line in result if str(line[1]).strip()]
                texts.append("\n".join(lines))
            else:
                texts.append("")
        return texts
    finally:
        document.close()


def ocr_pdf_documents(pdf_path: str, source: str = "", dpi: int = 150, use_cache: bool = True) -> list:
    """把扫描版 PDF 逐页 OCR 为 LangChain Document 列表（每页一个文档）。

    - 同一 PDF（按内容哈希）的识别结果会缓存到 reports/ocr_cache/，
      重复建库时不再重新识别
    - 全空结果不写缓存，下次仍会重试
    """
    from langchain_core.documents import Document

    page_texts = _load_cache(pdf_path) if use_cache else None
    if page_texts is None:
        page_texts = ocr_page_images(pdf_path, dpi=dpi)
        if use_cache and any(text.strip() for text in page_texts):
            _save_cache(pdf_path, page_texts)

    documents = []
    for page_index, text in enumerate(page_texts, start=1):
        if not text.strip():
            continue
        metadata = {"source": source or str(pdf_path), "page": page_index, "ocr": True}
        documents.append(Document(page_content=text, metadata=metadata))
    return documents
