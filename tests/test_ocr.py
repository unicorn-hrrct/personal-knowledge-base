"""ocr.py 单元测试（需要 pymupdf 与 rapidocr-onnxruntime）。

运行：python -m unittest tests.test_ocr -v
"""
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ocr

HAS_DEPS = ocr.available()


def _make_scanned_pdf(path: Path, text: str) -> bool:
    """用 PIL 画一张文字图片插入 PDF，得到无文本层的「扫描版」PDF。"""
    try:
        import pymupdf
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    try:
        import rapidocr_onnxruntime  # noqa: F401  保证导入顺序（先 cv2/onnxruntime 再 pymupdf）
    except Exception:
        pass
    font = None
    for candidate in (
        "arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            font = ImageFont.truetype(candidate, 48)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    image = Image.new("RGB", (1200, 300), "white")
    draw = ImageDraw.Draw(image)
    draw.text((40, 110), text, fill="black", font=font)
    buf = io.BytesIO()
    image.save(buf, format="PNG")

    document = pymupdf.open()
    page = document.new_page(width=612, height=153)
    page.insert_image(pymupdf.Rect(0, 0, 612, 153), stream=buf.getvalue())
    document.save(str(path))
    document.close()
    return True


class TestOCRConfig(unittest.TestCase):
    def test_available_mirrors_dependency_import(self):
        with patch.object(ocr, "_import_backend", side_effect=ImportError("no deps")):
            self.assertFalse(ocr.available())

    def test_missing_dependency_graceful(self):
        """依赖不可用时 fallback 返回空列表而不是抛异常。"""
        import app

        with patch.object(app.ocr, "available", return_value=False):
            self.assertEqual(app._ocr_fallback_pdf("none.pdf", "none.pdf"), [])


@unittest.skipUnless(HAS_DEPS, "需要 pymupdf 与 rapidocr-onnxruntime")
class TestOCR(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self._cache_dir = ocr.CACHE_DIR
        ocr.CACHE_DIR = None  # 默认不写缓存，避免污染工作区

    def tearDown(self):
        ocr.CACHE_DIR = self._cache_dir
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_ocr_scanned_pdf_document(self):
        pdf = Path(self.temp_dir) / "scan.pdf"
        self.assertTrue(_make_scanned_pdf(pdf, "HELLO OCR 2026"))
        docs = ocr.ocr_pdf_documents(str(pdf), source="scan.pdf")
        self.assertTrue(docs)
        content = "\n".join(doc.page_content for doc in docs).upper()
        self.assertIn("HELLO", content)
        self.assertEqual(docs[0].metadata["source"], "scan.pdf")
        self.assertTrue(docs[0].metadata.get("ocr"))

    def test_ocr_cache_used(self):
        pdf = Path(self.temp_dir) / "cache.pdf"
        self.assertTrue(_make_scanned_pdf(pdf, "CACHE TEST 42"))
        ocr.CACHE_DIR = Path(self.temp_dir) / "cache"
        with patch.object(ocr, "ocr_page_images", wraps=ocr.ocr_page_images) as mocked:
            docs1 = ocr.ocr_pdf_documents(str(pdf), source="cache.pdf")
            docs2 = ocr.ocr_pdf_documents(str(pdf), source="cache.pdf")
        self.assertTrue(docs1)
        self.assertTrue(docs2)
        self.assertEqual(mocked.call_count, 1)  # 第二次命中缓存，不再重新 OCR
        self.assertEqual(
            [doc.page_content for doc in docs1], [doc.page_content for doc in docs2]
        )


if __name__ == "__main__":
    unittest.main()
