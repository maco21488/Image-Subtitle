import numpy as np
import cv2
import easyocr
from huggingface_hub import hf_hub_download, snapshot_download
from ultralytics import YOLO
from PIL import Image
import os
import sys
import importlib.util
import urllib.request
import warnings
from pathlib import Path

from manga_ocr import MangaOcr
from .utils import load_cv_image, rect_from_bbox

# torch MUST be imported before paddle/paddleocr on Windows
# to avoid DLL conflicts (torch\lib\shm.dll WinError 127)
import torch

# try:
#     from paddleocr import PaddleOCR as _PaddleOCR
#     PADDLEOCR_AVAILABLE = True
# except ImportError:
#     PADDLEOCR_AVAILABLE = False
#     _PaddleOCR = None
# _PADDLE_FLAGS_SET = False

try:
    from transformers import AutoModel, AutoTokenizer
    import torchvision.transforms as T
    from torchvision.transforms.functional import InterpolationMode
    VINTERN_AVAILABLE = True
except ImportError:
    VINTERN_AVAILABLE = False

try:
    from paddleocr import PaddleOCR as _PaddleOCR
    PADDLEOCR_AVAILABLE = True
except Exception:
    PADDLEOCR_AVAILABLE = False
    _PaddleOCR = None

from .models import TextBlock
from PyQt6.QtCore import QRectF
from .runtime_paths import ensure_runtime_directories


