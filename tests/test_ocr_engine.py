import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

import numpy as np
import cv2
from PyQt6.QtCore import QRectF

from manga_editor.ocr_engine import OcrManager
from manga_editor.models import TextBlock

ORIGINAL_PADDLE_GPU_AVAILABLE = OcrManager._paddle_gpu_available


class ModernPaddleStub:
    def __init__(self, **kwargs):
        self.options = kwargs
        self.results = [{"rec_texts": ["\u4f60\u597d", "\u4e16\u754c", ""]}]

    def predict(self, image):
        return self.results


class FailingGpuPaddleStub(ModernPaddleStub):
    calls = []

    def __init__(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("device") == "gpu:0":
            raise RuntimeError("GPU initialization failed")
        super().__init__(**kwargs)


class ManualFillColorTests(unittest.TestCase):
    def _tight_text_image(self):
        image = np.full((200, 300, 3), (235, 240, 245), np.uint8)  # off-white bubble (BGR)
        for x in range(60, 240, 6):  # dense dark strokes covering about half of the selection
            image[60:140, x:x + 3] = (20, 20, 20)
        return image

    def test_tight_selection_keeps_the_bubble_color(self):
        manager = OcrManager()
        image = self._tight_text_image()
        polygon = [[60, 60], [240, 60], [240, 140], [60, 140]]

        manual = manager._estimate_manual_fill_color(image, polygon)
        interior_median = manager._estimate_mask_fill_color(image, polygon)

        self.assertEqual(manual, "#F5F0EB")
        self.assertNotEqual(interior_median, manual)

    def test_degenerate_polygon_falls_back_to_white(self):
        self.assertEqual(OcrManager()._estimate_manual_fill_color(np.zeros((10, 10, 3), np.uint8), []), "#FFFFFF")

    def test_screentone_background_gives_its_mean_tone_not_white_or_black(self):
        image = np.zeros((200, 300, 3), np.uint8)
        image[::2, ::2] = 255
        image[1::2, 1::2] = 255  # 1px checkerboard: mean tone about 128
        image[70:130, 80:220] = (255, 255, 255)  # lettering inside the selection
        polygon = [[80, 70], [220, 70], [220, 130], [80, 130]]

        color = OcrManager()._estimate_manual_fill_color(image, polygon)

        red, green, blue = (int(color[index:index + 2], 16) for index in (1, 3, 5))
        self.assertTrue(all(100 <= channel <= 156 for channel in (red, green, blue)), color)

    def test_lettering_on_black_art_gets_a_black_mask(self):
        image = np.zeros((200, 300, 3), np.uint8)
        image[80:120, 100:200] = (255, 255, 255)  # white letters inside the selection
        polygon = [[90, 70], [210, 70], [210, 130], [90, 130]]

        self.assertEqual(OcrManager()._estimate_manual_fill_color(image, polygon), "#000000")


class OcrEngineTests(unittest.TestCase):
    def setUp(self):
        gpu_patch = patch.object(OcrManager, "_paddle_gpu_available", return_value=False)
        gpu_patch.start()
        self.addCleanup(gpu_patch.stop)

    def test_paddle_gpu_detection_requires_cuda_build_and_visible_device(self):
        paddle = SimpleNamespace(device=SimpleNamespace(
            is_compiled_with_cuda=lambda: True,
            cuda=SimpleNamespace(device_count=lambda: 1),
        ))
        with patch.dict("sys.modules", {"paddle": paddle}):
            self.assertTrue(ORIGINAL_PADDLE_GPU_AVAILABLE())

    def test_auto_method_prefers_paddleocr_for_vietnamese_when_available(self):
        manager = OcrManager()
        manager._paddleocr_available = lambda: True
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "auto"), "paddleocr")

    def test_auto_method_falls_back_to_easyocr_when_paddleocr_unavailable(self):
        manager = OcrManager()
        manager._paddleocr_available = lambda: False
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "auto"), "easyocr")

    def test_chinese_auto_requests_paddle_even_when_dependency_is_missing(self):
        manager = OcrManager()
        manager._paddleocr_available = lambda: False
        self.assertEqual(manager._resolve_ocr_method("Tiếng Trung", "auto"), "paddleocr")
        with self.assertRaisesRegex(RuntimeError, "3.x"):
            manager._paddle_ocr_roi(np.zeros((10, 20, 3), dtype=np.uint8), "Tiếng Trung")

    def test_chinese_uses_pinned_v6_medium_models_and_reuses_reader(self):
        manager = OcrManager()
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", ModernPaddleStub,
        ):
            reader = manager._ensure_paddle_reader("Tiếng Trung")
            self.assertEqual(reader.options["text_recognition_model_name"], "PP-OCRv6_medium_rec")
            self.assertEqual(reader.options["text_detection_model_name"], "PP-OCRv6_medium_det")
            self.assertNotIn("lang", reader.options)
            self.assertNotIn("ocr_version", reader.options)
            self.assertFalse(reader.options["use_doc_orientation_classify"])
            self.assertIs(reader, manager._ensure_paddle_reader("Tiếng Trung", detect=True))
            self.assertEqual(
                manager._ocr_text_from_roi(np.zeros((10, 20, 3), dtype=np.uint8), "Tiếng Trung", "auto"),
                "\u4f60\u597d \u4e16\u754c",
            )

    def test_modern_predict_parses_wrapped_result_objects(self):
        manager = OcrManager()
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", ModernPaddleStub,
        ):
            reader = manager._ensure_paddle_reader("Tiếng Trung")
            reader.results = [SimpleNamespace(json={"res": {"rec_texts": ["\u7e41\u9ad4", "  ", None]}})]
            self.assertEqual(manager._paddle_ocr_roi(np.zeros((10, 20, 3), dtype=np.uint8), "Tiếng Trung"), "\u7e41\u9ad4")

    def test_legacy_paddle_rejected_for_chinese_instead_of_wrong_model(self):
        manager = OcrManager()
        legacy_reader = type("LegacyPaddle", (), {"ocr": lambda self, image: []})
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", legacy_reader,
        ):
            with self.assertRaisesRegex(RuntimeError, "2.x"):
                manager._ensure_paddle_reader("Tiếng Trung")

    def test_selecting_chinese_does_not_initialize_wrong_easyocr_language(self):
        manager = OcrManager()
        with patch("manga_editor.ocr_engine.easyocr.Reader") as constructor:
            manager.load_ocr_by_lang("Tiếng Trung")
            constructor.assert_not_called()
            self.assertIsNone(manager.current_reader)

    def test_existing_languages_use_v3_api_when_modern_paddle_is_installed(self):
        manager = OcrManager()
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", ModernPaddleStub,
        ):
            reader = manager._ensure_paddle_reader("Tiếng Việt")
            self.assertEqual(reader.options["lang"], "vi")
            self.assertNotIn("use_gpu", reader.options)
            self.assertIs(reader, manager._ensure_paddle_reader("Tiếng Việt", detect=True))

    def test_modern_paddle_prefers_gpu_when_available(self):
        manager = OcrManager()
        manager._paddle_gpu_available = Mock(return_value=True)
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", ModernPaddleStub,
        ):
            reader = manager._ensure_paddle_reader("Tiếng Trung")
            self.assertEqual(reader.options["device"], "gpu:0")

    def test_modern_paddle_retries_on_cpu_when_gpu_initialization_fails(self):
        manager = OcrManager()
        manager._paddle_gpu_available = Mock(return_value=True)
        FailingGpuPaddleStub.calls = []
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", FailingGpuPaddleStub,
        ):
            reader = manager._ensure_paddle_reader("Tiếng Trung")
            self.assertEqual([call["device"] for call in FailingGpuPaddleStub.calls], ["gpu:0", "cpu"])
            self.assertEqual(reader.options["device"], "cpu")
            self.assertIs(reader, manager._ensure_paddle_reader("Tiếng Trung"))

    def test_legacy_other_languages_keep_existing_constructor(self):
        manager = OcrManager()
        manager._paddle_gpu_available = Mock(return_value=False)
        legacy_constructor = Mock(spec=[])
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", legacy_constructor,
        ):
            manager._ensure_paddle_reader("Tiếng Việt")
            self.assertEqual(legacy_constructor.call_args.kwargs["lang"], "vi")
            self.assertFalse(legacy_constructor.call_args.kwargs["use_gpu"])

    def test_legacy_paddle_prefers_gpu_when_available(self):
        manager = OcrManager()
        manager._paddle_gpu_available = Mock(return_value=True)
        legacy_constructor = Mock(spec=[])
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", legacy_constructor,
        ):
            manager._ensure_paddle_reader("Tiếng Việt")
            self.assertTrue(legacy_constructor.call_args.kwargs["use_gpu"])

    def test_comic_detector_uses_pytorch_cuda(self):
        manager = OcrManager()
        detector = Mock()
        detector_type = Mock(return_value=detector)
        manager._load_comic_detector_module = Mock(return_value=SimpleNamespace(TextDetector=detector_type))
        manager._ensure_comic_detector_model = Mock(return_value="model.pt")
        with patch("manga_editor.ocr_engine.torch.cuda.is_available", return_value=True):
            self.assertIs(manager.load_comic_detector(), detector)
        self.assertEqual(detector_type.call_args.kwargs["device"], "cuda")

    def test_chinese_full_page_and_manual_region_produce_text_blocks(self):
        manager = OcrManager()
        image = np.full((40, 60, 3), (30, 80, 140), dtype=np.uint8)
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", ModernPaddleStub,
        ), patch("manga_editor.ocr_engine.load_cv_image", return_value=image):
            blocks = manager.run_image_ocr("sample.png", "Tiếng Trung", detect_method="none")
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0].text, "\u4f60\u597d \u4e16\u754c")
            manual = manager.process_manual_region("sample.png", QRectF(1, 2, 20, 30), "Tiếng Trung")
            self.assertIsNotNone(manual)
            self.assertEqual(manual.text, blocks[0].text)
            self.assertEqual(manual.mask_fill_color, "#8C501E")

    def test_vintern_dynamic_modules_use_the_snapshot_cache(self):
        manager = OcrManager()
        cache_dir = Path(manager.layout["hf_hub_cache"])
        snapshot_path = cache_dir / "models--5CD-AI--Vintern-1B-v3_5" / "snapshots" / "revision"
        manager._find_local_hf_snapshot = Mock(return_value=str(snapshot_path))
        with patch("manga_editor.ocr_engine.VINTERN_AVAILABLE", True), patch(
            "manga_editor.ocr_engine.AutoModel.from_pretrained",
        ) as load_model, patch(
            "manga_editor.ocr_engine.AutoTokenizer.from_pretrained",
        ) as load_tokenizer, patch("manga_editor.ocr_engine.torch.cuda.is_available", return_value=False):
            manager._ensure_vintern()
            self.assertEqual(load_model.call_args.kwargs["cache_dir"], str(cache_dir))
            self.assertEqual(load_tokenizer.call_args.kwargs["cache_dir"], str(cache_dir))
            self.assertTrue(load_model.call_args.kwargs["local_files_only"])
            manager._ensure_vintern()
            load_model.assert_called_once()

    def _block(self, rect, text, mask):
        block = TextBlock(QRectF(*rect), text)
        block.mask_rects = [list(mask)]
        block.mask_polygons = [[[mask[0], mask[1]], [mask[0] + mask[2], mask[1]], [mask[0] + mask[2], mask[1] + mask[3]]]]
        return block

    def test_overlapping_detections_of_one_bubble_collapse_to_one_block_with_tightest_mask(self):
        full = self._block((255, 1089, 253, 205), "NHƯỞ CŨNG MAY LÀ KHU DI TÍCH", (31, 990, 537, 686))
        tight = self._block((254, 1091, 254, 204), "NHƯỞ CŨNG MAY LÀ KHU", (194, 990, 374, 428))
        fragment = self._block((254, 1214, 94, 83), "ÚC ĐÃ", (14, 1204, 331, 472))

        result = OcrManager._dedupe_overlapping_blocks([tight, fragment, full])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].text, "NHƯỞ CŨNG MAY LÀ KHU DI TÍCH")
        self.assertEqual(result[0].mask_rects, [[194, 990, 374, 428]])
        self.assertEqual(result[0].mask_polygons, tight.mask_polygons)

    def test_dedupe_keeps_separate_text_boxes_that_share_one_mask(self):
        mask = (375, 954, 342, 247)
        right = self._block((568, 963, 145, 144), "cột phải", mask)
        left = self._block((386, 1027, 142, 171), "cột trái", mask)

        result = OcrManager._dedupe_overlapping_blocks([right, left])

        self.assertEqual([block.text for block in result], ["cột phải", "cột trái"])
        self.assertEqual(result[0].mask_rects, result[1].mask_rects)

    def test_dedupe_keeps_blocks_that_only_touch_and_preserves_order(self):
        first = self._block((0, 0, 100, 100), "a", (0, 0, 100, 100))
        touching = self._block((95, 0, 100, 100), "b", (95, 0, 100, 100))
        far = self._block((500, 500, 50, 50), "c", (500, 500, 50, 50))

        result = OcrManager._dedupe_overlapping_blocks([first, touching, far])

        self.assertEqual([block.text for block in result], ["a", "b", "c"])

    def test_deskew_line_crop_straightens_both_tilt_directions(self):
        for angle in (-18, 18):
            with self.subTest(angle=angle):
                roi = np.full((160, 240, 3), 255, dtype=np.uint8)
                polygon = cv2.boxPoints(((120, 80), (140, 24), angle))
                stripe = cv2.boxPoints(((120, 80), (120, 6), angle))
                cv2.fillConvexPoly(roi, np.int32(stripe), (0, 0, 0))
                original_polygon = polygon.copy()

                crop = OcrManager._deskew_line_crop(roi, polygon)

                self.assertIsNotNone(crop)
                rows, columns = np.where(crop[:, :, 0] < 100)
                self.assertLess(abs(float(np.polyfit(columns, rows, 1)[0])), 0.03)
                self.assertGreater(crop.shape[1], crop.shape[0] * 3)
                np.testing.assert_array_equal(polygon, original_polygon)

    def test_deskew_line_crop_skips_straight_or_invalid_polygons(self):
        roi = np.full((60, 180, 3), 255, dtype=np.uint8)
        for polygon in (
            [[20, 20], [140, 20], [140, 40], [20, 40]],
            [[20, 20], [140, 21], [140, 41], [20, 40]],
            [[0, 0]] * 4,
        ):
            self.assertIsNone(OcrManager._deskew_line_crop(roi, polygon))

    def test_detect_only_attaches_one_bubble_mask_to_multiple_pdf_textboxes_without_recognition(self):
        manager = OcrManager()
        image = np.full((120, 160, 3), 255, dtype=np.uint8)
        polygon = [[10, 10], [110, 10], [110, 110], [10, 110]]
        manager._detect_bubbles = Mock(return_value=[{
            "bbox": [10, 10, 110, 110],
            "polygons": [polygon],
        }])
        manager._ocr_text_from_roi = Mock(side_effect=AssertionError("recognition must not run"))
        blocks = [
            TextBlock(QRectF(20, 20, 35, 18), "line one"),
            TextBlock(QRectF(20, 50, 35, 18), "line two"),
            TextBlock(QRectF(125, 20, 25, 18), "outside bubble"),
        ]

        with patch("manga_editor.ocr_engine.load_cv_image", return_value=image):
            stats = manager.detect_masks_for_blocks("page.png", blocks, "yolo")

        self.assertEqual(stats, {"matched": 2, "unmatched": 1, "detections": 1, "detector": "yolo"})
        self.assertEqual(blocks[0].mask_polygons, [polygon])
        self.assertEqual(blocks[1].mask_polygons, [polygon])
        self.assertEqual(blocks[2].mask_polygons, [])
        self.assertEqual(blocks[2].mask_rects, [])
        manager._ocr_text_from_roi.assert_not_called()

    def test_detect_only_falls_back_to_cached_comic_detector_when_yolo_is_empty(self):
        manager = OcrManager()
        image = np.full((100, 100, 3), 255, dtype=np.uint8)
        polygon = [[10, 10], [90, 10], [90, 90], [10, 90]]
        manager._detect_bubbles = Mock(side_effect=[[], [{"bbox": [10, 10, 90, 90], "polygons": [polygon]}]])
        manager.comic_detector_model_path = Mock(return_value="cached-comic-model.pt")
        block = TextBlock(QRectF(20, 20, 30, 20), "PDF text")

        with patch("manga_editor.ocr_engine.load_cv_image", return_value=image), patch(
            "manga_editor.ocr_engine.os.path.isfile", return_value=True,
        ):
            stats = manager.detect_masks_for_blocks("page.png", [block], "yolo")

        self.assertEqual(stats["detector"], "comic")
        self.assertEqual(stats["matched"], 1)
        self.assertEqual(manager._detect_bubbles.call_args_list[1].args[1], "comic")

    def test_vietocr_variants_receive_deskewed_crop_and_preserve_bbox(self):
        polygon = cv2.boxPoints(((120, 80), (140, 24), 18))
        for variant in ("vietocr", "vietocr_ft"):
            with self.subTest(variant=variant):
                manager = OcrManager()
                manager._paddle_line_polygons = Mock(return_value=[polygon])
                predictor = Mock()
                predictor.predict_batch.return_value = ["Xin chào"]
                manager._ensure_vietocr = Mock(return_value=predictor)

                regions = manager._vietocr_text_regions(
                    np.full((160, 240, 3), 255, dtype=np.uint8), "Tiếng Việt", variant,
                )

                crop = predictor.predict_batch.call_args.args[0][0]
                self.assertGreater(crop.width, crop.height * 3)
                np.testing.assert_allclose(
                    regions[0]["bbox"],
                    [*polygon.min(axis=0), *polygon.max(axis=0)],
                )
                manager._ensure_vietocr.assert_called_once_with(variant)

    def test_vietocr_is_a_distinct_method_and_not_an_alias_for_vintern(self):
        manager = OcrManager()
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "vietocr"), "vietocr")
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "vietocr_ft"), "vietocr_ft")
        self.assertEqual(manager._resolve_ocr_method("Tiếng Việt", "vintern"), "vintern")

    def test_vietocr_variants_use_separate_weight_files_and_cached_predictors(self):
        manager = OcrManager()
        self.assertNotEqual(
            manager.vietocr_weights_path("vietocr"), manager.vietocr_weights_path("vietocr_ft"),
        )
        self.assertEqual(manager.vietocr_weights_path("vietocr_ft").name, "vgg_transformer_hl_comic.pth")
        existing = Mock()
        manager.vietocr_predictors["vietocr_ft"] = existing
        self.assertIs(manager._ensure_vietocr("vietocr_ft"), existing)

    def test_missing_finetuned_weights_error_instead_of_downloading_base_model(self):
        manager = OcrManager()
        manager.layout = {**manager.layout, "models_dir": str(Path("no-such-models-dir"))}
        with patch("manga_editor.ocr_engine.urllib.request.urlretrieve") as download:
            with self.assertRaisesRegex(RuntimeError, "fine-tune"):
                manager._ensure_vietocr("vietocr_ft")
        download.assert_not_called()

    def test_selected_vietocr_variant_reaches_the_predictor(self):
        manager = OcrManager()
        manager._paddle_line_polygons = Mock(return_value=[
            np.array([[5, 5], [60, 5], [60, 25], [5, 25]], dtype=float),
        ])
        predictor = Mock()
        predictor.predict_batch.return_value = ["Xin chào"]
        manager._ensure_vietocr = Mock(return_value=predictor)

        manager._ocr_text_from_roi(np.full((40, 80, 3), 255, dtype=np.uint8), "Tiếng Việt", "vietocr_ft")

        manager._ensure_vietocr.assert_called_once_with("vietocr_ft")

    def test_vietocr_reads_each_detected_line_and_groups_separate_balloons(self):
        manager = OcrManager()
        roi = np.full((120, 300, 3), 255, dtype=np.uint8)
        lines = [
            [[10, 10], [90, 10], [90, 30], [10, 30]],
            [[10, 36], [90, 36], [90, 56], [10, 56]],
            [[200, 70], [280, 70], [280, 90], [200, 90]],
        ]
        manager._paddle_line_polygons = Mock(return_value=[np.array(line, dtype=float) for line in lines])
        predictor = Mock()
        predictor.predict_batch.return_value = ["Tôi đã về", "nhà rồi.", "Đi thôi!"]
        manager._ensure_vietocr = Mock(return_value=predictor)

        regions = manager._vietocr_text_regions(roi, "Tiếng Việt")

        self.assertEqual([region["text"] for region in regions], ["Tôi đã về nhà rồi.", "Đi thôi!"])
        self.assertEqual(len(predictor.predict_batch.call_args.args[0]), 3)

    def test_vietocr_refuses_languages_it_cannot_read(self):
        manager = OcrManager()
        manager._ensure_vietocr = Mock()
        for lang in ("Tiếng Nhật", "Tiếng Trung (ngang)"):
            with self.assertRaisesRegex(RuntimeError, "Latin"):
                manager._vietocr_text_regions(np.zeros((20, 40, 3), dtype=np.uint8), lang)
        manager._ensure_vietocr.assert_not_called()

    def test_vietocr_vocabulary_matches_published_weights_size(self):
        self.assertEqual(len(OcrManager._VIETOCR_VOCAB), 229)
        self.assertEqual(len(set(OcrManager._VIETOCR_VOCAB)), 229)

    def test_vertical_chinese_groups_fragments_into_right_to_left_columns(self):
        result = {
            "rec_texts": ["left-bottom", "right-bottom", "left-top", "right-top"],
            "rec_boxes": np.array([
                [11, 70, 31, 95], [81, 70, 101, 95],
                [10, 10, 30, 35], [80, 10, 100, 35],
            ]),
        }
        self.assertEqual(
            OcrManager._ordered_chinese_texts(result, vertical=True),
            ["right-top", "right-bottom", "left-top", "left-bottom"],
        )
        self.assertEqual(OcrManager._ordered_chinese_texts(result), result["rec_texts"])

    def test_vertical_chinese_regions_split_columns_across_a_large_gap(self):
        result = {
            "rec_texts": ["left-2", "right-1", "left-1", "right-2"],
            "rec_boxes": np.array([
                [35, 10, 45, 90], [100, 10, 110, 90],
                [50, 10, 60, 90], [85, 10, 95, 90],
            ]),
        }

        regions = OcrManager._vertical_chinese_regions(result)

        self.assertEqual([region["text"] for region in regions], ["right-1 right-2", "left-1 left-2"])
        self.assertEqual(regions[0]["bbox"], [85.0, 10.0, 110.0, 90.0])
        self.assertEqual(regions[1]["bbox"], [35.0, 10.0, 60.0, 90.0])

    def test_vertical_chinese_regions_keep_evenly_spaced_columns_together(self):
        result = {
            "rec_texts": ["left", "middle", "right"],
            "rec_boxes": np.array([
                [50, 10, 60, 90], [65, 10, 75, 90], [80, 10, 90, 90],
            ]),
        }

        regions = OcrManager._vertical_chinese_regions(result)

        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0]["text"], "right middle left")

    def test_vertical_regions_split_adjacent_balloons_with_staggered_column_tops(self):
        result = {
            "rec_texts": ["r1", "r2", "r3", "r4", "l1", "l2", "l3", "l4"],
            "rec_boxes": np.array([
                [300, 9, 338, 127], [265, 10, 302, 74], [228, 10, 265, 154], [191, 9, 232, 148],
                [114, 72, 153, 213], [81, 72, 118, 244], [47, 74, 81, 201], [8, 71, 48, 208],
            ]),
        }

        regions = OcrManager._vertical_chinese_regions(result)

        self.assertEqual([region["text"] for region in regions], ["r1 r2 r3 r4", "l1 l2 l3 l4"])

    def test_vertical_regions_keep_one_balloon_with_top_aligned_ragged_columns(self):
        result = {
            "rec_texts": ["a", "b", "c", "d"],
            "rec_boxes": np.array([
                [100, 10, 137, 120], [63, 10, 100, 60], [26, 12, 63, 140], [-11, 11, 26, 90],
            ]),
        }

        self.assertEqual(len(OcrManager._vertical_chinese_regions(result)), 1)

    def test_horizontal_regions_split_side_by_side_dialogue_groups(self):
        result = {
            "rec_texts": ["left one", "right one", "left two", "right two"],
            "rec_boxes": np.array([
                [10, 10, 50, 20], [90, 10, 130, 20],
                [10, 26, 55, 36], [90, 26, 135, 36],
            ]),
        }

        regions = OcrManager._horizontal_text_regions(result)

        self.assertEqual([region["text"] for region in regions], [
            "left one left two", "right one right two",
        ])

    def test_text_direction_is_inferred_for_other_languages(self):
        vertical = {"rec_boxes": np.array([[10, 5, 20, 70], [25, 5, 35, 70]])}
        horizontal = {"rec_boxes": np.array([[5, 10, 70, 20], [5, 25, 70, 35]])}

        self.assertTrue(OcrManager._result_looks_vertical(vertical))
        self.assertFalse(OcrManager._result_looks_vertical(horizontal))

    def test_yolo_mode_keeps_one_textbox_per_ocr_line_group_and_the_bubble_mask(self):
        manager = OcrManager()
        image = np.full((100, 140, 3), 255, dtype=np.uint8)
        bubble_polygon = [[5, 5], [135, 5], [135, 95], [5, 95]]
        manager._detect_bubbles = Mock(return_value=[{"bbox": [5, 5, 135, 95], "polygons": [bubble_polygon]}])
        manager._paddle_text_regions = Mock(return_value=[
            {"text": "Bên phải", "bbox": [80, 10, 115, 75]},
            {"text": "Bên trái", "bbox": [10, 10, 55, 75]},
        ])

        with patch("manga_editor.ocr_engine.load_cv_image", return_value=image):
            blocks = manager.run_image_ocr("sample.png", "Tiếng Việt", ocr_method="paddleocr", detect_method="yolo")

        self.assertEqual([block.text for block in blocks], ["Bên phải", "Bên trái"])
        self.assertEqual(blocks[0].rect, QRectF(85, 15, 35, 65))
        self.assertEqual(blocks[1].rect, QRectF(15, 15, 45, 65))
        self.assertEqual(blocks[0].mask_polygons, [bubble_polygon])
        self.assertEqual(blocks[1].mask_polygons, [bubble_polygon])
        self.assertIsNot(blocks[0].mask_polygons, blocks[1].mask_polygons)


