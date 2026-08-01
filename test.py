import torch
import manga_ocr

print(f"Kiểm tra CUDA: {torch.cuda.is_available()}")
if torch.cuda.is_available():
    print(f"Đang sử dụng GPU: {torch.cuda.get_device_name(0)}")
else:
    print("Vẫn đang dùng CPU. Hãy kiểm tra lại Driver NVIDIA.")