class OcrManager:
    def __init__(self):
        self.layout = ensure_runtime_directories()
        self.reader_en_vi = None
        self.reader_ja = None
        self.current_reader = None
        self.bubble_detector = None
        self.comic_detector = None
        self.comic_detector_module = None
        self.manga_reader = None  # Lazy load
        self.paddle_reader_vi = None
        self.paddle_reader_ja = None
        self.paddle_reader_full = {}
        self.vintern_model = None
        self.vintern_tokenizer = None

    def bubble_model_path(self):
        return os.path.join(self.layout["bubble_models_dir"], "manga_bubble_seg.onnx")

    def load_bubble_detector(self):
        try:
            model_path = self.bubble_model_path()
            if not os.path.exists(model_path):
                model_path = hf_hub_download(
                    repo_id="khanhromvn/manga_bubble_seg",
                    filename="manga_bubble_seg.onnx",
                    local_dir=self.layout["bubble_models_dir"],
                    cache_dir=self.layout["hf_hub_cache"],
                )
            self.bubble_detector = YOLO(model_path, task="segment")
        except Exception:
            self.bubble_detector = None

    def comic_detector_model_path(self):
        model_dir = Path(self.layout["models_dir"]) / "comic_text_detector"
        model_dir.mkdir(parents=True, exist_ok=True)
        onnx_path = model_dir / "comictextdetector.pt.onnx"
        pt_path = model_dir / "comictextdetector.pt"
        if onnx_path.exists():
            return str(onnx_path)
        return str(pt_path)

    def _ensure_comic_detector_model(self):
        model_path = Path(self.comic_detector_model_path())
        if model_path.exists():
            return str(model_path)

        url = "https://github.com/zyddnys/manga-image-translator/releases/download/beta-0.3/comictextdetector.pt"
        urllib.request.urlretrieve(url, str(model_path))
        return str(model_path)

    def _load_comic_detector_module(self):
        if self.comic_detector_module is not None:
            return self.comic_detector_module

        detector_root = None
        candidates = [Path(__file__).resolve().parent.parent / "comic-text-detector"]
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(getattr(sys, "_MEIPASS")) / "comic-text-detector")
        for candidate in candidates:
            if candidate.exists():
                detector_root = candidate
                break
        if detector_root is None:
            raise RuntimeError("Không tìm thấy thư mục comic-text-detector")

        inference_file = detector_root / "inference.py"
        if not inference_file.exists():
            raise RuntimeError("Không tìm thấy module comic-text-detector/inference.py")

        root_str = str(detector_root)
        if root_str not in sys.path:
            sys.path.insert(0, root_str)

        warnings.filterwarnings(
            "ignore",
            message="pkg_resources is deprecated as an API.*",
            category=UserWarning,
        )

        # PaddleOCR pollutes sys.path with internal dirs (e.g. ppocr/) that
        # contain a 'utils' package, shadowing comic-text-detector/utils.
        # Temporarily hide those paths and any cached 'utils' modules.
        paddleocr_paths = [
            p for p in sys.path
            if "paddleocr" in p.lower() and p != root_str
        ]
        for p in paddleocr_paths:
            sys.path.remove(p)

        saved_utils = {}
        for key in list(sys.modules):
            if key == "utils" or key.startswith("utils."):
                saved_utils[key] = sys.modules.pop(key)

        module_name = "comic_text_detector_inference"
        spec = importlib.util.spec_from_file_location(module_name, str(inference_file))
        if spec is None or spec.loader is None:
            sys.path.extend(paddleocr_paths)
            sys.modules.update(saved_utils)
            raise RuntimeError("Không thể nạp module comic-text-detector")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            # Restore paddleocr paths and saved utils modules
            sys.path.extend(paddleocr_paths)
            for key, mod in saved_utils.items():
                sys.modules.setdefault(key, mod)
        self.comic_detector_module = module
        return module

    def load_comic_detector(self):
        if self.comic_detector is not None:
            return self.comic_detector

        try:
            module = self._load_comic_detector_module()
            model_path = self._ensure_comic_detector_model()
            TextDetector = getattr(module, "TextDetector", None)
            if TextDetector is None:
                raise RuntimeError("TextDetector không tồn tại trong inference.py")
            has_cuda = hasattr(cv2, "cuda") and cv2.cuda.getCudaEnabledDeviceCount() > 0
            device = "cuda" if has_cuda else "cpu"
            self.comic_detector = TextDetector(model_path=model_path, input_size=1024, device=device, act="leaky")
        except Exception as exc:
            self.comic_detector = None
            raise RuntimeError(f"Không thể nạp Comic Text Detector: {exc}") from exc
        return self.comic_detector

    def runtime_status(self):
        easyocr_model_dir = Path(self.layout["easyocr_models_dir"]) / "model"
        easyocr_files = list(easyocr_model_dir.glob("*.pth")) if easyocr_model_dir.exists() else []

        hf_hub = Path(self.layout["hf_hub_cache"])
        hf_entries = [p.name for p in hf_hub.glob("models--*")] if hf_hub.exists() else []
        manga_cached = any("manga-ocr" in name.lower() for name in hf_entries)

        return {
            "bubble_model": os.path.exists(self.bubble_model_path()),
            "easyocr_models": len(easyocr_files) > 0,
            "manga_ocr_model": manga_cached,
            "hf_entries": hf_entries,
        }

    def _get_manga_ocr_local_path(self):
        """Return local snapshot path for manga-ocr-base if already cached, else None."""
        try:
            return snapshot_download(
                repo_id="kha-white/manga-ocr-base",
                cache_dir=self.layout["hf_hub_cache"],
                local_files_only=True,
            )
        except Exception:
            return None

    def _ensure_manga_ocr_reader(self):
        if self.manga_reader is not None:
            return self.manga_reader

        # Try loading from local cache first (no network)
        local_path = self._get_manga_ocr_local_path()
        if local_path:
            try:
                self.manga_reader = MangaOcr(pretrained_model_name_or_path=local_path)
                return self.manga_reader
            except Exception:
                pass

        # Not cached – download then load from local path
        try:
            local_path = snapshot_download(
                repo_id="kha-white/manga-ocr-base",
                cache_dir=self.layout["hf_hub_cache"],
                local_files_only=False,
                resume_download=True,
            )
            self.manga_reader = MangaOcr(pretrained_model_name_or_path=local_path)
            return self.manga_reader
        except Exception as exc:
            raise RuntimeError(
                "Không thể khởi tạo MangaOCR. Ứng dụng đã thử tải model tự động nhưng thất bại. "
                "Vui lòng kiểm tra mạng/SSL hoặc chạy 'Kiểm tra setup' để tải model thủ công."
            ) from exc

    def _paddleocr_available(self):
        return bool(PADDLEOCR_AVAILABLE and _PaddleOCR is not None)

    def _resize_for_ocr(self, roi, max_side=800):
        """Resize very large OCR regions down to a manageable size."""
        h, w = roi.shape[:2]
        max_dim = max(h, w)
        if max_dim <= max_side:
            return roi, 1.0
        scale = max_side / float(max_dim)
        resized = cv2.resize(
            roi,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
        return resized, scale

    def _resize_for_detection(self, img_cv, max_side=1600):
        """Resize very large pages down before bubble/text detection."""
        h, w = img_cv.shape[:2]
        max_dim = max(h, w)
        if max_dim <= max_side:
            return img_cv, 1.0
        scale = max_side / float(max_dim)
        resized = cv2.resize(
            img_cv,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
        return resized, scale

        # Not cached – download then load from local path
        try:
            local_path = snapshot_download(
                repo_id="kha-white/manga-ocr-base",
                cache_dir=self.layout["hf_hub_cache"],
                local_files_only=False,
                resume_download=True,
            )
            self.manga_reader = MangaOcr(pretrained_model_name_or_path=local_path)
            return self.manga_reader
        except Exception as exc:
            raise RuntimeError(
                "Không thể khởi tạo MangaOCR. Ứng dụng đã thử tải model tự động nhưng thất bại. "
                "Vui lòng kiểm tra mạng/SSL hoặc chạy 'Kiểm tra setup' để tải model thủ công."
            ) from exc

    def ensure_models(self):
        """Download/load OCR models if missing."""
        if self.bubble_detector is None:
            self.load_bubble_detector()
        if self.reader_en_vi is None:
            self.reader_en_vi = easyocr.Reader(["vi", "en"])
        if self.reader_ja is None:
            self.reader_ja = easyocr.Reader(["ja", "en"])
        self._ensure_manga_ocr_reader()

    def get_manga_reader(self):
        """Lazy load manga reader to avoid CUDA issues during init"""
        return self._ensure_manga_ocr_reader()

    def load_ocr_by_lang(self, lang):
        if "Nhật" in lang:
            if self.reader_ja is None:
                self.reader_ja = easyocr.Reader(["ja", "en"])
            self.current_reader = self.reader_ja
        else:
            if self.reader_en_vi is None:
                self.reader_en_vi = easyocr.Reader(["vi", "en"])
            self.current_reader = self.reader_en_vi

    # ── Vintern (5CD-AI/Vintern-1B-v3_5) ──────────────────────
    _VINTERN_MEAN = (0.485, 0.456, 0.406)
    _VINTERN_STD = (0.229, 0.224, 0.225)
    _VINTERN_MODEL_ID = "5CD-AI/Vintern-1B-v3_5"

    def _find_local_hf_snapshot(self, repo_id):
        cache_dirs = []
        for value in [
            self.layout.get("hf_hub_cache"),
            os.environ.get("HUGGINGFACE_HUB_CACHE"),
            os.environ.get("HF_HOME"),
            str(Path.home() / ".cache" / "huggingface" / "hub"),
        ]:
            if value:
                cache_dirs.append(Path(value))

        seen = set()
        for cache_dir in cache_dirs:
            if not cache_dir:
                continue
            cache_dir = cache_dir if cache_dir.is_absolute() else Path(cache_dir)
            key = str(cache_dir)
            if key in seen:
                continue
            seen.add(key)
            try:
                return snapshot_download(
                    repo_id=repo_id,
                    cache_dir=str(cache_dir),
                    local_files_only=True,
                    resume_download=True,
                )
            except Exception:
                continue
        return None

    def _download_vintern_model(self):
        print(f"[Vintern] Đang tải model từ Hugging Face: {self._VINTERN_MODEL_ID}")
        cache_dir = self.layout.get("hf_hub_cache")
        try:
            local_path = snapshot_download(
                repo_id=self._VINTERN_MODEL_ID,
                cache_dir=cache_dir,
                local_files_only=False,
                resume_download=True,
            )
            print(f"[Vintern] Đã tải xong model vào: {local_path}")
            return local_path
        except Exception as exc:
            print(f"[Vintern] Tải model thất bại: {exc}")
            raise

    def _ensure_vintern(self):
        if self.vintern_model is not None:
            return
        if not VINTERN_AVAILABLE:
            raise RuntimeError(
                "Vintern chưa được cài đặt. Chạy: pip install transformers torchvision"
            )

        local_model_path = self._find_local_hf_snapshot(self._VINTERN_MODEL_ID)

        if not local_model_path:
            local_model_path = self._download_vintern_model()

        if not local_model_path:
            checked_paths = [
                self.layout.get("hf_hub_cache"),
                os.environ.get("HUGGINGFACE_HUB_CACHE"),
                os.environ.get("HF_HOME"),
                str(Path.home() / ".cache" / "huggingface" / "hub"),
            ]
            checked_paths = [p for p in checked_paths if p]
            raise RuntimeError(
                "Vintern model chưa có trong cache cục bộ và không thể tải tự động. "
                "Đã kiểm tra: " + ", ".join(checked_paths)
            )

        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        dtype = torch.float16 if device == 'cuda' else torch.float32
        self.vintern_model = AutoModel.from_pretrained(
            local_model_path,
            torch_dtype=dtype,
            low_cpu_mem_usage=True,
            trust_remote_code=True,
            use_flash_attn=False,
            local_files_only=True,
        ).eval().to(device)
        self.vintern_tokenizer = AutoTokenizer.from_pretrained(
            local_model_path,
            trust_remote_code=True,
            use_fast=False,
            local_files_only=True,
        )

    def _vintern_build_transform(self, input_size=448):
        return T.Compose([
            T.Lambda(lambda img: img.convert('RGB') if img.mode != 'RGB' else img),
            T.Resize((input_size, input_size), interpolation=InterpolationMode.BICUBIC),
            T.ToTensor(),
            T.Normalize(mean=self._VINTERN_MEAN, std=self._VINTERN_STD),
        ])

    @staticmethod
    def _vintern_find_closest_aspect_ratio(aspect_ratio, target_ratios, width, height, image_size):
        best_ratio_diff = float('inf')
        best_ratio = (1, 1)
        area = width * height
        for ratio in target_ratios:
            target_aspect_ratio = ratio[0] / ratio[1]
            ratio_diff = abs(aspect_ratio - target_aspect_ratio)
            if ratio_diff < best_ratio_diff:
                best_ratio_diff = ratio_diff
                best_ratio = ratio
            elif ratio_diff == best_ratio_diff:
                if area > 0.5 * image_size * image_size * ratio[0] * ratio[1]:
                    best_ratio = ratio
        return best_ratio

    def _vintern_dynamic_preprocess(self, image, min_num=1, max_num=6, image_size=448):
        orig_width, orig_height = image.size
        aspect_ratio = orig_width / orig_height
        target_ratios = set(
            (i, j) for n in range(min_num, max_num + 1)
            for i in range(1, n + 1) for j in range(1, n + 1)
            if min_num <= i * j <= max_num
        )
        target_ratios = sorted(target_ratios, key=lambda x: x[0] * x[1])
        target_aspect_ratio = self._vintern_find_closest_aspect_ratio(
            aspect_ratio, target_ratios, orig_width, orig_height, image_size)
        target_width = image_size * target_aspect_ratio[0]
        target_height = image_size * target_aspect_ratio[1]
        blocks = target_aspect_ratio[0] * target_aspect_ratio[1]
        resized_img = image.resize((target_width, target_height))
        processed_images = []
        for i in range(blocks):
            box = (
                (i % (target_width // image_size)) * image_size,
                (i // (target_width // image_size)) * image_size,
                ((i % (target_width // image_size)) + 1) * image_size,
                ((i // (target_width // image_size)) + 1) * image_size,
            )
            processed_images.append(resized_img.crop(box))
        if len(processed_images) != 1:
            thumbnail_img = image.resize((image_size, image_size))
            processed_images.append(thumbnail_img)
        return processed_images

    def _vintern_load_image(self, pil_image, max_num=6):
        transform = self._vintern_build_transform()
        images = self._vintern_dynamic_preprocess(pil_image, max_num=max_num)
        pixel_values = torch.stack([transform(img) for img in images])
        return pixel_values

    def _vintern_ocr_roi(self, roi):
        """OCR a region using Vintern-1B multimodal model."""
        self._ensure_vintern()
        pil_img = Image.fromarray(cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))
        device = next(self.vintern_model.parameters()).device
        dtype = next(self.vintern_model.parameters()).dtype
        pixel_values = self._vintern_load_image(pil_img, max_num=6).to(dtype).to(device)
        generation_config = dict(
            max_new_tokens=512, do_sample=False, num_beams=3,
            repetition_penalty=2.5,
        )
        question = '<image>\nĐọc tất cả chữ trong ảnh, chỉ trả về nội dung chữ, không giải thích.'
        response, _ = self.vintern_model.chat(
            self.vintern_tokenizer, pixel_values, question,
            generation_config, history=None, return_history=True,
        )
        return response.strip()

    def _resolve_ocr_method(self, lang, ocr_method):
        method = str(ocr_method or "auto").strip().lower()
        if method == "vietocr":
            method = "vintern"  # backward compat
        if method not in {"auto", "easyocr", "mangaocr", "paddleocr", "vintern"}:
            method = "auto"
        if method == "auto":
            if "Nhật" in str(lang):
                return "mangaocr"
            if self._paddleocr_available():
                return "paddleocr"
            return "easyocr"
        return method

    def _ensure_paddle_reader(self, lang, detect=False):
        if not self._paddleocr_available():
            raise RuntimeError(
                "PaddleOCR chưa được cài đặt. Chạy: pip install paddleocr paddlepaddle"
            )

        if "Nhật" in str(lang):
            lang_code = "japan"
        elif "vi" in str(lang).lower():
            lang_code = "vi"
        else:
            lang_code = "en"

        if detect:
            if lang_code not in self.paddle_reader_full:
                self.paddle_reader_full[lang_code] = _PaddleOCR(
                    det=True,
                    rec=True,
                    cls=False,
                    use_angle_cls=False,
                    lang=lang_code,
                    use_gpu=False,
                    show_log=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_full[lang_code]

        if lang_code == "japan":
            if self.paddle_reader_ja is None:
                self.paddle_reader_ja = _PaddleOCR(
                    det=False,
                    rec=True,
                    cls=False,
                    use_angle_cls=False,
                    lang="japan",
                    use_gpu=False,
                    show_log=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_ja

        if lang_code == "vi":
            if self.paddle_reader_vi is None:
                self.paddle_reader_vi = _PaddleOCR(
                    det=False,
                    rec=True,
                    cls=False,
                    use_angle_cls=False,
                    lang="vi",
                    use_gpu=False,
                    show_log=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_vi

        if self.paddle_reader_vi is None:
            self.paddle_reader_vi = _PaddleOCR(
                det=False,
                rec=True,
                cls=False,
                use_angle_cls=False,
                lang="en",
                use_gpu=False,
                show_log=False,
                enable_mkldnn=False,
            )
        return self.paddle_reader_vi

    def _paddle_ocr_roi(self, roi, lang, detect=False):
        if not self._paddleocr_available():
            return ""

        reader = self._ensure_paddle_reader(lang, detect=detect)
        try:
            if detect:
                result = reader.ocr(roi, det=True, cls=False)
            else:
                result = reader.ocr(roi, det=False, cls=False)
        except TypeError:
            if detect:
                result = reader.ocr(roi, cls=False)
            else:
                result = reader.ocr(roi, cls=False)

        texts = []
        if result:
            for page in result:
                if not isinstance(page, (list, tuple)):
                    continue
                for line in page:
                    if isinstance(line, (list, tuple)) and len(line) >= 2:
                        text_info = line[1]
                        if isinstance(text_info, (list, tuple)) and text_info:
                            first_value = text_info[0]
                            if isinstance(first_value, str):
                                texts.append(first_value)
                            elif isinstance(first_value, (list, tuple)) and first_value:
                                texts.append(str(first_value[0]))
                        elif isinstance(text_info, str):
                            texts.append(text_info)
                    elif isinstance(line, str):
                        texts.append(line)
        return " ".join(t for t in texts if t.strip())

    def _ocr_text_from_roi(self, roi, lang, ocr_method, full_page=False):
        method = self._resolve_ocr_method(lang, ocr_method)
        if method == "mangaocr":
            roi_pil = Image.fromarray(cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))
            return str(self.get_manga_reader()(roi_pil))

        if method == "paddleocr":
            return self._paddle_ocr_roi(roi, lang, detect=full_page)

        if method == "vintern":
            return self._vintern_ocr_roi(roi)

        self.load_ocr_by_lang(lang)
        reader = self.current_reader
        if reader is None:
            return ""
        roi_for_ocr, _ = self._resize_for_ocr(roi, max_side=800)
        results = reader.readtext(roi_for_ocr, paragraph=False)
        return " ".join([item[1] for item in results])

    def _normalize_poly_points(self, poly):
        points = []
        if poly is None:
            return points
        if isinstance(poly, np.ndarray):
            arr = poly.reshape(-1).tolist()
            if len(arr) >= 8 and len(arr) % 2 == 0:
                for i in range(0, len(arr), 2):
                    points.append([float(arr[i]), float(arr[i + 1])])
                return points
        if isinstance(poly, list):
            if len(poly) >= 4 and all(not isinstance(v, (list, tuple, np.ndarray)) for v in poly):
                if len(poly) % 2 == 0:
                    for i in range(0, len(poly), 2):
                        points.append([float(poly[i]), float(poly[i + 1])])
                    return points
            for p in poly:
                if isinstance(p, (list, tuple, np.ndarray)) and len(p) >= 2:
                    points.append([float(p[0]), float(p[1])])
        return points

    def _detect_with_comic_text_detector(self, img_cv):
        detector = self.load_comic_detector()
        _, _, blk_list = detector(img_cv)
        detections = []
        for blk in blk_list or []:
            if not hasattr(blk, "xyxy") or len(blk.xyxy) != 4:
                continue
            x1, y1, x2, y2 = [int(v) for v in blk.xyxy]
            polygons = []
            for poly in getattr(blk, "lines", []) or []:
                pts = self._normalize_poly_points(poly)
                if len(pts) >= 3:
                    polygons.append(pts)
            detections.append({"bbox": [x1, y1, x2, y2], "polygons": polygons})
        return detections

    def _refine_bubble_polygon(self, img_cv, polygon):
        """Refine detector polygon to better follow bubble contour.

        The refinement is constrained by the original polygon mask to avoid spill.
        """
        if not polygon or len(polygon) < 3:
            return polygon

        h, w = img_cv.shape[:2]
        rough_mask = np.zeros((h, w), dtype=np.uint8)
        pts = np.array([[int(p[0]), int(p[1])] for p in polygon], dtype=np.int32).reshape((-1, 1, 2))
        cv2.fillPoly(rough_mask, [pts], 255)

        ys, xs = np.where(rough_mask > 0)
        if len(xs) == 0:
            return polygon

        x1, x2 = max(0, int(xs.min())), min(w, int(xs.max()) + 1)
        y1, y2 = max(0, int(ys.min())), min(h, int(ys.max()) + 1)
        roi = img_cv[y1:y2, x1:x2]
        roi_mask = rough_mask[y1:y2, x1:x2]
        if roi.size == 0:
            return polygon

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

        # Estimate bubble background intensity from center region.
        rh, rw = roi.shape[:2]
        margin_y = max(3, rh // 5)
        margin_x = max(3, rw // 5)
        cy1, cy2 = margin_y, max(margin_y + 1, rh - margin_y)
        cx1, cx2 = margin_x, max(margin_x + 1, rw - margin_x)
        center = roi[cy1:cy2, cx1:cx2]
        if center.size == 0:
            return polygon
        center_gray = cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)
        median_gray = float(np.median(center_gray))

        tolerance = 32
        low = max(0, int(median_gray - tolerance))
        high = min(255, int(median_gray + tolerance))
        thresh = cv2.inRange(gray, low, high)

        # Constrain by original rough mask so fill never leaks out of detected area.
        constrained = cv2.bitwise_and(thresh, roi_mask)
        contours, _ = cv2.findContours(constrained, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return polygon

        best = max(contours, key=cv2.contourArea)
        if cv2.contourArea(best) < max(20.0, 0.15 * float(np.count_nonzero(roi_mask))):
            return polygon

        epsilon = max(1.0, 0.004 * cv2.arcLength(best, True))
        simplified = cv2.approxPolyDP(best, epsilon, True)
        refined = []
        for p in simplified:
            px = float(p[0][0] + x1)
            py = float(p[0][1] + y1)
            refined.append([px, py])

        return refined if len(refined) >= 3 else polygon

    def _estimate_mask_fill_color(self, img_cv, polygon):
        """Estimate bubble fill color as hex string from polygon interior center."""
        if not polygon or len(polygon) < 3:
            return "#FFFFFF"

        h, w = img_cv.shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)
        pts = np.array([[int(p[0]), int(p[1])] for p in polygon], dtype=np.int32).reshape((-1, 1, 2))
        cv2.fillPoly(mask, [pts], 255)

        ys, xs = np.where(mask > 0)
        if len(xs) == 0:
            return "#FFFFFF"

        x1, x2 = max(0, int(xs.min())), min(w, int(xs.max()) + 1)
        y1, y2 = max(0, int(ys.min())), min(h, int(ys.max()) + 1)
        roi = img_cv[y1:y2, x1:x2]
        roi_mask = mask[y1:y2, x1:x2]
        if roi.size == 0:
            return "#FFFFFF"

        rh, rw = roi.shape[:2]
        margin_y = max(3, rh // 5)
        margin_x = max(3, rw // 5)
        cy1, cy2 = margin_y, max(margin_y + 1, rh - margin_y)
        cx1, cx2 = margin_x, max(margin_x + 1, rw - margin_x)

        center = roi[cy1:cy2, cx1:cx2]
        center_mask = roi_mask[cy1:cy2, cx1:cx2]
        if center.size > 0 and np.count_nonzero(center_mask) > 0:
            pixels = center[center_mask > 0]
        else:
            pixels = roi[roi_mask > 0]

        if pixels.size == 0:
            return "#FFFFFF"

        b, g, r = np.median(pixels, axis=0)
        return f"#{int(r):02X}{int(g):02X}{int(b):02X}"

    def run_image_ocr(self, image_path, lang, ocr_method="auto", detect_method="yolo"):
        """Run OCR with selectable bubble detection and OCR method."""
        img_cv = load_cv_image(image_path)
        blocks = []

        detect_mode = str(detect_method or "yolo").strip().lower()
        if detect_mode not in {"yolo", "comic", "none"}:
            detect_mode = "yolo"

        if detect_mode == "none":
            full_text = self._ocr_text_from_roi(img_cv, lang, ocr_method, full_page=True)
            if full_text.strip():
                h, w = img_cv.shape[:2]
                block = TextBlock(QRectF(0, 0, w, h), full_text)
                block.mask_rects = [[0, 0, w, h]]
                blocks.append(block)
            return blocks

        detections = []
        if detect_mode == "comic":
            resized_img_cv, resize_scale = self._resize_for_detection(img_cv, max_side=1600)
            detections = self._detect_with_comic_text_detector(resized_img_cv)
            for det in detections:
                det["bbox"] = [int(coord / resize_scale) for coord in det["bbox"]]
                det["polygons"] = [
                    [[float(x / resize_scale), float(y / resize_scale)] for x, y in poly]
                    for poly in det.get("polygons", [])
                ]
        else:
            if self.bubble_detector is None:
                self.load_bubble_detector()
            if self.bubble_detector is None:
                raise RuntimeError("YOLO bubble detector chưa được nạp")

            resized_img_cv, resize_scale = self._resize_for_detection(img_cv, max_side=1600)
            results = self.bubble_detector.predict(resized_img_cv, conf=0.3, retina_masks=True)
            if results and results[0].boxes is not None:
                result0 = results[0]
                boxes_xyxy = result0.boxes.xyxy.cpu().numpy()
                poly_list = []
                if getattr(result0, "masks", None) is not None and getattr(result0.masks, "xy", None) is not None:
                    poly_list = result0.masks.xy
                for idx, box in enumerate(boxes_xyxy):
                    x1, y1, x2, y2 = [int(v) for v in box]
                    x1, y1, x2, y2 = [
                        max(0, int(x / resize_scale)) for x in (x1, y1, x2, y2)
                    ]
                    polygons = []
                    if idx < len(poly_list):
                        raw_poly = poly_list[idx]
                        polygon = []
                        for point in raw_poly:
                            if len(point) >= 2:
                                polygon.append([float(point[0] / resize_scale), float(point[1] / resize_scale)])
                        if len(polygon) >= 3:
                            polygons.append(self._refine_bubble_polygon(img_cv, polygon))
                    detections.append({"bbox": [x1, y1, x2, y2], "polygons": polygons})

        for det in detections:
            x1, y1, x2, y2 = det["bbox"]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = max(x1 + 1, x2), max(y1 + 1, y2)
            x2 = min(x2, img_cv.shape[1])
            y2 = min(y2, img_cv.shape[0])
            if x2 <= x1 or y2 <= y1:
                continue
            roi = img_cv[y1:y2, x1:x2]
            if roi.size == 0:
                continue
            text_value = self._ocr_text_from_roi(roi, lang, ocr_method)
            if text_value.strip():
                block = TextBlock(QRectF(x1, y1, x2 - x1, y2 - y1), text_value)
                polygons = det.get("polygons", [])
                if polygons:
                    block.mask_polygons = polygons
                    first_poly = polygons[0]
                    block.mask_fill_color = self._estimate_mask_fill_color(img_cv, first_poly)
                    xs = [p[0] for poly in polygons for p in poly]
                    ys = [p[1] for poly in polygons for p in poly]
                    if xs and ys:
                        bx1 = int(max(0, min(xs)))
                        by1 = int(max(0, min(ys)))
                        bx2 = int(max(xs))
                        by2 = int(max(ys))
                        block.mask_rects = [[bx1, by1, max(1, bx2 - bx1), max(1, by2 - by1)]]
                    else:
                        block.mask_rects = [[x1, y1, x2 - x1, y2 - y1]]
                else:
                    block.mask_rects = [[x1, y1, x2 - x1, y2 - y1]]
                blocks.append(block)
        return blocks

    def process_manual_region(self, image_path, rect, lang, ocr_method="auto", polygon=None):
        img_cv = load_cv_image(image_path)
        x, y, w, h = int(rect.x()), int(rect.y()), int(rect.width()), int(rect.height())
        roi = img_cv[y:y + h, x:x + w]
        if roi.size == 0:
            return None

        roi_for_ocr = roi
        normalized_polygon = None
        if isinstance(polygon, list):
            normalized_polygon = []
            for point in polygon:
                if isinstance(point, (list, tuple)) and len(point) == 2:
                    normalized_polygon.append([float(point[0]), float(point[1])])
            if len(normalized_polygon) >= 3:
                mask = np.zeros((h, w), dtype=np.uint8)
                pts = np.array(
                    [[int(p[0] - x), int(p[1] - y)] for p in normalized_polygon],
                    dtype=np.int32,
                )
                cv2.fillPoly(mask, [pts], 255)
                roi_for_ocr = roi.copy()
                roi_for_ocr[mask == 0] = 255
            else:
                normalized_polygon = None

        text_value = self._ocr_text_from_roi(roi_for_ocr, lang, ocr_method)
        if text_value.strip():
            block = TextBlock(QRectF(x, y, w, h), text_value)
            block.mask_rects = [[x, y, w, h]]
            if normalized_polygon:
                block.mask_polygons = [normalized_polygon]
            return block
        return None

    def refine_mask_contours(self, image_path, blocks):
        """Refine existing block mask polygons for a page using bubble-aware contour fitting."""
        if not image_path or not blocks:
            return 0
        img_cv = load_cv_image(image_path)
        refined_count = 0
        for block in blocks:
            base_poly = None
            if getattr(block, "mask_polygons", None):
                candidate = block.mask_polygons[0]
                if isinstance(candidate, list) and len(candidate) >= 3:
                    base_poly = [[float(p[0]), float(p[1])] for p in candidate if len(p) >= 2]
            if base_poly is None and getattr(block, "mask_rects", None):
                mr = block.mask_rects[0]
                if len(mr) == 4:
                    x, y, w, h = float(mr[0]), float(mr[1]), float(mr[2]), float(mr[3])
                    base_poly = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
            if not base_poly or len(base_poly) < 3:
                continue

            refined = self._refine_bubble_polygon(img_cv, base_poly)
            if not refined or len(refined) < 3:
                continue

            block.mask_polygons = [refined]
            block.mask_fill_color = self._estimate_mask_fill_color(img_cv, refined)
            xs = [p[0] for p in refined]
            ys = [p[1] for p in refined]
            bx1 = int(max(0, min(xs)))
            by1 = int(max(0, min(ys)))
            bx2 = int(max(xs))
            by2 = int(max(ys))
            block.mask_rects = [[bx1, by1, max(1, bx2 - bx1), max(1, by2 - by1)]]
            refined_count += 1
        return refined_count