def _quad(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def _paint(image, quad, color):
    cv2.fillPoly(image, [np.array(quad, np.int32)], color)


class GroupedDetectionTests(unittest.TestCase):
    BUBBLE_BGR = (180, 220, 255)  # "#FFDCB4"
    ART_BGR = (50, 60, 70)  # "#463C32"

    def _manager(self, image, lines=None, bubbles=None, texts=("text",)):
        manager = OcrManager()
        manager._comic_lines = Mock(return_value=lines or [])
        manager._detect_yolo_bubbles = Mock(return_value=bubbles or [])
        manager._ocr_text_from_roi = Mock(side_effect=list(texts))
        return manager

    def _run(self, manager, image, mode):
        with patch("manga_editor.ocr_engine.load_cv_image", return_value=image):
            return manager.run_image_ocr("page.png", "Tiếng Nhật", ocr_method="mangaocr", detect_method=mode)

    def test_comic_mode_merges_columns_the_detector_left_apart_and_keeps_the_background_colour(self):
        image = np.full((160, 240, 3), self.BUBBLE_BGR, np.uint8)
        columns = [_quad(150, 30, 20, 100), _quad(124, 30, 20, 100), _quad(98, 30, 20, 100)]
        for column in columns:
            _paint(image, column, (0, 0, 0))  # tight quads are almost all ink
        manager = OcrManager()
        manager._resize_for_detection = Mock(return_value=(image, 1.0))
        manager._detect_with_comic_text_detector = Mock(return_value=[
            {"bbox": [150, 30, 170, 130], "polygons": [columns[0]]},
            {"bbox": [98, 30, 144, 130], "polygons": [columns[1], columns[2]]},
        ])
        manager._ocr_text_from_roi = Mock(return_value="XIN CHAO")

        blocks = self._run(manager, image, "comic")

        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].text, "XIN CHAO")
        self.assertEqual(blocks[0].mask_fill_color, "#FFDCB4")
        self.assertTrue(blocks[0].get_vertical_text(0))
        self.assertFalse(blocks[0].get_vertical_text(1))
        xs = [point[0] for point in blocks[0].mask_polygons[0]]
        self.assertLessEqual(min(xs), 98)
        self.assertGreaterEqual(max(xs), 170)

    def test_hybrid_reads_bubbles_like_yolo_and_adds_grouped_text_that_no_bubble_holds(self):
        image = np.full((400, 200, 3), self.ART_BGR, np.uint8)
        bubble = [[10, 10], [190, 10], [190, 190], [10, 190]]
        _paint(image, bubble, self.BUBBLE_BGR)
        inside = [_quad(120, 40, 20, 100), _quad(94, 40, 20, 100)]
        outside = [_quad(30, 300, 120, 20), _quad(30, 326, 100, 20)]
        for quad in inside + outside:
            _paint(image, quad, (0, 0, 0))
        manager = self._manager(
            image, lines=inside + outside, bubbles=[{"bbox": [10, 10, 190, 190], "polygons": [bubble]}],
            texts=("inside", "outside"),
        )

        blocks = self._run(manager, image, "hybrid")

        self.assertEqual([block.text for block in blocks], ["inside", "outside"])
        self.assertEqual(blocks[0].rect, QRectF(10, 10, 180, 180))  # the whole bubble, as in YOLO mode
        self.assertEqual(blocks[0].mask_polygons, [[[float(x), float(y)] for x, y in bubble]])
        self.assertEqual(blocks[0].mask_fill_color, "#FFDCB4")
        ys = [point[1] for point in blocks[1].mask_polygons[0]]
        self.assertGreater(min(ys), 250)
        self.assertEqual(blocks[1].mask_fill_color, "#463C32")
        self.assertFalse(blocks[1].get_vertical_text(0))
        self.assertEqual(manager._ocr_text_from_roi.call_count, 2)

    def test_hybrid_does_not_read_lines_that_lie_inside_a_bubble_again(self):
        image = np.full((200, 400, 3), self.BUBBLE_BGR, np.uint8)
        bubble = [[5, 5], [395, 5], [395, 195], [5, 195]]
        lines = [_quad(330, 40, 20, 100), _quad(304, 40, 20, 100), _quad(80, 40, 20, 100)]
        manager = self._manager(image, lines=lines, bubbles=[{"bbox": [5, 5, 395, 195], "polygons": [bubble]}])

        blocks = self._run(manager, image, "hybrid")

        self.assertEqual(len(blocks), 1)
        self.assertEqual(manager._ocr_text_from_roi.call_count, 1)

    def test_hybrid_groups_free_columns_the_detector_left_apart_into_one_block(self):
        image = np.full((200, 300, 3), self.ART_BGR, np.uint8)
        lines = [_quad(200, 40, 20, 100), _quad(174, 40, 20, 100), _quad(148, 40, 20, 100)]
        manager = self._manager(
            image, lines=lines, bubbles=[{"bbox": [5, 5, 60, 60], "polygons": [_quad(5, 5, 55, 55)]}],
            texts=("bubble", "columns"),
        )

        blocks = self._run(manager, image, "hybrid")

        self.assertEqual([block.text for block in blocks], ["bubble", "columns"])
        self.assertTrue(blocks[1].get_vertical_text(0))

    def test_hybrid_without_the_comic_detector_falls_back_to_one_block_per_bubble(self):
        image = np.full((120, 160, 3), 255, np.uint8)
        bubble = [[10, 10], [150, 10], [150, 110], [10, 110]]
        manager = self._manager(image, bubbles=[{"bbox": [10, 10, 150, 110], "polygons": [bubble]}], texts=("bubble text",))
        manager._comic_lines = Mock(side_effect=RuntimeError("model missing"))
        manager._ocr_text_regions = Mock(return_value=[])

        blocks = self._run(manager, image, "hybrid")

        self.assertEqual([block.text for block in blocks], ["bubble text"])
        self.assertEqual(blocks[0].mask_polygons, [[[float(x), float(y)] for x, y in bubble]])

    def test_hybrid_without_bubbles_still_groups_the_text_lines(self):
        image = np.full((160, 200, 3), 255, np.uint8)
        manager = self._manager(
            image, lines=[_quad(20, 20, 100, 20), _quad(20, 46, 80, 20)], texts=("two rows",),
        )
        manager._detect_yolo_bubbles = Mock(side_effect=RuntimeError("no bubble model"))

        blocks = self._run(manager, image, "hybrid")

        self.assertEqual([block.text for block in blocks], ["two rows"])

    def test_hybrid_reports_the_error_when_neither_detector_works(self):
        image = np.full((50, 50, 3), 255, np.uint8)
        manager = self._manager(image)
        manager._comic_lines = Mock(side_effect=RuntimeError("no comic"))
        manager._detect_yolo_bubbles = Mock(side_effect=RuntimeError("no yolo"))

        with self.assertRaisesRegex(RuntimeError, "no comic"):
            self._run(manager, image, "hybrid")

    def test_blank_pages_give_no_blocks(self):
        image = np.full((50, 50, 3), 255, np.uint8)
        self.assertEqual(self._run(self._manager(image), image, "hybrid"), [])

    def test_ocr_blanks_everything_outside_the_group_with_its_fill_colour(self):
        image = np.full((100, 200, 3), self.BUBBLE_BGR, np.uint8)
        _paint(image, _quad(150, 10, 30, 80), (0, 0, 255))  # a neighbouring text that must not be read
        _paint(image, _quad(20, 30, 60, 20), (0, 0, 0))
        manager = self._manager(image, lines=[_quad(20, 30, 60, 20)], texts=("kept",))

        self._run(manager, image, "hybrid")

        roi = manager._ocr_text_from_roi.call_args.args[0]
        self.assertFalse(np.any(np.all(roi == (0, 0, 255), axis=2)))
        self.assertTrue(np.any(np.all(roi == (0, 0, 0), axis=2)))

    def test_pdf_text_boxes_outside_bubbles_get_an_outline_around_the_comic_lines(self):
        image = np.full((200, 300, 3), self.ART_BGR, np.uint8)
        bubble = [[10, 10], [110, 10], [110, 110], [10, 110]]
        _paint(image, bubble, self.BUBBLE_BGR)
        manager = OcrManager()
        manager._detect_bubbles = Mock(return_value=[{"bbox": [10, 10, 110, 110], "polygons": [bubble]}])
        manager._comic_lines = Mock(return_value=[_quad(160, 40, 80, 20)])
        inside = TextBlock(QRectF(20, 20, 60, 20), "in")
        outside = TextBlock(QRectF(155, 35, 90, 30), "out")

        with patch("manga_editor.ocr_engine.load_cv_image", return_value=image):
            stats = manager.detect_masks_for_blocks("page.png", [inside, outside], "hybrid")

        self.assertEqual((stats["matched"], stats["unmatched"], stats["detector"]), (2, 0, "hybrid"))
        self.assertEqual(inside.mask_polygons, [[[float(x), float(y)] for x, y in bubble]])
        xs = [point[0] for point in outside.mask_polygons[0]]
        self.assertLessEqual(min(xs), 160)
        self.assertGreaterEqual(max(xs), 240)

    def test_vertical_chinese_uses_recognition_polygons_and_skips_empty_text(self):
        result = {
            "rec_texts": ["left", "", "right"],
            "rec_polys": np.array([
                [[10, 10], [30, 10], [30, 100], [10, 100]],
                [[40, 10], [60, 10], [60, 100], [40, 100]],
                [[80, 10], [100, 10], [100, 100], [80, 100]],
            ]),
        }
        self.assertEqual(OcrManager._ordered_chinese_texts(result, vertical=True), ["right", "left"])

    def test_vertical_chinese_preserves_text_when_geometry_is_missing_or_invalid(self):
        for geometry in (None, [], [[0, 0, 0, 0], [1, 2, 3, 4]]):
            result = {"rec_texts": ["first", "second"], "rec_boxes": geometry}
            self.assertEqual(OcrManager._ordered_chinese_texts(result, vertical=True), ["first", "second"])

    def test_chinese_modes_share_server_reader_but_use_different_reading_order(self):
        manager = OcrManager()
        with patch("manga_editor.ocr_engine.PADDLEOCR_AVAILABLE", True), patch(
            "manga_editor.ocr_engine._PaddleOCR", ModernPaddleStub,
        ):
            reader = manager._ensure_paddle_reader("Tiếng Trung (ngang)")
            reader.results = [{
                "rec_texts": ["left", "right"],
                "rec_boxes": [[10, 10, 30, 100], [80, 10, 100, 100]],
            }]
            roi = np.zeros((120, 120, 3), dtype=np.uint8)
            self.assertEqual(manager._paddle_ocr_roi(roi, "Tiếng Trung (ngang)"), "left right")
            self.assertEqual(manager._paddle_ocr_roi(roi, "Tiếng Trung (dọc phải→trái)"), "right left")
            self.assertIs(reader, manager._ensure_paddle_reader("Tiếng Trung (dọc phải→trái)"))

    def test_chinese_modes_select_page_direction_and_translation_source(self):
        from manga_editor.main_window import MangaEditorPro

        for label, expected_direction in (
            ("Tiếng Trung (ngang)", 0), ("Tiếng Trung (dọc phải→trái)", 1),
        ):
            window = SimpleNamespace(
                settings=Mock(), ocr_manager=Mock(), direction_combo=Mock(),
                lang_combo=SimpleNamespace(currentText=lambda: label),
                ribbon=SimpleNamespace(
                    trans_source_combo=SimpleNamespace(currentIndex=lambda: 0),
                    _lang_items=[("Auto", None)],
                ),
            )
            MangaEditorPro.on_lang_changed(window, label)
            window.direction_combo.setCurrentIndex.assert_called_once_with(expected_direction)
            window.settings.setValue.assert_called_once_with("last_language", label)
            self.assertEqual(MangaEditorPro._get_source_lang(window), "zh")


