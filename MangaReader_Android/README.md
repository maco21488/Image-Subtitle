# MangaReader Android

MangaReader Android là phiên bản mobile-first của MangaReader, được thiết kế để chạy tốt trên trình duyệt Android và có thể cài đặt như một ứng dụng web (PWA) từ Chrome.

## Tính năng chính

- Mở bộ dữ liệu manga theo thư mục local
- Hỗ trợ nhiều trang, hiển thị theo dạng webtoon
- Chế độ hiển thị: ảnh gốc / văn bản / dịch 1 / dịch 2
- Chỉnh sửa khối văn bản trực tiếp trên màn hình
- Tìm và thay thế theo toàn bộ dự án
- Zoom bằng thanh trượt hoặc nút +/-
- Lưu dữ liệu JSON đã chỉnh sửa
- Giao diện tối ưu cho màn hình cảm ứng Android
- Hỗ trợ văn bản có outline, glow, và mask cơ bản

## Cách chạy

1. Vào thư mục này
2. Chạy máy chủ web:

```bash
cd MangaReader_Android
python -m http.server 8000
```

3. Mở trình duyệt trên điện thoại hoặc máy tính:

```text
http://192.168.x.x:8000
```

4. Trên Chrome Android, chọn "Add to Home Screen" để sử dụng như app.

## Cách dùng

- Nhấn "Mở thư mục" để chọn folder chứa hình ảnh và file JSON
- Chọn mode hiển thị với nút ở đầu màn hình
- Chế độ "Chỉnh sửa" cho phép chạm vào khối văn bản để sửa
- Dùng "Tìm/Thay" để sửa toàn bộ từ trong dự án
- Nhấn "Lưu" để xuất file JSON đã chỉnh sửa

## Lưu ý

- Ứng dụng này hoạt động như một app web mobile-friendly, không phải native Android SDK.
- Nếu muốn chạy trên thiết bị Android thực tế, hãy mở bằng Chrome và thêm vào màn hình chính.
- Để có trải nghiệm tốt nhất, nên đưa ảnh và file JSON vào cùng folder.

## Hỗ trợ định dạng JSON

Schema project desktop, các định dạng hiện được nhận, khác biệt tương thích và checklist cập nhật reader khi xuất hiện JSON mới được ghi tại [JSON_FORMAT_GUIDE.md](JSON_FORMAT_GUIDE.md).

## Mục tiêu phát triển

- Hỗ trợ thao tác kéo/zoom tốt hơn trên màn hình cảm ứng
- Tích hợp file picker nâng cao trên Android
- Tối ưu tốc độ render cho trang lớn
- Thêm undo/redo và quản lý lịch sử chỉnh sửa
