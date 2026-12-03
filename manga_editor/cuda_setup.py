"""
CUDA Dependency Manager - Tự động detect CUDA version và cài đặt PyTorch tương thích.
Hỗ trợ RTX 5060 Ti và các GPU Nvidia khác.
"""

import subprocess
import sys
import os
import re
from pathlib import Path
from typing import Optional, Tuple


class CudaSetupManager:
    """Quản lý setup CUDA và PyTorch"""
    
    # Mapping GPU models -> CUDA capability version
    GPU_CUDA_MAPPING = {
        "RTX 5060": "12.1",      # Ada architecture, CUDA 12.1+
        "RTX 5070": "12.1",
        "RTX 5080": "12.1",
        "RTX 5090": "12.1",
        "RTX 4090": "11.8",
        "RTX 4080": "11.8",
        "RTX 4070": "11.8",
        "RTX 4060": "11.8",
        "RTX 3090": "11.0",
        "RTX 3080": "11.0",
        "RTX 3070": "11.0",
        "RTX 3060": "11.0",
        "A100": "11.0",
        "A6000": "11.0",
    }
    
    PYTORCH_VERSIONS = {
        "12.1": "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121",
        "12.0": "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu120",
        "11.8": "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118",
        "11.7": "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu117",
        "11.0": "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu110",
        "cpu": "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu",
    }

    @staticmethod
    def detect_cuda_version() -> Optional[str]:
        """Detect CUDA version bằng nvidia-smi"""
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=10
            )
            if result.returncode == 0:
                # Extract compute capability (e.g., "8.6" for RTX 3090)
                compute_cap = result.stdout.strip().split('\n')[0]
                if compute_cap:
                    # Convert compute capability to CUDA version
                    cuda_version = CudaSetupManager._compute_cap_to_cuda_version(compute_cap)
                    return cuda_version
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return None

    @staticmethod
    def detect_gpu_model() -> Optional[str]:
        """Detect model GPU"""
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=10
            )
            if result.returncode == 0:
                gpu_name = result.stdout.strip().split('\n')[0]
                return gpu_name
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return None

    @staticmethod
    def _compute_cap_to_cuda_version(compute_cap: str) -> str:
        """Chuyển compute capability thành CUDA version"""
        try:
            major, minor = map(float, compute_cap.split('.'))
            # Compute Capability -> CUDA Version mapping
            if major >= 9.0:  # Ada (RTX 50xx)
                return "12.1"
            elif major >= 8.9:  # Hopper
                return "12.0"
            elif major >= 8.0:  # Ampere (RTX 30xx, RTX 40xx)
                return "11.8"
            elif major >= 7.0:  # Volta, Turing
                return "11.0"
            else:  # Older architectures
                return "11.0"
        except:
            return "11.0"  # Default fallback

    @staticmethod
    def get_current_torch_cuda_version() -> Optional[str]:
        """Lấy CUDA version của PyTorch hiện tại"""
        try:
            import torch
            return torch.version.cuda
        except:
            return None

    @staticmethod
    def install_pytorch(cuda_version: str, upgrade: bool = False) -> bool:
        """
        Cài đặt PyTorch version tương thích với CUDA version
        
        Args:
            cuda_version: CUDA version (e.g., "12.1", "11.8", "cpu")
            upgrade: Nếu True, sẽ upgrade PyTorch hiện tại
            
        Returns:
            True nếu cài đặt thành công, False nếu thất bại
        """
        try:
            if cuda_version not in CudaSetupManager.PYTORCH_VERSIONS:
                print(f"⚠️  CUDA version {cuda_version} không được hỗ trợ, fallback to CUDA 11.8")
                cuda_version = "11.8"
            
            pip_packages = CudaSetupManager.PYTORCH_VERSIONS[cuda_version]
            
            upgrade_flag = "-U" if upgrade else ""
            cmd = [sys.executable, "-m", "pip", "install"] + (
                ["-U"] if upgrade else []
            ) + pip_packages.split()
            
            print(f"📦 Đang cài đặt PyTorch cho CUDA {cuda_version}...")
            print(f"   Lệnh: {' '.join(cmd)}")
            
            result = subprocess.run(cmd, timeout=600)
            return result.returncode == 0
            
        except Exception as e:
            print(f"❌ Lỗi khi cài đặt PyTorch: {e}")
            return False

    @staticmethod
    def verify_pytorch_installation() -> Tuple[bool, str]:
        """
        Kiểm tra PyTorch có hoạt động không
        
        Returns:
            (success, message)
        """
        try:
            import torch
            has_cuda = torch.cuda.is_available()
            cuda_version = torch.version.cuda or "N/A"
            device_name = torch.cuda.get_device_name(0) if has_cuda else "CPU"
            
            message = f"PyTorch: {torch.__version__}, CUDA: {cuda_version}, Device: {device_name}"
            return True, message
            
        except Exception as e:
            return False, f"Lỗi khi kiểm tra PyTorch: {e}"

    @staticmethod
    def validate_pytorch_compatibility() -> Tuple[bool, str]:
        """
        Validate that PyTorch is installed and compatible with the detected CUDA GPU.
        """
        try:
            import torch
        except ImportError:
            return False, "PyTorch chưa được cài đặt."

        detected_cuda = CudaSetupManager.detect_cuda_version()
        current_cuda = CudaSetupManager.get_current_torch_cuda_version()
        if detected_cuda and current_cuda and detected_cuda != current_cuda:
            return False, (
                f"PyTorch CUDA mismatch: GPU yêu cầu CUDA {detected_cuda}, "
                f"nhưng PyTorch hiện tại dùng CUDA {current_cuda}."
            )

        return True, "PyTorch đã được cài đặt và tương thích."

    @staticmethod
    def run_setup_wizard() -> bool:
        """
        Chạy setup wizard cho CUDA/PyTorch
        
        Returns:
            True nếu setup thành công
        """
        print("\n" + "="*60)
        print("🔧 CUDA/PyTorch Setup Wizard")
        print("="*60)
        
        # Kiểm tra GPU
        gpu_model = CudaSetupManager.detect_gpu_model()
        print(f"\n📊 GPU Detected: {gpu_model or 'None (CPU Mode)'}")
        
        if not gpu_model:
            print("⚠️  Không phát hiện GPU Nvidia. Sẽ sử dụng CPU mode.")
            if not CudaSetupManager.install_pytorch("cpu"):
                print("❌ Cài đặt PyTorch CPU thất bại!")
                return False
        else:
            # Detect CUDA version
            cuda_version = CudaSetupManager.detect_cuda_version()
            print(f"🔵 Detected CUDA Version: {cuda_version or 'Unknown'}")
            
            # Kiểm tra PyTorch hiện tại
            current_cuda = CudaSetupManager.get_current_torch_cuda_version()
            print(f"🔹 Current PyTorch CUDA: {current_cuda or 'Not installed'}")
            
            # Cần upgrade?
            if current_cuda is None or cuda_version != current_cuda:
                print(f"\n⚡ Upgrade PyTorch từ CUDA {current_cuda} → {cuda_version}...")
                if not CudaSetupManager.install_pytorch(cuda_version, upgrade=True):
                    print("❌ Upgrade PyTorch thất bại!")
                    return False
            else:
                print("✅ PyTorch đã tương thích!")
        
        # Verify installation
        success, message = CudaSetupManager.verify_pytorch_installation()
        print(f"\n{'✅' if success else '❌'} {message}")
        
        print("="*60 + "\n")
        return success


