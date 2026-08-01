# 🎬 MANGA EDITOR - Hướng Dẫn Cài Đặt

## ✨ Tính Năng Tự Động Setup CUDA

Ứng dụng này giờ **tự động phát hiện** card GPU (Nvidia) và **tự động cài đặt** version PyTorch phù hợp với CUDA version của GPU.

### 🔧 Hỗ Trợ:
- ✅ RTX 5060 Ti / 5070 / 5080 / 5090 (CUDA 12.1 - Ada architecture)
- ✅ RTX 4090 / 4080 / 4070 / 4060 (CUDA 11.8 - Ampere)
- ✅ RTX 3090 / 3080 / 3070 / 3060 (CUDA 11.0 - Ampere)
- ✅ Các GPU Nvidia khác (tự động detect)
- ✅ CPU mode (nếu không có GPU)

---

## 📋 Yêu Cầu Hệ Thống

- **OS**: Windows 10/11 (hoặc Linux/Mac)
- **Python**: 3.10+
- **GPU**: Nvidia (recommended) - Tự động setup CUDA
- **RAM**: 8GB+ (16GB+ recommended cho RTX 5060 Ti)

### Cài Đặt Python (nếu chưa có)
1. Tải Python 3.11 từ: https://www.python.org/downloads/
2. ⚠️ **QUAN TRỌNG**: Tick `Add Python to PATH` khi cài đặt
3. Sau khi cài xong, kiểm tra: `python --version`

---

## 🚀 Cài Đặt Ứng Dụng

### **Cách 1: Setup Tự Động (Recommended - Windows)**

**Bước 1**: Mở CMD/PowerShell ở thư mục ứng dụng, chạy:
```bash
setup.bat
```

Hoặc double-click file `setup.bat` trong File Explorer.

**Script sẽ tự động:**
1. ✅ Upgrade pip
2. ✅ Cài đặt dependencies từ requirements.txt
3. ✅ Phát hiện GPU Nvidia
4. ✅ Cài đặt PyTorch với CUDA version tương thích
5. ✅ Kiểm tra installation

**Thời gian**: ~10-15 phút lần đầu tiên (tùy tốc độ internet)

---

### **Cách 2: Setup Thủ Công**

**Bước 1**: Mở CMD/PowerShell ở thư mục ứng dụng

**Bước 2**: Upgrade pip
```bash
python -m pip install --upgrade pip
```

**Bước 3**: Cài đặt base dependencies
```bash
pip install -r requirements.txt
```

**Bước 4**: Cài đặt PyTorch với CUDA

**Tùy chọn A - RTX 5060 Ti / 5070 / 5080 / 5090 (CUDA 12.1):**
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
```

**Tùy chọn B - RTX 4090 / 4080 / 4070 / 4060 (CUDA 11.8):**
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
```

**Tùy chọn C - RTX 3090 / 3080 / 3070 / 3060 (CUDA 11.0):**
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu110
```

**Tùy chọn D - CPU Mode (không có GPU):**
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu
```

**Bước 5**: Chạy setup wizard
```bash
python setup.py
```

---

## ▶️ Chạy Ứng Dụng

### **Windows - Cách Dễ Nhất:**
Double-click file `run.bat` trong thư mục ứng dụng

Hoặc mở CMD/PowerShell và chạy:
```bash
python run.py
```

### **Linux/Mac:**
```bash
python run.py
```

---

## ✅ Kiểm Tra Installation

Chạy lệnh này để kiểm tra:
```bash
python -c "import torch; print(f'PyTorch: {torch.__version__}'); print(f'CUDA: {torch.version.cuda}'); print(f'GPU Available: {torch.cuda.is_available()}'); print(f'GPU Name: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"N/A\"}')"
```

**Output mong muốn (RTX 5060 Ti):**
```
PyTorch: 2.1.0+cu121
CUDA: 12.1
GPU Available: True
GPU Name: NVIDIA RTX 5060 Ti
```

---

## 🆘 Troubleshooting

### ❌ Lỗi: "CUDA out of memory" 
- Dùng GPU nhỏ hơn (CPU mode) hoặc tăng RAM
- Kích hoạt trong Settings → Device Mode

### ❌ Lỗi: "nvidia-smi not found"
- Cài đặt lại Nvidia Driver từ: https://www.nvidia.com/Download/driverDetails.aspx
- Khởi động lại sau khi cài

### ❌ Lỗi: "torch not installed" hoặc version mismatch
- Chạy lại: `setup.bat` (Windows) hoặc `python setup.py`
- Hoặc cài lại PyTorch theo hướng dẫn thủ công ở trên

### ❌ Lỗi: "Python not found"
- Cài đặt Python 3.10+ từ https://www.python.org/
- ⚠️ Tick `Add Python to PATH` khi cài đặt
- Khởi động lại CMD/PowerShell sau khi cài

### ❌ Slow performance
- Kiểm tra GPU đang được sử dụng: chạy lệnh kiểm tra ở trên
- Kiểm tra driver Nvidia: `nvidia-smi`
- Upgrade Nvidia Driver nếu cần

---

## 📝 Các File Quan Trọng

| File | Mục Đích |
|------|---------|
| `setup.bat` | Auto setup cho Windows |
| `setup.py` | Python setup script |
| `run.bat` | Chạy ứng dụng (Windows) |
| `run.py` | Entry point ứng dụng |
| `requirements.txt` | Python dependencies |
| `manga_editor/cuda_setup.py` | CUDA auto-setup module |
| `manga_editor/runtime_paths.py` | Runtime configuration |

---

## 🔄 Cập Nhật/Reinstall

Nếu bạn muốn cài lại toàn bộ:

```bash
# Xóa virtual environment (nếu có)
rmdir /s /q venv

# Cài lại từ đầu
setup.bat
```

---

## 📞 Support

Nếu gặp vấn đề:
1. Xem phần **Troubleshooting** ở trên
2. Kiểm tra GPU: `nvidia-smi`
3. Kiểm tra PyTorch: chạy lệnh kiểm tra ở phần **Kiểm Tra Installation**
4. Báo cáo error message nếu cần hỗ trợ

---

## 🎉 Done!

Sau khi setup xong, bạn có thể:
- ✅ Load manga images từ disk
- ✅ Extract text tự động bằng OCR (EasyOCR)
- ✅ Edit, merge, delete text blocks
- ✅ Xuất subtitles dạng .txt/.json
- ✅ Hỗ trợ Vietnamese & English

Chúc bạn sử dụng vui vẻ! 🎬✨
