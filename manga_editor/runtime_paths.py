import os
if os.environ.get("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "").lower() != "python":
    os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"
import sys
from pathlib import Path


def _setup_cuda_dependencies() -> bool:
    """Setup CUDA và PyTorch nếu cần thiết"""
    try:
        from manga_editor.cuda_setup import setup_cuda_on_startup
        return setup_cuda_on_startup()
    except Exception as e:
        print(f"⚠️  Cảnh báo: CUDA setup không thành công: {e}")
        return False


def _project_root() -> Path:
    # The portable release keeps models/fonts in a per-user folder that survives app updates.
    override = os.environ.get("MANGA_EDITOR_HOME")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            base = Path(local_appdata)
        else:
            base = Path.home() / "AppData" / "Local"
        return base / "MangaEditor"
    return Path(__file__).resolve().parent.parent


def runtime_layout() -> dict:
    root = _project_root()
    resources = root / "resources"
    models = resources / "models"
    cache = resources / "cache"
    fonts = resources / "fonts"

    hf_root = models / "huggingface"
    return {
        "project_root": str(root),
        "resources_dir": str(resources),
        "fonts_dir": str(fonts),
        "models_dir": str(models),
        "easyocr_models_dir": str(models / "easyocr"),
        "bubble_models_dir": str(models / "bubble"),
        "hf_models_dir": str(hf_root),
        "hf_hub_cache": str(hf_root / "hub"),
        "transformers_cache": str(hf_root / "transformers"),
        "cache_dir": str(cache),
        "torch_cache": str(cache / "torch"),
    }


def ensure_runtime_directories() -> dict:
    layout = runtime_layout()
    for key, path in layout.items():
        if key.endswith("_dir") or key.endswith("_cache"):
            os.makedirs(path, exist_ok=True)
    return layout


def configure_runtime_environment() -> tuple:
    # Setup CUDA dependencies trước khi import torch/easyocr
    ok = _setup_cuda_dependencies()
    
    layout = ensure_runtime_directories()

    # Keep model/data caches inside project so setup is portable across machines.
    os.environ["EASYOCR_MODULE_PATH"] = layout["easyocr_models_dir"]
    os.environ["HF_HOME"] = layout["hf_models_dir"]
    os.environ["HUGGINGFACE_HUB_CACHE"] = layout["hf_hub_cache"]
    os.environ["TRANSFORMERS_CACHE"] = layout["transformers_cache"]
    os.environ["TORCH_HOME"] = layout["torch_cache"]

    return layout, ok