def setup_cuda_on_startup() -> bool:
    """
    Chạy CUDA setup khi ứng dụng khởi động.
    Chỉ chạy nếu:
    - PyTorch chưa được cài đặt
    - CUDA version không tương thích
    
    Returns:
        True nếu everything is OK
    """
    frozen = getattr(sys, 'frozen', False)
    if os.environ.get("MANGA_SKIP_CUDA_SETUP"):
        # The portable release installs the right PyTorch build itself; never swap it at startup.
        import importlib.util
        return importlib.util.find_spec("torch") is not None
    try:
        import torch
        # PyTorch đã được cài đặt
        if torch.cuda.is_available():
            print(f"✅ PyTorch with CUDA is ready: {torch.version.cuda}")
            return True
        else:
            print("⚠️  PyTorch CPU mode detected, checking for GPU...")
    except ImportError:
        if frozen:
            print("❌ PyTorch không được cài đặt trong bản đóng gói. Vui lòng chạy setup bên ngoài.")
            return False
        print("⚠️  PyTorch not installed, running setup...")
        return CudaSetupManager.run_setup_wizard()
    
    # Kiểm tra CUDA version compatibility
    detected_cuda = CudaSetupManager.detect_cuda_version()
    current_cuda = CudaSetupManager.get_current_torch_cuda_version()
    
    if detected_cuda and current_cuda != detected_cuda:
        if frozen:
            print(
                "❌ Phiên bản CUDA/PyTorch không tương thích trong ứng dụng đóng gói. "
                "Vui lòng chạy setup bên ngoài để cài đúng PyTorch cho GPU của bạn."
            )
            return False
        print(f"⚠️  CUDA version mismatch: GPU={detected_cuda}, PyTorch={current_cuda}")
        print("   Upgrading PyTorch to match GPU...")
        return CudaSetupManager.install_pytorch(detected_cuda, upgrade=True)
    
    return True
