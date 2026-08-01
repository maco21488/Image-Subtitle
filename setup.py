#!/usr/bin/env python
"""
Setup script - Chạy lần đầu tiên để setup toàn bộ dependencies
Tự động detect GPU/CUDA và cài đặt PyTorch phù hợp
"""

import subprocess
import sys
import os

# Ensure local package imports work when setup.py is executed from the dist folder
SCRIPT_DIR = os.path.abspath(os.path.dirname(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)


def run_command(cmd, description=""):
    """Chạy command và report kết quả"""
    print(f"\n📌 {description}")
    print(f"   $ {' '.join(cmd)}\n")
    result = subprocess.run(cmd)
    if result.returncode != 0:
        print(f"❌ {description} thất bại!")
        return False
    print(f"✅ {description} thành công!")
    return True


def main():
    print("\n" + "="*70)
    print("🚀 MANGA EDITOR - SETUP SCRIPT")
    print("="*70)
    print("\nScript này sẽ setup toàn bộ dependencies cho ứng dụng.")
    print("Thời gian cài đặt: ~10-15 phút (tùy vào tốc độ internet)\n")
    
    # Step 1: Update pip
    if not run_command(
        [sys.executable, "-m", "pip", "install", "--upgrade", "pip"],
        "Step 1: Upgrade pip"
    ):
        return False
    
    # Step 2: Install base dependencies
    if not run_command(
        [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
        "Step 2: Cài đặt base dependencies"
    ):
        return False
    
    # Step 3: Run CUDA setup wizard
    print("\n" + "="*70)
    print("Step 3: CUDA/PyTorch Setup")
    print("="*70)
    
    try:
        from manga_editor.cuda_setup import CudaSetupManager
        success = CudaSetupManager.run_setup_wizard()
        if not success:
            print("⚠️  CUDA setup không thành công, nhưng ứng dụng vẫn có thể chạy ở CPU mode")
    except Exception as e:
        print(f"❌ Lỗi khi setup CUDA: {e}")
        return False
    
    # Step 4: Verify installation
    print("\n" + "="*70)
    print("Step 4: Kiểm tra installation")
    print("="*70)
    
    try:
        import torch
        import easyocr
        from PyQt6.QtWidgets import QApplication
        
        print("✅ PyTorch imported successfully")
        print(f"   Version: {torch.__version__}")
        if torch.cuda.is_available():
            print(f"   CUDA: {torch.version.cuda}")
            print(f"   GPU: {torch.cuda.get_device_name(0)}")
        else:
            print("   Mode: CPU (GPU not detected)")
        
        print("✅ EasyOCR imported successfully")
        print("✅ PyQt6 imported successfully")
        
    except Exception as e:
        print(f"❌ Import error: {e}")
        return False
    
    # Success!
    print("\n" + "="*70)
    print("🎉 SETUP HOÀN THÀNH!")
    print("="*70)
    print("\n✨ Bạn có thể chạy ứng dụng bằng lệnh:")
    print("   python run.py")
    print("\n" + "="*70 + "\n")
    
    return True


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