class MergeOverlappingBubblesTests(unittest.TestCase):
    def test_interleaved_lobes_give_two_regions(self):
        columns = [
            ("C", 139, 45, 194, 171), ("D", 186, 48, 237, 211), ("E", 233, 50, 282, 212),
            ("F", 276, 48, 329, 214), ("G", 322, 49, 375, 215),
            ("H", 56, 282, 104, 401), ("I", 102, 282, 151, 446),
            ("J", 148, 283, 198, 447), ("K", 194, 282, 243, 447),
        ]
        result = {
            "rec_texts": [col[0] for col in columns],
            "rec_polys": [[[l, t], [r, t], [r, b], [l, b]] for _, l, t, r, b in columns],
        }
        regions = OcrManager._vertical_chinese_regions(result)
        self.assertEqual([region["text"] for region in regions], ["G F E D C", "K J I H"])

    @staticmethod
    def _box(x1, y1, x2, y2):
        return {"bbox": [x1, y1, x2, y2], "polygons": [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]}

    def test_halves_are_fused_into_the_whole_bubble(self):
        whole, upper, lower = self._box(0, 0, 100, 200), self._box(0, 0, 100, 110), self._box(0, 90, 100, 200)
        merged = OcrManager._merge_overlapping_bubbles([upper, lower, whole, self._box(300, 0, 400, 100)])
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["bbox"], [0, 0, 100, 200])
        self.assertEqual(len(merged[0]["polygons"]), 1)

    def test_touching_bubbles_stay_separate(self):
        merged = OcrManager._merge_overlapping_bubbles([self._box(0, 0, 100, 100), self._box(95, 0, 200, 100)])
        self.assertEqual(len(merged), 2)


if __name__ == "__main__":
    unittest.main()
