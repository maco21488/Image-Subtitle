# 🔧 CUDA Troubleshooting Guide

## 🎯 Tất Cả Lỗi CUDA Phổ Biến và Cách Sửa

---

## 1️⃣ Lỗi: "CUDA out of memory"

### 🔍 Nguyên Nhân
GPU memory không đủ để chạy model OCR

### ✅ Cách Sửa

**Tùy chọn 1: Sử dụng CPU mode**
```bash
# Mở file run.py hoặc ứng dụng settings
# Chọn: Device Mode → CPU
```

**Tùy chọn 2: Giảm batch size** (nếu có tuỳ chọn)
- Vào Settings → OCR Settings → Batch Size → Giảm xuống 4 hoặc 2

**Tùy chọn 3: Upgrade RAM GPU**
- RTX 5060 Ti có 8GB VRAM
- Nếu vẫn out of memory → cân nhắc RTX 4090 (24GB) hoặc A6000 (48GB)

**Tùy chọn 4: Xóa CUDA cache**
```bash
python -c "import torch; torch.cuda.empty_cache()"
```

---

## 2️⃣ Lỗi: "CUDA runtime error: no kernel image is available for execution"

### 🔍 Nguyên Nhân
PyTorch CUDA version không match với GPU compute capability

### ✅ Cách Sửa

**Bước 1**: Kiểm tra GPU compute capability
```bash
nvidia-smi -q | grep "Compute Capability"
```

**Kết quả:**
- RTX 5060 Ti: 9.0 → cần CUDA 12.1
- RTX 4090: 8.9 → cần CUDA 11.8
- RTX 3090: 8.6 → cần CUDA 11.0

**Bước 2**: Cài lại PyTorch đúng version

Nếu compute cap = 9.0 (RTX 5060 Ti):
```bash
pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
```

Nếu compute cap = 8.9 (RTX 4090):
```bash
pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
```

---

## 3️⃣ Lỗi: "nvidia-smi not found" hoặc "CUDA not detected"

### 🔍 Nguyên Nhân
Nvidia Driver chưa được cài đặt hoặc không trong PATH

### ✅ Cách Sửa

**Bước 1**: Kiểm tra driver
```bash
nvidia-smi --version
```

Nếu lỗi → driver chưa cài

**Bước 2**: Cài Nvidia Driver
1. Truy cập: https://www.nvidia.com/Download/driverDetails.aspx
2. Chọn GPU model (RTX 5060 Ti / 4090 / etc.)
3. Download driver
4. Chạy installer, chọn "Clean Install"
5. **Khởi động lại máy**

**Bước 3**: Kiểm tra lại
```bash
nvidia-smi
```

---

## 4️⃣ Lỗi: "Failed to load CUDA: CUDA driver version is insufficient"

### 🔍 Nguyên Nhân
CUDA Toolkit version cũ hơn driver

### ✅ Cách Sửa

Chạy setup wizard tự động:
```bash
python setup.py
```

Hoặc reinstall PyTorch:
```bash
pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
```

---

## 5️⃣ Lỗi: "Python not found" hoặc "command not recognized"

### 🔍 Nguyên Nhân
Python chưa được thêm vào PATH

### ✅ Cách Sửa

**Cách 1: Cài lại Python (Recommended)**
1. Tải Python 3.11 từ: https://www.python.org/downloads/
2. **ĐẬT TIK**: "Add Python to PATH" ✓
3. Click "Install Now"
4. **Khởi động lại CMD/PowerShell**

**Cách 2: Thêm Python vào PATH thủ công**

Windows 11:
1. Settings → System → Advanced system settings
2. Environment Variables → Path → Edit
3. Thêm: `C:\Users\<YourUsername>\AppData\Local\Programs\Python\Python311`
4. Click OK → OK → Khởi động lại CMD

---

## 6️⃣ Lỗi: "ModuleNotFoundError: No module named 'torch'"

### 🔍 Nguyên Nhân
PyTorch chưa được cài đặt

### ✅ Cách Sửa

**Cách 1: Auto setup**
```bash
python setup.py
```

**Cách 2: Manual install**

RTX 5060 Ti:
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
```

RTX 4090:
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
```

---

## 7️⃣ Lỗi: "The CUDA compute capability of your GPU is not fully supported"

### 🔍 Nguyên Nhân
GPU quá cũ hoặc PyTorch version không hỗ trợ

### ✅ Cách Sửa

**Nếu GPU quá cũ (< GTX 750):**
- Dùng CPU mode hoặc upgrade GPU

**Nếu GPU mới (RTX 50xx):**
- Cài PyTorch với CUDA 12.1:
```bash
pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
```

---

