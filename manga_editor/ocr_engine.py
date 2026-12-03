import numpy as np
import cv2
import easyocr
from huggingface_hub import hf_hub_download, snapshot_download
from ultralytics import YOLO
from PIL import Image
import os
import sys
import importlib.util
import string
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
from . import text_grouping
from PyQt6.QtCore import QRectF
from .runtime_paths import ensure_runtime_directories


class OcrManager:
    def __init__(self):
        self.layout = ensure_runtime_directories()
        self.reader_en_vi = None
        self.reader_ja = None
        self.reader_zh = None
        self.current_reader = None
        self.bubble_detector = None
        self.comic_detector = None
        self.comic_detector_module = None
        self.manga_reader = None  # Lazy load
        self.paddle_reader_vi = None
        self.paddle_reader_ja = None
        self.paddle_reader_zh = None
        self.paddle_reader_full = {}
        self.vintern_model = None
        self.vintern_tokenizer = None
        self.vietocr_predictors = {}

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
            device = "cuda" if torch.cuda.is_available() else "cpu"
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

    @staticmethod
    def _paddle_gpu_available():
        try:
            import paddle

            return bool(
                paddle.device.is_compiled_with_cuda()
                and paddle.device.cuda.device_count() > 0
            )
        except Exception:
            return False

    def _create_paddle_reader(self, modern, **options):
        use_gpu = self._paddle_gpu_available()
        device_option = {"device": "gpu:0" if use_gpu else "cpu"} if modern else {"use_gpu": use_gpu}
        try:
            return _PaddleOCR(**options, **device_option)
        except Exception:
            if not use_gpu:
                raise
            cpu_option = {"device": "cpu"} if modern else {"use_gpu": False}
            return _PaddleOCR(**options, **cpu_option)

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
        if "Trung" in str(lang):
            self.current_reader = self.reader_zh
        elif "Nhật" in lang:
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
        model_cache_dir = str(Path(local_model_path).parents[2])
        self.vintern_model = AutoModel.from_pretrained(
            local_model_path,
            cache_dir=model_cache_dir,
            torch_dtype=dtype,
            low_cpu_mem_usage=True,
            trust_remote_code=True,
            use_flash_attn=False,
            local_files_only=True,
        ).eval().to(device)
        self.vintern_tokenizer = AutoTokenizer.from_pretrained(
            local_model_path,
            cache_dir=model_cache_dir,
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

    # def _vintern_ocr_roi(self, roi):
    #     """OCR a region using Vintern-1B multimodal model."""
    #     self._ensure_vintern()
    #     pil_img = Image.fromarray(cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))
    #     device = next(self.vintern_model.parameters()).device
    #     dtype = next(self.vintern_model.parameters()).dtype
    #     pixel_values = self._vintern_load_image(pil_img, max_num=6).to(dtype).to(device)
    #     generation_config = dict(
    #         max_new_tokens=512, do_sample=False, num_beams=3,
    #         repetition_penalty=2.5,
    #     )
    #     question = '<image>\nĐọc tất cả chữ trong ảnh, chỉ trả về nội dung chữ, không giải thích.'
    #     response, _ = self.vintern_model.chat(
    #         self.vintern_tokenizer, pixel_values, question,
    #         generation_config, history=None, return_history=True,
    #     )
    #     return response.strip()

    def _vintern_ocr_roi(self, roi):
        """OCR a region using Vintern-1B multimodal model."""
        self._ensure_vintern()

        pil_img = Image.fromarray(
            cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)
        )

        device = next(self.vintern_model.parameters()).device
        dtype = next(self.vintern_model.parameters()).dtype

        pixel_values = self._vintern_load_image(
            pil_img,
            max_num=2
        ).to(device=device, dtype=dtype)

        generation_config = dict(
            max_new_tokens=128,
            do_sample=False,
            num_beams=1,
            repetition_penalty=1.1,
        )

        question = (
            '<image>\n'
            'Đọc tất cả chữ trong ảnh, '
            'chỉ trả về nội dung chữ, không giải thích.'
        )

        with torch.inference_mode():
            response, _ = self.vintern_model.chat(
                self.vintern_tokenizer,
                pixel_values,
                question,
                generation_config,
                history=None,
                return_history=True,
            )

        return response.strip()

    # ── VietOCR (vgg_transformer) ─────────────────────────────
    _VIETOCR_WEIGHTS_URL = "https://vocr.vn/data/vietocr/vgg_transformer.pth"
    # Must match the vocabulary the published weights were trained with (229 symbols).
    _VIETOCR_VOCAB = (
        "aAàÀảẢãÃáÁạẠăĂằẰẳẲẵẴắẮặẶâÂầẦẩẨẫẪấẤậẬbBcCdDđĐeEèÈẻẺẽẼéÉẹẸêÊềỀểỂễỄếẾệỆ"
        "fFgGhHiIìÌỉỈĩĨíÍịỊjJkKlLmMnNoOòÒỏỎõÕóÓọỌôÔồỒổỔỗỖốỐộỘơƠờỜởỞỡỠớỚợỢ"
        "pPqQrRsStTuUùÙủỦũŨúÚụỤưƯừỪửỬữỮứỨựỰvVwWxXyYỳỲỷỶỹỸýÝỵỴzZ"
        + string.digits + string.punctuation + " "
    )

    # Fine-tuned on synthetic HL Comic/Cartoon lettering; same architecture and vocab as the base model.
    _VIETOCR_WEIGHT_FILES = {
        "vietocr": "vgg_transformer.pth",
        "vietocr_ft": "vgg_transformer_hl_comic.pth",
    }

    def vietocr_weights_path(self, variant="vietocr"):
        return Path(self.layout["models_dir"]) / "vietocr" / self._VIETOCR_WEIGHT_FILES[variant]

    def _vietocr_config(self, weights, device):
        return {
            "vocab": self._VIETOCR_VOCAB,
            "device": device,
            "seq_modeling": "transformer",
            "backbone": "vgg19_bn",
            "weights": str(weights),
            "cnn": {
                "pretrained": False,
                "ss": [[2, 2], [2, 2], [2, 1], [2, 1], [1, 1]],
                "ks": [[2, 2], [2, 2], [2, 1], [2, 1], [1, 1]],
                "hidden": 256,
            },
            "transformer": {
                "d_model": 256, "nhead": 8,
                "num_encoder_layers": 6, "num_decoder_layers": 6,
                "dim_feedforward": 2048, "max_seq_length": 1024,
                "pos_dropout": 0.1, "trans_dropout": 0.1,
            },
            "dataset": {"image_height": 32, "image_min_width": 32, "image_max_width": 512},
            "predictor": {"beamsearch": False},
        }

    def _ensure_vietocr(self, variant="vietocr"):
        if variant in self.vietocr_predictors:
            return self.vietocr_predictors[variant]
        if importlib.util.find_spec("vietocr") is None:
            raise RuntimeError("VietOCR chưa được cài đặt. Chạy: pip install vietocr")
        from vietocr.tool.predictor import Predictor

        weights = self.vietocr_weights_path(variant)
        if not weights.exists() and variant != "vietocr":
            raise RuntimeError(f"Không tìm thấy model VietOCR fine-tune: {weights}")
        if not weights.exists():
            weights.parent.mkdir(parents=True, exist_ok=True)
            partial = weights.with_name(weights.name + ".part")
            try:
                urllib.request.urlretrieve(self._VIETOCR_WEIGHTS_URL, str(partial))
                os.replace(partial, weights)
            except Exception as exc:
                raise RuntimeError(
                    f"Không thể tải model VietOCR. Hãy tải {self._VIETOCR_WEIGHTS_URL} "
                    f"và đặt vào {weights}"
                ) from exc

        devices = ["cuda:0", "cpu"] if torch.cuda.is_available() else ["cpu"]
        for index, device in enumerate(devices):
            try:
                self.vietocr_predictors[variant] = Predictor(self._vietocr_config(weights, device))
                break
            except Exception:
                if index == len(devices) - 1:
                    raise
        return self.vietocr_predictors[variant]

    def _paddle_line_polygons(self, roi):
        reader = self._ensure_paddle_reader("Tiếng Việt", detect=True)
        if not callable(getattr(reader, "predict", None)):
            raise RuntimeError("VietOCR cần PaddleOCR 3.x để tìm vị trí các dòng chữ.")
        polygons = []
        for page in reader.predict(roi):
            result = page.get("res", page) if isinstance(page, dict) else page.json.get("res", page.json)
            dt_polys = result.get("dt_polys")
            polygons.extend(np.asarray(poly, dtype=float) for poly in (dt_polys if dt_polys is not None else []))
        return polygons

    @staticmethod
    def _deskew_line_crop(roi, polygon):
        points = np.asarray(polygon, dtype=np.float32)
        if points.shape != (4, 2) or not np.isfinite(points).all():
            return None
        ordered = np.empty((4, 2), dtype=np.float32)
        sums = points.sum(axis=1)
        differences = points[:, 1] - points[:, 0]
        ordered[0] = points[np.argmin(sums)]
        ordered[1] = points[np.argmin(differences)]
        ordered[2] = points[np.argmax(sums)]
        ordered[3] = points[np.argmax(differences)]
        if len(np.unique(ordered, axis=0)) != 4:
            return None
        top_edge = ordered[1] - ordered[0]
        bottom_edge = ordered[2] - ordered[3]
        line_width = max(np.linalg.norm(top_edge), np.linalg.norm(bottom_edge))
        line_height = max(
            np.linalg.norm(ordered[3] - ordered[0]),
            np.linalg.norm(ordered[2] - ordered[1]),
        )
        if line_width < 2 or line_height < 2:
            return None
        angle = max(
            abs(float(np.degrees(np.arctan2(edge[1], edge[0]))))
            for edge in (top_edge, bottom_edge)
        )
        if angle <= 2.0:
            return None
        crop_width = max(2, int(round(line_width)))
        crop_height = max(2, int(round(line_height)))
        padding = max(2, int(round(line_height * 0.15)))
        destination = np.array([
            [padding, padding],
            [padding + crop_width - 1, padding],
            [padding + crop_width - 1, padding + crop_height - 1],
            [padding, padding + crop_height - 1],
        ], dtype=np.float32)
        transform = cv2.getPerspectiveTransform(ordered, destination)
        return cv2.warpPerspective(
            roi, transform,
            (crop_width + padding * 2, crop_height + padding * 2),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255, 255, 255),
        )

    def _vietocr_text_regions(self, roi, lang, variant="vietocr"):
        """Detect text lines with Paddle, read each with VietOCR, then group into regions."""
        if "Nhật" in str(lang) or "Trung" in str(lang):
            raise RuntimeError("VietOCR chỉ đọc chữ Latin (Việt/Anh). Hãy chọn OCR khác cho tiếng Nhật/Trung.")
        predictor = self._ensure_vietocr(variant)
        height, width = roi.shape[:2]
        crops, boxes = [], []
        for polygon in self._paddle_line_polygons(roi):
            left, top = polygon.min(axis=0)
            right, bottom = polygon.max(axis=0)
            pad = max(2, int(round((bottom - top) * 0.15)))
            x1, y1 = max(0, int(left) - pad), max(0, int(top) - pad)
            x2, y2 = min(width, int(np.ceil(right)) + pad), min(height, int(np.ceil(bottom)) + pad)
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            line_crop = self._deskew_line_crop(roi, polygon)
            if line_crop is None:
                line_crop = roi[y1:y2, x1:x2]
            crops.append(Image.fromarray(cv2.cvtColor(line_crop, cv2.COLOR_BGR2RGB)))
            boxes.append([left, top, right, bottom])
        if not crops:
            return []
        texts = predictor.predict_batch(crops)
        return self._horizontal_text_regions({"rec_texts": texts, "rec_boxes": np.array(boxes)})

    def _resolve_ocr_method(self, lang, ocr_method):
        method = str(ocr_method or "auto").strip().lower()
        if method not in {"auto", "easyocr", "mangaocr", "paddleocr", "vintern", "vietocr", "vietocr_ft"}:
            method = "auto"
        if method == "auto":
            if "Nhật" in str(lang):
                return "mangaocr"
            if "Trung" in str(lang):
                return "paddleocr"
            if self._paddleocr_available():
                return "paddleocr"
            return "easyocr"
        return method

    def _ensure_paddle_reader(self, lang, detect=False):
        if not self._paddleocr_available():
            raise RuntimeError(
                "PaddleOCR chưa được cài đặt. Chạy: pip install paddleocr paddlepaddle"
            )

        if "Trung" in str(lang):
            if not callable(getattr(_PaddleOCR, "predict", None)):
                raise RuntimeError(
                    "OCR tiếng Trung PP-OCRv5 server cần PaddleOCR 3.x và PaddlePaddle 3.x. "
                    "Bản PaddleOCR 2.x hiện tại không hỗ trợ model này. "
                    "Hãy cài phiên bản 3.x trong môi trường Python dùng chạy app."
                )
            if self.paddle_reader_zh is None:
                self.paddle_reader_zh = self._create_paddle_reader(
                    modern=True,
                    text_detection_model_name="PP-OCRv6_medium_det",
                    text_recognition_model_name="PP-OCRv6_medium_rec",
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_zh

        if "Nhật" in str(lang):
            lang_code = "japan"
        elif "vi" in str(lang).lower():
            lang_code = "vi"
        else:
            lang_code = "en"

        if callable(getattr(_PaddleOCR, "predict", None)):
            cache_key = (lang_code, "v3")
            if cache_key not in self.paddle_reader_full:
                self.paddle_reader_full[cache_key] = self._create_paddle_reader(
                    modern=True,
                    lang=lang_code,
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_full[cache_key]

        if detect:
            if lang_code not in self.paddle_reader_full:
                self.paddle_reader_full[lang_code] = self._create_paddle_reader(
                    modern=False,
                    det=True,
                    rec=True,
                    cls=False,
                    use_angle_cls=False,
                    lang=lang_code,
                    show_log=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_full[lang_code]

        if lang_code == "japan":
            if self.paddle_reader_ja is None:
                self.paddle_reader_ja = self._create_paddle_reader(
                    modern=False,
                    det=False,
                    rec=True,
                    cls=False,
                    use_angle_cls=False,
                    lang="japan",
                    show_log=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_ja

        if lang_code == "vi":
            if self.paddle_reader_vi is None:
                self.paddle_reader_vi = self._create_paddle_reader(
                    modern=False,
                    det=False,
                    rec=True,
                    cls=False,
                    use_angle_cls=False,
                    lang="vi",
                    show_log=False,
                    enable_mkldnn=False,
                )
            return self.paddle_reader_vi

        if self.paddle_reader_vi is None:
            self.paddle_reader_vi = self._create_paddle_reader(
                modern=False,
                det=False,
                rec=True,
                cls=False,
                use_angle_cls=False,
                lang="en",
                show_log=False,
                enable_mkldnn=False,
            )
        return self.paddle_reader_vi

    @staticmethod
    def _ordered_chinese_texts(result, vertical=False):
        texts = result.get("rec_texts", [])
        original = [text for text in texts if isinstance(text, str) and text.strip()]
        if not vertical:
            return original
        geometries = result.get("rec_polys")
        if geometries is None or len(geometries) != len(texts):
            geometries = result.get("rec_boxes")
        if geometries is None or len(geometries) != len(texts):
            return original
        items = []
        for text, geometry in zip(texts, geometries):
            if not isinstance(text, str) or not text.strip():
                continue
            points = np.asarray(geometry, dtype=float)
            if not np.isfinite(points).all():
                return original
            if points.shape == (4,):
                left, top, right, bottom = points.tolist()
            elif points.ndim == 2 and points.shape[1] == 2 and len(points) >= 3:
                left, top = points.min(axis=0).tolist()
                right, bottom = points.max(axis=0).tolist()
            else:
                return original
            if right <= left or bottom <= top:
                return original
            items.append((text, left, top, right, bottom))
        columns = []
        for item in sorted(items, key=lambda item: -(item[1] + item[3]) / 2):
            center = (item[1] + item[3]) / 2
            width = item[3] - item[1]
            matched = None
            for column in columns:
                column_center = float(np.median([(part[1] + part[3]) / 2 for part in column]))
                column_width = float(np.median([part[3] - part[1] for part in column]))
                if abs(center - column_center) <= min(width, column_width) * 0.5:
                    matched = column
                    break
            if matched is None:
                columns.append([item])
            else:
                matched.append(item)
        columns.sort(key=lambda column: -float(np.median([(part[1] + part[3]) / 2 for part in column])))
        return [item[0] for column in columns for item in sorted(column, key=lambda item: (item[2], -item[3]))]

    @staticmethod
    def _split_staggered_columns(columns, char_size):
        """Split right-to-left columns where tops jump between two top-aligned runs."""
        tolerance = char_size * 0.4
        jump = char_size
        for cut in range(2, len(columns) - 1):
            first_tops = [column["top"] for column in columns[:cut]]
            second_tops = [column["top"] for column in columns[cut:]]
            if (
                max(first_tops) - min(first_tops) <= tolerance
                and max(second_tops) - min(second_tops) <= tolerance
                and abs(float(np.median(first_tops)) - float(np.median(second_tops))) > jump
            ):
                return (
                    OcrManager._split_staggered_columns(columns[:cut], char_size)
                    + OcrManager._split_staggered_columns(columns[cut:], char_size)
                )
        return [columns]

    @staticmethod
    def _vertical_chinese_regions(result):
        """Group vertical OCR columns separated by a clear horizontal gap."""
        texts = result.get("rec_texts", [])
        geometries = result.get("rec_polys")
        if geometries is None or len(geometries) != len(texts):
            geometries = result.get("rec_boxes")
        if geometries is None or len(geometries) != len(texts):
            return []

        items = []
        for text, geometry in zip(texts, geometries):
            if not isinstance(text, str) or not text.strip():
                continue
            points = np.asarray(geometry, dtype=float)
            if not np.isfinite(points).all():
                return []
            if points.shape == (4,):
                left, top, right, bottom = points.tolist()
            elif points.ndim == 2 and points.shape[1] == 2 and len(points) >= 3:
                left, top = points.min(axis=0).tolist()
                right, bottom = points.max(axis=0).tolist()
            else:
                return []
            if right <= left or bottom <= top:
                return []
            items.append((text.strip(), left, top, right, bottom))
        if not items:
            return []

        columns = []
        for item in sorted(items, key=lambda part: -(part[1] + part[3]) / 2):
            center = (item[1] + item[3]) / 2
            width = item[3] - item[1]
            matched = None
            for column in columns:
                column_center = float(np.median([(part[1] + part[3]) / 2 for part in column]))
                column_width = float(np.median([part[3] - part[1] for part in column]))
                column_top = min(part[2] for part in column)
                column_bottom = max(part[4] for part in column)
                vertical_gap = max(item[2], column_top) - min(item[4], column_bottom)
                if (
                    abs(center - column_center) <= min(width, column_width) * 0.5
                    and vertical_gap <= max(width, column_width) * 0.75
                ):
                    matched = column
                    break
            if matched is None:
                columns.append([item])
            else:
                matched.append(item)

        column_data = []
        for column in columns:
            ordered = sorted(column, key=lambda part: (part[2], -part[3]))
            column_data.append({
                "items": ordered,
                "left": min(part[1] for part in ordered),
                "top": min(part[2] for part in ordered),
                "right": max(part[3] for part in ordered),
                "bottom": max(part[4] for part in ordered),
            })
        column_data.sort(key=lambda column: -(column["left"] + column["right"]) / 2)

        median_width = float(np.median([
            column["right"] - column["left"] for column in column_data
        ]))
        split_threshold = max(3.0, median_width * 1.25)
        vertical_threshold = max(3.0, median_width * 0.75)
        parent = list(range(len(column_data)))

        def find(index):
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        # Columns are linked only when side by side and vertically touching, so lobes that interleave in x stay apart.
        for first_index, first in enumerate(column_data):
            for second_index in range(first_index + 1, len(column_data)):
                second = column_data[second_index]
                horizontal_gap = max(first["left"], second["left"]) - min(first["right"], second["right"])
                vertical_gap = max(first["top"], second["top"]) - min(first["bottom"], second["bottom"])
                if horizontal_gap <= split_threshold and vertical_gap <= vertical_threshold:
                    parent[find(second_index)] = find(first_index)
        components = {}
        for index, column in enumerate(column_data):
            components.setdefault(find(index), []).append(column)
        groups = sorted(
            components.values(),
            key=lambda group: -max((column["left"] + column["right"]) / 2 for column in group),
        )
        groups = [
            part for group in groups
            for part in OcrManager._split_staggered_columns(group, median_width)
        ]

        regions = []
        for group in groups:
            group_items = [part for column in group for part in column["items"]]
            regions.append({
                "text": " ".join(part[0] for column in group for part in column["items"]),
                "bbox": [
                    min(part[1] for part in group_items),
                    min(part[2] for part in group_items),
                    max(part[3] for part in group_items),
                    max(part[4] for part in group_items),
                ],
            })
        return regions

    @staticmethod
    def _horizontal_text_regions(result):
        """Group horizontal OCR lines into spatially separate text regions."""
        texts = result.get("rec_texts", [])
        geometries = result.get("rec_polys")
        if geometries is None or len(geometries) != len(texts):
            geometries = result.get("rec_boxes")
        if geometries is None or len(geometries) != len(texts):
            return []

        items = []
        for text, geometry in zip(texts, geometries):
            if not isinstance(text, str) or not text.strip():
                continue
            points = np.asarray(geometry, dtype=float)
            if not np.isfinite(points).all():
                return []
            if points.shape == (4,):
                left, top, right, bottom = points.tolist()
            elif points.ndim == 2 and points.shape[1] == 2 and len(points) >= 3:
                left, top = points.min(axis=0).tolist()
                right, bottom = points.max(axis=0).tolist()
            else:
                return []
            if right <= left or bottom <= top:
                return []
            items.append((text.strip(), left, top, right, bottom))
        if not items:
            return []

        median_height = float(np.median([item[4] - item[2] for item in items]))
        neighbor_gap = max(3.0, median_height * 1.5)
        adjacency = [set() for _ in items]
        for first_index, first in enumerate(items):
            for second_index in range(first_index + 1, len(items)):
                second = items[second_index]
                horizontal_overlap = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
                vertical_overlap = max(0.0, min(first[4], second[4]) - max(first[2], second[2]))
                horizontal_gap = max(0.0, max(first[1], second[1]) - min(first[3], second[3]))
                vertical_gap = max(0.0, max(first[2], second[2]) - min(first[4], second[4]))
                min_width = min(first[3] - first[1], second[3] - second[1])
                min_height = min(first[4] - first[2], second[4] - second[2])
                same_line = vertical_overlap >= min_height * 0.4 and horizontal_gap <= neighbor_gap
                stacked_lines = horizontal_overlap >= min_width * 0.2 and vertical_gap <= neighbor_gap
                if same_line or stacked_lines:
                    adjacency[first_index].add(second_index)
                    adjacency[second_index].add(first_index)

        groups = []
        unseen = set(range(len(items)))
        while unseen:
            pending = [unseen.pop()]
            group_indices = []
            while pending:
                index = pending.pop()
                group_indices.append(index)
                neighbors = adjacency[index] & unseen
                unseen.difference_update(neighbors)
                pending.extend(neighbors)
            groups.append([items[index] for index in group_indices])

        groups.sort(key=lambda group: (
            min(item[2] for item in group),
            min(item[1] for item in group),
        ))
        regions = []
        for group in groups:
            ordered = sorted(group, key=lambda item: (item[2], item[1]))
            regions.append({
                "text": " ".join(item[0] for item in ordered),
                "bbox": [
                    min(item[1] for item in group),
                    min(item[2] for item in group),
                    max(item[3] for item in group),
                    max(item[4] for item in group),
                ],
            })
        return regions

    @staticmethod
    def _result_looks_vertical(result):
        geometries = result.get("rec_polys")
        if geometries is None:
            geometries = result.get("rec_boxes")
        dimensions = []
        for geometry in geometries if geometries is not None else []:
            points = np.asarray(geometry, dtype=float)
            if points.shape == (4,):
                left, top, right, bottom = points.tolist()
            elif points.ndim == 2 and points.shape[1] == 2 and len(points) >= 3:
                left, top = points.min(axis=0).tolist()
                right, bottom = points.max(axis=0).tolist()
            else:
                continue
            if right > left and bottom > top:
                dimensions.append((right - left, bottom - top))
        if not dimensions:
            return False
        return sum(height > width * 1.4 for width, height in dimensions) > len(dimensions) / 2

    def _paddle_text_regions(self, roi, lang):
        reader = self._ensure_paddle_reader(lang, detect=True)
        if not callable(getattr(reader, "predict", None)):
            return []
        regions = []
        for page in reader.predict(roi):
            if isinstance(page, dict):
                result = page.get("res", page)
            else:
                result = page.json
                result = result.get("res", result)
            vertical = "dọc" in str(lang).lower() or self._result_looks_vertical(result)
            if vertical:
                regions.extend(self._vertical_chinese_regions(result))
            else:
                regions.extend(self._horizontal_text_regions(result))
        return regions

    def _easyocr_text_regions(self, roi, lang):
        if "Trung" in str(lang):
            if self.reader_zh is None:
                self.reader_zh = easyocr.Reader(["ch_sim", "en"])
            reader = self.reader_zh
        else:
            self.load_ocr_by_lang(lang)
            reader = self.current_reader
        if reader is None:
            return []
        roi_for_ocr, scale = self._resize_for_ocr(roi, max_side=800)
        results = reader.readtext(roi_for_ocr, paragraph=False)
        result = {
            "rec_texts": [item[1] for item in results],
            "rec_polys": [
                [[float(point[0]) / scale, float(point[1]) / scale] for point in item[0]]
                for item in results
            ],
        }
        vertical = "dọc" in str(lang).lower() or self._result_looks_vertical(result)
        if vertical:
            return self._vertical_chinese_regions(result)
        return self._horizontal_text_regions(result)

    def _ocr_text_regions(self, roi, lang, ocr_method):
        method = self._resolve_ocr_method(lang, ocr_method)
        if method == "paddleocr":
            return self._paddle_text_regions(roi, lang)
        if method == "easyocr":
            return self._easyocr_text_regions(roi, lang)
        if method in ("vietocr", "vietocr_ft"):
            return self._vietocr_text_regions(roi, lang, method)
        return []

    def _paddle_ocr_roi(self, roi, lang, detect=False):
        if not self._paddleocr_available():
            if "Trung" in str(lang):
                raise RuntimeError("OCR tiếng Trung PP-OCRv5 server cần cài PaddleOCR 3.x và PaddlePaddle 3.x.")
            return ""

        reader = self._ensure_paddle_reader(lang, detect=detect)
        if callable(getattr(reader, "predict", None)):
            texts = []
            for page in reader.predict(roi):
                if isinstance(page, dict):
                    result = page.get("res", page)
                else:
                    result = page.json
                    result = result.get("res", result)
                if "Trung" in str(lang):
                    texts.extend(self._ordered_chinese_texts(result, vertical="dọc" in str(lang).lower()))
                else:
                    texts.extend(text for text in result.get("rec_texts", []) if isinstance(text, str) and text.strip())
            return " ".join(texts)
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

        if method in ("vietocr", "vietocr_ft"):
            return " ".join(region["text"] for region in self._vietocr_text_regions(roi, lang, method))

        if "Trung" in str(lang):
            if self.reader_zh is None:
                self.reader_zh = easyocr.Reader(["ch_sim", "en"])
            self.current_reader = self.reader_zh
        else:
            self.load_ocr_by_lang(lang)
        reader = self.current_reader
        if reader is None:
            return ""
        roi_for_ocr, _ = self._resize_for_ocr(roi, max_side=800)
        results = reader.readtext(roi_for_ocr, paragraph=False)
        if "Trung" in str(lang) and "dọc" in str(lang).lower():
            ordered = self._ordered_chinese_texts(
                {"rec_texts": [item[1] for item in results], "rec_polys": [item[0] for item in results]},
                vertical=True,
            )
            return " ".join(ordered)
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
            detections.append({
                "bbox": [x1, y1, x2, y2],
                "polygons": polygons,
                "vertical": bool(getattr(blk, "vertical", False)),
                "font_size": float(getattr(blk, "font_size", 0) or 0),
            })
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

    @staticmethod
    def _dominant_color(pixels):
        """Most common flat color of BGR pixels, so scattered text strokes do not pull the average."""
        gray = (pixels[:, 0].astype(np.float32) * 0.114 + pixels[:, 1] * 0.587 + pixels[:, 2] * 0.299)
        histogram = np.bincount(gray.astype(np.int32).clip(0, 255), minlength=256).astype(np.float32)
        smooth = np.convolve(histogram, np.ones(9, np.float32), mode="same")
        peak = int(np.argmax(smooth))
        near = pixels[np.abs(gray - peak) <= 12]
        return np.median(near if near.size else pixels, axis=0)

    def _estimate_manual_fill_color(self, img_cv, polygon):
        """Fill color for a hand-drawn selection or a detected text outline.

        The mask must look like what surrounds the text, so the ring just outside the selection comes first.
        Screentone and hatching are averaged over the ring only (never the ink inside), which gives their mean
        tone instead of white paper or black dots. If the ring is not one flat tone, a selection that covers a
        whole bubble has a flat interior, which is then used; otherwise the ring's average tone is.
        """
        if not polygon or len(polygon) < 3:
            return "#FFFFFF"
        h, w = img_cv.shape[:2]
        pts = np.array([[int(p[0]), int(p[1])] for p in polygon], dtype=np.int32).reshape((-1, 1, 2))
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(mask, [pts], 255)
        ys, xs = np.where(mask > 0)
        if len(xs) == 0:
            return "#FFFFFF"
        span = min(int(xs.max()) - int(xs.min()) + 1, int(ys.max()) - int(ys.min()) + 1)
        ring_width = int(min(25, max(5, span * 0.2)))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ring_width + 1, 2 * ring_width + 1))
        ring = (cv2.dilate(mask, kernel) > 0) & (mask == 0)

        gray = lambda values: values[..., 0] * 0.114 + values[..., 1] * 0.587 + values[..., 2] * 0.299
        ring_tone = self._ring_tone(img_cv, ring, span)
        if ring_tone is not None and ring_tone[1]:
            color = ring_tone[0]
        else:
            interior = img_cv[mask > 0].reshape(-1, 3)
            interior_color = self._dominant_color(interior)
            if float(np.mean(np.abs(gray(interior) - gray(interior_color)) <= 16.0)) >= 0.5:
                color = interior_color
            elif ring_tone is not None:
                color = ring_tone[2]
            else:
                color = interior_color
        b, g, r = color
        return f"#{int(r):02X}{int(g):02X}{int(b):02X}"

    def _ring_tone(self, img_cv, ring, span, min_flat=0.55, tolerance=24.0):
        """(dominant tone, is it flat, median tone) of the ring averaged with itself; None for a tiny ring."""
        ys, xs = np.where(ring)
        if len(xs) < 16:
            return None
        y1, y2, x1, x2 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        weight = ring[y1:y2, x1:x2].astype(np.float32)
        crop = img_cv[y1:y2, x1:x2].astype(np.float32)
        size = int(min(21, max(9, span * 0.1))) | 1
        averaged = cv2.blur(crop * weight[..., None], (size, size)) / np.maximum(cv2.blur(weight, (size, size)), 1e-6)[..., None]
        pixels = averaged[ring[y1:y2, x1:x2]].reshape(-1, 3)
        dominant = self._dominant_color(pixels)
        gray = lambda values: values[..., 0] * 0.114 + values[..., 1] * 0.587 + values[..., 2] * 0.299
        flat = float(np.mean(np.abs(gray(pixels) - gray(dominant)) <= tolerance)) >= min_flat
        return dominant, flat, np.median(pixels, axis=0)

    @staticmethod
    def _rect_overlap_ratio(first, second):
        """Intersection area divided by the smaller rectangle's area."""
        left, top = max(first.left(), second.left()), max(first.top(), second.top())
        right, bottom = min(first.right(), second.right()), min(first.bottom(), second.bottom())
        if right <= left or bottom <= top:
            return 0.0
        smaller = min(first.width() * first.height(), second.width() * second.height())
        return (right - left) * (bottom - top) / smaller if smaller > 0 else 0.0

    @classmethod
    def _mask_rank(cls, text_rect, block):
        """Lower ranks are better: tightest mask that still covers the text, else most coverage."""
        if not block.mask_rects:
            return (2, 0.0, 0.0)
        x, y, width, height = block.mask_rects[0]
        mask_rect = QRectF(x, y, width, height)
        covered = cls._rect_overlap_ratio(text_rect, mask_rect) * min(
            1.0, mask_rect.width() * mask_rect.height() / max(1.0, text_rect.width() * text_rect.height()),
        )
        area = mask_rect.width() * mask_rect.height()
        if covered >= 0.95:
            return (0, area, 0.0)
        return (1, -covered, area)

    @classmethod
    def _dedupe_overlapping_blocks(cls, blocks, threshold=0.6):
        """Merge blocks that re-read the same text, keeping the fullest text and best-fitting mask."""
        by_area = sorted(
            range(len(blocks)), key=lambda index: -blocks[index].rect.width() * blocks[index].rect.height(),
        )
        groups = []
        for index in by_area:
            block = blocks[index]
            for group in groups:
                if cls._rect_overlap_ratio(group["keeper"].rect, block.rect) >= threshold:
                    group["members"].append(block)
                    break
            else:
                groups.append({"keeper": block, "members": [block], "index": index})

        merged = []
        for group in sorted(groups, key=lambda item: item["index"]):
            keeper = group["keeper"]
            best = min(group["members"], key=lambda member: cls._mask_rank(keeper.rect, member))
            if best is not keeper:
                keeper.mask_rects = [list(rect) for rect in best.mask_rects]
                keeper.mask_polygons = [[list(point) for point in polygon] for polygon in best.mask_polygons]
                keeper.mask_fill_color = best.mask_fill_color
            merged.append(keeper)
        return merged

    def _detect_bubbles(self, img_cv, detect_method="yolo"):
        detect_mode = str(detect_method or "auto").strip().lower()
        if detect_mode == "auto":
            detect_mode = "yolo"
        if detect_mode not in {"yolo", "comic", "hybrid", "none"}:
            detect_mode = "yolo"
        if detect_mode == "none":
            return []

        detections = []
        if detect_mode == "comic":
            resized_img_cv, resize_scale = self._resize_for_detection(img_cv, max_side=1600)
            detections = self._detect_with_comic_text_detector(resized_img_cv)
            for detection in detections:
                detection["bbox"] = [int(coord / resize_scale) for coord in detection["bbox"]]
                detection["polygons"] = [
                    [[float(x / resize_scale), float(y / resize_scale)] for x, y in polygon]
                    for polygon in detection.get("polygons", [])
                ]
            return detections
        return self._detect_yolo_bubbles(img_cv)

    def _detect_yolo_bubbles(self, img_cv):
        detections = []
        if self.bubble_detector is None:
            self.load_bubble_detector()
        if self.bubble_detector is None:
            raise RuntimeError("YOLO bubble detector chưa được nạp")

        resized_img_cv, resize_scale = self._resize_for_detection(img_cv, max_side=1600)
        results = self.bubble_detector.predict(resized_img_cv, conf=0.3, retina_masks=True)
        if not results or results[0].boxes is None:
            return detections
        result0 = results[0]
        boxes_xyxy = result0.boxes.xyxy.cpu().numpy()
        poly_list = []
        if getattr(result0, "masks", None) is not None and getattr(result0.masks, "xy", None) is not None:
            poly_list = result0.masks.xy
        for index, box in enumerate(boxes_xyxy):
            x1, y1, x2, y2 = [int(v) for v in box]
            x1, y1, x2, y2 = [max(0, int(x / resize_scale)) for x in (x1, y1, x2, y2)]
            polygons = []
            if index < len(poly_list):
                polygon = [
                    [float(point[0] / resize_scale), float(point[1] / resize_scale)]
                    for point in poly_list[index]
                    if len(point) >= 2
                ]
                if len(polygon) >= 3:
                    polygons.append(self._refine_bubble_polygon(img_cv, polygon))
            detections.append({"bbox": [x1, y1, x2, y2], "polygons": polygons})
        return self._merge_overlapping_bubbles(detections)

    @staticmethod
    def _merge_overlapping_bubbles(detections, threshold=0.5):
        """YOLO may return a bubble plus its halves; fuse detections overlapping by `threshold` of the smaller one."""
        count = len(detections)
        if count < 2:
            return detections

        def shapes(detection):
            if detection.get("polygons"):
                return detection["polygons"]
            x1, y1, x2, y2 = detection["bbox"]
            return [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]

        def raster(items, left, top, width, height):
            canvas = np.zeros((height, width), dtype=np.uint8)
            for shape in items:
                points = np.round(np.asarray(shape, dtype=np.float64) - [left, top]).astype(np.int32)
                cv2.fillPoly(canvas, [points.reshape(-1, 1, 2)], 1)
            return canvas

        parent = list(range(count))

        def find(index):
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        for i in range(count):
            for j in range(i + 1, count):
                ax1, ay1, ax2, ay2 = detections[i]["bbox"]
                bx1, by1, bx2, by2 = detections[j]["bbox"]
                left, top = max(ax1, bx1), max(ay1, by1)
                right, bottom = min(ax2, bx2), min(ay2, by2)
                if right <= left or bottom <= top:
                    continue
                left, top = min(ax1, bx1), min(ay1, by1)
                width, height = max(ax2, bx2) - left + 1, max(ay2, by2) - top + 1
                mask_a = raster(shapes(detections[i]), left, top, width, height)
                mask_b = raster(shapes(detections[j]), left, top, width, height)
                smaller = max(1, min(int(mask_a.sum()), int(mask_b.sum())))
                if int((mask_a & mask_b).sum()) / smaller >= threshold:
                    parent[find(j)] = find(i)

        clusters = {}
        for index in range(count):
            clusters.setdefault(find(index), []).append(index)

        merged = []
        for members in clusters.values():
            if len(members) == 1:
                merged.append(detections[members[0]])
                continue
            boxes = [detections[index]["bbox"] for index in members]
            x1, y1 = min(box[0] for box in boxes), min(box[1] for box in boxes)
            x2, y2 = max(box[2] for box in boxes), max(box[3] for box in boxes)
            items = [shape for index in members for shape in shapes(detections[index])]
            canvas = raster(items, x1, y1, x2 - x1 + 1, y2 - y1 + 1)
            contours, _ = cv2.findContours(canvas, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            polygons = []
            if contours:
                largest = max(contours, key=cv2.contourArea).reshape(-1, 2)
                if len(largest) >= 3:
                    polygons.append([[float(px + x1), float(py + y1)] for px, py in largest])
            merged.append({"bbox": [x1, y1, x2, y2], "polygons": polygons})
        return merged

    def detect_masks_for_blocks(self, image_path, blocks, detect_method="yolo"):
        """Detect bubbles on a page and attach masks to existing boxes without running OCR."""
        if not blocks:
            return {"matched": 0, "unmatched": 0, "detections": 0}
        img_cv = load_cv_image(image_path)
        used_detector = str(detect_method or "yolo").strip().lower()
        detections = self._detect_bubbles(img_cv, used_detector)
        if (
            not detections
            and used_detector in {"yolo", "auto", "hybrid"}
            and os.path.isfile(self.comic_detector_model_path())
        ):
            detections = self._detect_bubbles(img_cv, "comic")
            if detections:
                used_detector = "comic"
        img_h, img_w = img_cv.shape[:2]
        matched = 0
        hull_cache = {}
        for block in blocks:
            block.mask_rects = []
            block.mask_polygons = []
            candidates = []
            center = block.rect.center()
            text_area = max(1.0, block.rect.width() * block.rect.height())
            for index, detection in enumerate(detections):
                x1, y1, x2, y2 = detection["bbox"]
                bubble_rect = QRectF(x1, y1, x2 - x1, y2 - y1)
                overlap = self._rect_overlap_ratio(block.rect, bubble_rect)
                center_inside = bubble_rect.contains(center)
                polygons = detection.get("polygons", [])
                if polygons:
                    center_inside = any(
                        cv2.pointPolygonTest(
                            np.asarray(polygon, dtype=np.float32),
                            (float(center.x()), float(center.y())),
                            False,
                        ) >= 0
                        for polygon in polygons
                    )
                intersection = QRectF(block.rect).intersected(bubble_rect)
                text_coverage = intersection.width() * intersection.height() / text_area
                if center_inside or text_coverage >= 0.3:
                    candidates.append((2.0 + text_coverage if center_inside else text_coverage, index, detection))
            if not candidates:
                if used_detector == "hybrid" and self._attach_text_hull(img_cv, block, hull_cache):
                    matched += 1
                continue

            _, _, detection = max(candidates, key=lambda item: (item[0], -item[1]))
            x1, y1, x2, y2 = detection["bbox"]
            polygons = detection.get("polygons", [])
            if polygons:
                block.mask_polygons = [
                    [[float(point[0]), float(point[1])] for point in polygon]
                    for polygon in polygons
                ]
                points = [point for polygon in polygons for point in polygon]
                mx1, my1 = min(p[0] for p in points), min(p[1] for p in points)
                mx2, my2 = max(p[0] for p in points), max(p[1] for p in points)
                block.mask_rects = [[mx1, my1, max(1.0, mx2 - mx1), max(1.0, my2 - my1)]]
                color_polygon = polygons[0]
            else:
                bx1, by1 = max(0, x1), max(0, y1)
                bx2, by2 = min(img_w, x2), min(img_h, y2)
                block.mask_rects = [[bx1, by1, max(1, bx2 - bx1), max(1, by2 - by1)]]
                color_polygon = [[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]]
            block.mask_fill_color = (
                self._estimate_manual_fill_color if used_detector == "comic" else self._estimate_mask_fill_color
            )(img_cv, color_polygon)
            matched += 1
        return {
            "matched": matched,
            "unmatched": len(blocks) - matched,
            "detections": len(detections),
            "detector": used_detector,
        }

    def run_image_ocr(self, image_path, lang, ocr_method="auto", detect_method="yolo"):
        """Run OCR with selectable bubble detection and OCR method."""
        img_cv = load_cv_image(image_path)
        blocks = []

        detect_mode = str(detect_method or "yolo").strip().lower()
        if detect_mode not in {"yolo", "comic", "hybrid", "none"}:
            detect_mode = "yolo"

        if detect_mode == "none":
            full_text = self._ocr_text_from_roi(img_cv, lang, ocr_method, full_page=True)
            if full_text.strip():
                h, w = img_cv.shape[:2]
                block = TextBlock(QRectF(0, 0, w, h), full_text)
                block.mask_rects = [[0, 0, w, h]]
                blocks.append(block)
            return blocks

        if detect_mode in ("hybrid", "comic"):
            return self._run_grouped_ocr(img_cv, lang, ocr_method, use_bubbles=detect_mode == "hybrid")
        return self._run_bubble_ocr(img_cv, self._detect_bubbles(img_cv, detect_mode), lang, ocr_method)

    def _run_bubble_ocr(self, img_cv, detections, lang, ocr_method):
        """One block per bubble, or per paragraph of the OCR lines inside it; the bubble polygon is the mask."""
        blocks = []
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
            text_regions = self._ocr_text_regions(roi, lang, ocr_method)
            if not text_regions:
                text_value = self._ocr_text_from_roi(roi, lang, ocr_method)
                if text_value.strip():
                    text_regions = [{"text": text_value, "bbox": [0, 0, x2 - x1, y2 - y1]}]

            for text_region in text_regions:
                text_value = str(text_region.get("text", "")).strip()
                bounds = text_region.get("bbox", [0, 0, x2 - x1, y2 - y1])
                if not text_value or len(bounds) != 4:
                    continue
                tx1, ty1, tx2, ty2 = [float(value) for value in bounds]
                block = TextBlock(QRectF(
                    x1 + tx1,
                    y1 + ty1,
                    max(1.0, tx2 - tx1),
                    max(1.0, ty2 - ty1),
                ), text_value)
                polygons = det.get("polygons", [])
                if polygons:
                    block.mask_polygons = [
                        [[float(px), float(py)] for px, py in polygon]
                        for polygon in polygons
                    ]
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
        return self._dedupe_overlapping_blocks(blocks)

    def _comic_lines(self, img_cv):
        """Text-line quads (full-image coordinates) found by the Comic Text Detector."""
        resized, scale = self._resize_for_detection(img_cv, max_side=1600)
        lines = []
        for detection in self._detect_with_comic_text_detector(resized):
            polygons = detection.get("polygons") or []
            if not polygons:
                x1, y1, x2, y2 = detection["bbox"]
                polygons = [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]
            lines.extend([[x / scale, y / scale] for x, y in polygon] for polygon in polygons)
        return lines

    def _build_text_groups(self, img_cv, lines):
        """Paragraphs of free text lines, each with its outline mask, fill colour and orientation."""
        height, width = img_cv.shape[:2]
        groups = []
        for group in text_grouping.group_lines(lines):
            quads = [lines[index] for index in group.indices]
            points = np.concatenate([np.asarray(quad, np.float64).reshape(-1, 2) for quad in quads])
            font = max(group.font_size, 1.0)
            polygon = text_grouping.outline(
                quads, (width, height), close=int(round(0.6 * font)), grow=int(round(0.3 * font)),
            )
            groups.append({
                "bbox": [float(points[:, 0].min()), float(points[:, 1].min()), float(points[:, 0].max()), float(points[:, 1].max())],
                "lines": quads,
                "polygon": polygon,
                "color": self._estimate_manual_fill_color(img_cv, polygon),
                "vertical": group.vertical,
                "font": font,
            })
        return groups

    def _ocr_group(self, img_cv, group, lang, ocr_method):
        """Read one paragraph: crop it and paint everything outside its lines with the fill colour."""
        height, width = img_cv.shape[:2]
        pad = int(round(0.3 * group["font"])) + 2
        x1, y1 = max(0, int(group["bbox"][0]) - pad), max(0, int(group["bbox"][1]) - pad)
        x2, y2 = min(width, int(group["bbox"][2]) + pad + 1), min(height, int(group["bbox"][3]) + pad + 1)
        if x2 <= x1 or y2 <= y1:
            return ""
        roi = img_cv[y1:y2, x1:x2].copy()
        keep = np.zeros(roi.shape[:2], dtype=np.uint8)
        for quad in group["lines"]:
            cv2.fillPoly(keep, [np.round(np.asarray(quad, np.float32) - [x1, y1]).astype(np.int32)], 255)
        keep = text_grouping.dilate_mask(keep, max(1, int(round(0.25 * group["font"]))))
        color = group["color"]
        roi[keep == 0] = (int(color[5:7], 16), int(color[3:5], 16), int(color[1:3], 16))
        return self._ocr_text_from_roi(roi, lang, ocr_method)

    def _blocks_from_groups(self, img_cv, groups, lang, ocr_method):
        height, width = img_cv.shape[:2]
        blocks = []
        for group in groups:
            text = str(self._ocr_group(img_cv, group, lang, ocr_method)).strip()
            if not text:
                continue
            pad = 0.1 * group["font"]
            x1, y1 = max(0.0, group["bbox"][0] - pad), max(0.0, group["bbox"][1] - pad)
            x2, y2 = min(float(width), group["bbox"][2] + pad), min(float(height), group["bbox"][3] + pad)
            block = TextBlock(QRectF(x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1)), text)
            block.mask_polygons = [[[float(x), float(y)] for x, y in group["polygon"]]]
            xs = [point[0] for point in group["polygon"]]
            ys = [point[1] for point in group["polygon"]]
            bx1, by1 = int(max(0, min(xs))), int(max(0, min(ys)))
            block.mask_rects = [[bx1, by1, max(1, int(max(xs)) - bx1), max(1, int(max(ys)) - by1)]]
            block.mask_fill_color = group["color"]
            if group["vertical"]:
                block.set_vertical_text(0, True)
            blocks.append(block)
        return blocks

    def _run_grouped_ocr(self, img_cv, lang, ocr_method, use_bubbles):
        """YOLO bubbles exactly as in YOLO mode, plus grouped Comic lines for text that no bubble holds."""
        bubbles, bubble_error = [], None
        if use_bubbles:
            try:
                bubbles = self._detect_yolo_bubbles(img_cv)
            except Exception as exc:
                bubble_error = exc
        lines, line_error = [], None
        try:
            lines = self._comic_lines(img_cv)
        except Exception as exc:
            line_error = exc
        if not bubbles and not lines:
            if line_error is not None:
                raise line_error
            if bubble_error is not None:
                raise bubble_error
            return []
        blocks = self._run_bubble_ocr(img_cv, bubbles, lang, ocr_method) if bubbles else []
        bubble_polygons = []
        for bubble in bubbles:
            x1, y1, x2, y2 = bubble["bbox"]
            bubble_polygons.append(
                bubble["polygons"][0] if bubble.get("polygons") else [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
            )
        holders = text_grouping.assign_to_bubbles(lines, bubble_polygons)
        free = [line for line, holder in zip(lines, holders) if holder < 0]
        if free:
            blocks += self._blocks_from_groups(img_cv, self._build_text_groups(img_cv, free), lang, ocr_method)
        return blocks

    def _attach_text_hull(self, img_cv, block, cache):
        """Mask for a text box outside every bubble: an outline around the Comic lines it covers."""
        if "lines" not in cache:
            try:
                cache["lines"] = self._comic_lines(img_cv)
            except Exception:
                cache["lines"] = []
        area = block.rect.adjusted(-2, -2, 2, 2)
        inside = []
        for line in cache["lines"]:
            points = np.asarray(line, np.float64).reshape(-1, 2)
            center_x, center_y = points.mean(axis=0)
            if area.left() <= center_x <= area.right() and area.top() <= center_y <= area.bottom():
                inside.append(line)
        if not inside:
            return False
        height, width = img_cv.shape[:2]
        font = max(1.0, text_grouping.font_size(inside))
        hull = text_grouping.outline(
            inside, (width, height), close=int(round(0.6 * font)), grow=int(round(0.3 * font)),
        )
        xs, ys = [point[0] for point in hull], [point[1] for point in hull]
        block.mask_polygons = [hull]
        block.mask_rects = [[min(xs), min(ys), max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys))]]
        block.mask_fill_color = self._estimate_manual_fill_color(img_cv, hull)
        return True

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
                color_polygon = normalized_polygon
            else:
                color_polygon = [
                    [x, y], [x + w, y], [x + w, y + h], [x, y + h],
                ]
            block.mask_fill_color = self._estimate_manual_fill_color(img_cv, color_polygon)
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
