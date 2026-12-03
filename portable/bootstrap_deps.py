"""First-run dependency installer of the portable release; runs inside the embedded Python."""
import importlib.util
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def pip_install(*args):
    command = [sys.executable, "-m", "pip", "install", "--no-warn-script-location", *args]
    print("$", " ".join(command), flush=True)
    subprocess.check_call(command)


def gpu_compute_capability():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=20,
        )
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip().splitlines()[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def torch_index():
    capability = gpu_compute_capability()
    if capability is None:
        return "cpu"
    return "cu128" if capability >= 12.0 else "cu121"  # RTX 50 series (Blackwell) needs CUDA 12.8 builds


def main():
    if "--skip-torch" not in sys.argv and importlib.util.find_spec("torch") is None:
        index = torch_index()
        print(f"Installing PyTorch ({index})...", flush=True)
        pip_install("torch", "torchvision", "--index-url", f"https://download.pytorch.org/whl/{index}")
    # torch is installed first so that this step keeps it instead of pulling the CPU-only build.
    pip_install("-r", str(APP_DIR / "requirements.txt"))


if __name__ == "__main__":
    main()