## 8️⃣ Lỗi: "CUDA illegal memory access"

### 🔍 Nguyên Nhân
Corrupted CUDA cache hoặc model files

### ✅ Cách Sửa

**Bước 1**: Xóa CUDA cache
```bash
python -c "import torch; torch.cuda.empty_cache()"
```

**Bước 2**: Xóa cached models
```bash
# Windows
rmdir /s /q %LOCALAPPDATA%\MangaEditor\resources\models

# Linux/Mac
rm -rf ~/.cache/torch
```

**Bước 3**: Chạy lại ứng dụng
```bash
python run.py
```

---

## 9️⃣ Lỗi: "Device not found" hoặc GPU không được nhận

### 🔍 Nguyên Nhân
GPU chưa được enable trong BIOS hoặc driver issue

### ✅ Cách Sửa

**Bước 1**: Kiểm tra GPU phát hiện không
```bash
nvidia-smi
```

Nếu không thấy GPU:

**Bước 2**: Kiểm tra BIOS
1. Restart máy
2. Ấn F2/F10/DEL (tùy board) khi startup
3. Tìm: PCI Express → GPU hoặc "Integrated Graphics"
4. Enable GPU / Set to "PCI Express"
5. Save & Exit → Restart

**Bước 3**: Cập nhật driver
- https://www.nvidia.com/Download/driverDetails.aspx

---

## 🔟 Lỗi: "Slow OCR processing" hoặc Performance Issues

### 🔍 Nguyên Nhân
GPU không được sử dụng (chạy CPU mode)

### ✅ Cách Sửa

**Kiểm tra GPU có hoạt động không:**
```bash
python -c "import torch; print(f'CUDA Available: {torch.cuda.is_available()}'); print(f'GPU: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"Not detected\"}')"
```

**Nếu CUDA Available = False:**
- Chạy setup lại: `python setup.py`
- Hoặc reinstall PyTorch với CUDA version đúng

**Nếu CUDA = True nhưng vẫn chậm:**
- Kiểm tra GPU usage: Mở `nvidia-smi` trong terminal khác (trong khi OCR chạy)
- Nếu GPU % thấp → Có thể là model quá nặng cho GPU

---

## 🔐 Verify Installation Hoàn Chỉnh

Chạy script này để kiểm tra mọi thứ:

```python
# save as: check_setup.py
import subprocess
import sys

def run_check(name, cmd):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            print(f"✅ {name}")
            if result.stdout:
                print(f"   {result.stdout.strip()}")
        else:
            print(f"❌ {name}")
            if result.stderr:
                print(f"   {result.stderr.strip()}")
    except Exception as e:
        print(f"❌ {name}: {e}")

# Checks
run_check("Python Version", [sys.executable, "--version"])
run_check("Nvidia Driver", ["nvidia-smi", "--version"])
run_check("GPU Detection", ["nvidia-smi", "-L"])
run_check("PyTorch", [sys.executable, "-c", "import torch; print(f'PyTorch {torch.__version__}')"])
run_check("CUDA Detection", [sys.executable, "-c", "import torch; print(f'CUDA: {torch.version.cuda}')"])
run_check("GPU Available", [sys.executable, "-c", "import torch; print(f'GPU: {torch.cuda.is_available()}')"])
run_check("EasyOCR", [sys.executable, "-c", "import easyocr; print('EasyOCR OK')"])
run_check("PyQt6", [sys.executable, "-c", "from PyQt6.QtWidgets import QApplication; print('PyQt6 OK')"])
```

Chạy:
```bash
python check_setup.py
```

---

## 📞 Nếu Vẫn Gặp Vấn Đề

1. **Chạy setup lại từ đầu:**
   ```bash
   setup.bat
   ```

2. **Xóa cache toàn bộ:**
   ```bash
   # Windows
   rmdir /s /q %LOCALAPPDATA%\MangaEditor
   
   # Linux/Mac
   rm -rf ~/.local/share/MangaEditor
   ```

3. **Kiểm tra log chi tiết:**
   - Ứng dụng sẽ ghi log vào: `resources/cache/`
   - Kiểm tra file log cuối cùng

---

## ⚡ Quick Command Reference

```bash
# Setup tất cả
setup.bat

# Chạy app
run.bat

# Manual setup
python setup.py

# Check installation
python check_setup.py

# Upgrade torch (RTX 5060 Ti)
pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121

# Upgrade torch (RTX 4090)
pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118

# View GPU info
nvidia-smi

# Clear CUDA cache
python -c "import torch; torch.cuda.empty_cache()"
```

---

🎉 Nếu tất cả đều ✅ = Ứng dụng sẵn sàng dùng!
