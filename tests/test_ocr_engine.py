import unittest

from manga_editor.ocr_engine import OcrManager


class OcrEngineTests(unittest.TestCase):
    def test_auto_method_prefers_paddleocr_for_vietnamese_when_available(self):
        manager = OcrManager()
        manager._paddleocr_available = lambda: True
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "auto"), "paddleocr")

    def test_auto_method_falls_back_to_easyocr_when_paddleocr_unavailable(self):
        manager = OcrManager()
        manager._paddleocr_available = lambda: False
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "auto"), "easyocr")


if __name__ == "__main__":
    unittest.main()
