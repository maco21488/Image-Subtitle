# Tổng kết thay đổi: MangaReader Android (APK)

Tài liệu này ghi lại các việc đã làm cho app đọc truyện Android (`MangaReader_Android_App`, giao diện WebView + lớp native Kotlin).

## 1. Đọc file nén (CBZ / CBR / ZIP / RAR)

- Nút **Mở file nén** chọn trực tiếp file; không lọc MIME vì nhiều máy gắn CBZ/CBR kiểu `application/vnd.comicbook+zip`.
- **ZIP/CBZ** đọc ngẫu nhiên theo chỉ mục qua `commons-compress` (`SeekableByteChannel` từ `ParcelFileDescriptor`), không chép cả file vào cache. Nếu nhà cung cấp file không cho seek thì mới chép như cũ.
- **RAR/CBR** dùng `junrar 8.1.1` (hỗ trợ RAR 5). Phải chép file vào cache vì thư viện không đọc theo chỉ mục. Tên entry được chuẩn hoá dấu `\` thành `/`.
- Chọn truyện trong thư mục: **Mở dự án** → chọn thư mục → hộp thoại chọn file nén hoặc **Đọc thư mục** (ảnh rời, giữ luồng nạp JSON + font cũ).
- Ảnh trong file nén được giải nén nền, đưa cho WebView qua `FileProvider` (`res/xml/reader_paths.xml`). Cache `cache/reader` được dọn mỗi lần mở truyện mới.
- Thứ tự trang: theo danh sách trang trong JSON, nếu không có thì theo tên (so sánh số tự nhiên, `p2` trước `p10`).

## 2. Tìm bản dịch JSON

Thứ tự ưu tiên khi mở file nén:

1. JSON đã chọn tay hoặc đã lưu trước đó cho file nén này (ghi nhớ theo URI).
2. JSON nằm trong file nén.
3. JSON cùng tên nằm cạnh file nén (không phân biệt hoa thường).
4. Không có thì chỉ hiện ảnh; thanh trạng thái nhắc dùng **Tải JSON**.

- Nút **Làm mới** được thay bằng **Tải JSON**: chọn tay file JSON, áp lên các trang đang mở theo tên ảnh, báo `khớp x/y trang`.
- Font (`ttf/otf/woff`) nằm trong file nén hoặc cạnh file nén được nạp tự động. Font của riêng bạn nhập bằng nút **Font** / **Nhập font** (xem README, mục Fonts); Editor không còn ghi font vào dự án.

## 3. Quyền truy cập bộ nhớ

- Khi mở app, xin quyền **Truy cập mọi tệp** (`MANAGE_EXTERNAL_STORAGE`) trên Android 11+; Android 10 trở xuống xin quyền đọc/ghi thường. Nếu bị từ chối, app hỏi lại ở các lần mở sau.
- Có quyền thì app đọc/ghi theo đường dẫn thật: tìm JSON/font cạnh file nén, và nút **Lưu** ghi thẳng vào file JSON. Nếu chưa có JSON ngoài, tạo `tên.json` cạnh file nén.
- Khi mở thư mục thường, trạng thái file nén và JSON của lần trước được xoá để **Lưu** không ghi nhầm chỗ.
- Lưu ý: quyền này bị Google Play hạn chế; với APK tự cài thì không ảnh hưởng.

## 4. Ghi nhớ truyện và trang đang đọc

- Lưu file nén, trang và chế độ đọc (webtoon / từng trang); mở lại app sẽ tự mở đúng truyện và trang.
- Với thư mục thường chỉ nhớ trang, cần chọn lại thư mục sau khi mở app.

## 5. Tải nhanh, không treo máy

- Hiện trước trang đang đọc cùng trang trước và sau; các trang còn lại vẽ dần, mỗi 150ms một trang, ưu tiên trang gần trang đang đọc.
- Lỗi đã sửa: từng bỏ điều kiện "chỉ vẽ trang gần" nên mọi ảnh giải mã cùng lúc gây treo; và từng chép nguyên file CBZ trước khi hiện trang đầu.

## 6. Tái hiện đúng trạng thái văn bản của MangaEditor

Viết lại phần vẽ chữ trong [`app/src/main/assets/text-render.js`](app/src/main/assets/text-render.js) theo `manga_editor/main_window.py`:

| Thuộc tính JSON | Cách xử lý |
| --- | --- |
| `font_bold`, `font_italic`, `font_underline` | đậm, nghiêng, gạch chân |
| `has_outline`, `outline_thickness`, `outline_color` | viền (trước đây đọc sai tên khoá) |
| `has_glow`, `glow_thickness`, `glow_color` | glow nhiều lớp, độ mờ như editor |
| `font_size` | đổi point sang pixel (×4/3) như Qt |
| `vertical_text` | chữ dọc theo từng ô ngôn ngữ (0/1/2) |
| `h_align`, `v_align` | trái / giữa / phải / đều hai bên; trên / giữa / dưới |
| `html_text` | rich text (nhiều cỡ, màu, đậm/nghiêng/gạch chân trong một khối) |
| `angle` | xoay khối |
| `warp_type`, `warp_amount` | arc, flag, wave, bulge, twist |
| `perspective_enabled`, `perspective_corners` | phối cảnh (homography) |
| `background_*`, `shape`, `corner_radius` | nền chữ nhật, bo góc, elip |
| `text_render_mode`, `mask_polygons`, `mask_rects` | chỉ hiện chữ ngoài hoặc trong mask |

Hộp thoại sửa và Tìm/Thay giờ ghi đúng khoá của MangaEditor: bản dịch vào mảng `translations`, `html_text` của ô đã sửa bị xoá để không hiển thị bản cũ, chữ dọc ghi theo từng ô. Có thêm ô đậm, nghiêng, gạch chân, viền, glow, chữ dọc, căn ngang, căn dọc.

## 7. Chế độ chỉnh sửa / đọc

- Nút **Chỉnh sửa** bật tắt chế độ: nhấn giữ khối văn bản chỉ mở hộp thoại sửa khi đang ở chế độ chỉnh sửa; nút sáng màu vàng khi bật.
- Lỗi đã sửa: cỡ chữ trong hộp thoại bị hiển thị theo pixel rồi lưu lại như point nên tăng ×4/3 sau mỗi lần lưu. JSON đã lưu bằng bản lỗi cần chỉnh lại cỡ chữ.

## Giới hạn đã biết

- Chạm chọn khối văn bản không tính góc xoay (`angle`).
- Nếu thiết bị không có font như trong JSON (ví dụ Comic Sans MS), app dùng font thay thế nên xuống dòng có thể lệch nhẹ.
- RAR/CBR lớn mở chậm hơn CBZ vì phải chép file.
- Chưa kiểm thử trên thiết bị thật; phần giao diện đã thử bằng trang giả lập trong trình duyệt.

## Build

- Cần JDK 17+. Trên máy này dùng JDK của Android Studio: `JAVA_HOME=C:\Program Files\Android\Android Studio\jbr`.
- Lệnh: `gradlew.bat :app:assembleDebug -Pkotlin.compiler.execution.strategy=in-process -Pkotlin.incremental=false` (JDK 25 của Android Studio làm hỏng Kotlin daemon nên cần chạy in-process).
- APK: `app/build/outputs/apk/debug/app-debug.apk`.

## Các file chính

- `app/src/main/java/com/mangareader/android/MainActivity.kt`: file nén, quyền, JSON, lưu, ghi nhớ trang.
- `app/src/main/assets/app.js`: giao diện, hàng đợi vẽ, hộp thoại sửa, nạp JSON.
- `app/src/main/assets/text-render.js`: vẽ chữ theo MangaEditor (file mới).
- `app/src/main/assets/index.html`, `style.css`: giao diện.
- `app/build.gradle.kts`, `AndroidManifest.xml`, `res/xml/reader_paths.xml`: phụ thuộc, quyền, FileProvider.
