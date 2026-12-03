# Hướng dẫn build release

Project có hai ứng dụng độc lập, mỗi ứng dụng build thành `.exe` bằng PyInstaller:

| Ứng dụng | Điểm vào | Spec | Script | Kết quả |
|---|---|---|---|---|
| Manga Editor | `run.py` | `MangaEditor.spec` (dạng thư mục, loại `torch`) | `build_release.ps1` | `dist/MangaEditor/MangaEditor.exe` và `release/MangaEditor-win64-<version>.zip` (xem lưu ý: cần PyTorch sẵn, không chạy độc lập) |
| Manga Reader | `MangaReader.py` | `MangaReader.spec` (một file) | `build_reader_release.ps1` | `dist/MangaReader.exe` và `release/MangaReader-win64-<version>.zip` |

**Lưu ý về Editor:** `MangaEditor.spec` loại `torch` nên `MangaEditor.exe` dạng thư mục *không tự cài được PyTorch*. Trên máy không có PyTorch trong bản đóng gói, nó hiện hộp thoại "Thiếu PyTorch/CUDA" rồi thoát (đã kiểm tra khi build v0.3.0). Bản Editor dùng được cho người dùng cuối là **bản portable** (mục 4), tự tải Python và PyTorch ở lần chạy đầu. Bản `.exe` thư mục chỉ dùng khi thử nghiệm hoặc khi bạn tự đưa PyTorch vào `spec` (mục 3). Bản Reader là `.exe` độc lập hoàn chỉnh.

Editor còn một cách phát hành khác là bản portable (chỉ mã nguồn, tự tải Python và thư viện ở lần chạy đầu), xem mục 4.

Tất cả lệnh chạy trong PowerShell, tại thư mục gốc của project (`d:\Python\Image Subtitle`).

## 0. Chuẩn bị (làm một lần)

- Cài Python 3.12 (có `py` launcher) và các thư viện của project:

  ```powershell
  py -m pip install -r requirements.txt
  py -m pip install pyinstaller
  ```

- Cho phép chạy script trong phiên PowerShell hiện tại (không đổi cấu hình máy):

  ```powershell
  Set-ExecutionPolicy -Scope Process Bypass -Force
  ```

## 1. Trước khi build

1. Chạy test, phải qua hết:

   ```powershell
   $env:QT_QPA_PLATFORM = 'offscreen'
   py -m unittest discover tests
   ```

2. Chạy thử từ mã nguồn một lần: `py run.py` (Editor) và `py MangaReader.py` (Reader).
3. Chọn số phiên bản theo dạng `vX.Y.Z` (ví dụ `v0.2.0`) và ghi chú thay đổi vào `RELEASE_NOTES_TEMPLATE.md`.
4. **Tắt mọi `MangaReader.exe` và `MangaEditor.exe` đang chạy.** Windows khoá file nên PyInstaller và `-Clean` không ghi đè được.

## 2. Build cả hai bản

Mỗi script chỉ xoá bản build của chính nó nên các bản không đè nhau. Reader và Editor portable build trong vài giây đến vài phút; Editor `.exe` thư mục mất khoảng 10 phút build cộng 40 phút nén.

```powershell
$version = 'v0.3.0'
Get-Process MangaReader, MangaEditor -ErrorAction SilentlyContinue | Stop-Process -Force
./build_reader_release.ps1 -Version $version -Clean    # Reader: dist/MangaReader.exe + zip (~51 MB)
./build_portable_release.ps1 -Version $version         # Editor portable: zip < 1 MB (bản người dùng dùng)
./build_release.ps1 -Version $version -Clean           # Editor .exe thư mục (tuỳ chọn, ~3,7 GB, zip ~1,9 GB)
Get-ChildItem release | Where-Object Name -like "*$version*"
```

Chạy các lệnh trên trong terminal PowerShell thật (không qua công cụ tự động); `Compress-Archive` của PowerShell 5.1 chạy rất lâu với thư mục Editor và không in gì cho đến khi xong. Script dừng với lỗi nếu PyInstaller trả mã khác 0 hoặc không thấy file exe.

## 3. Build từng bản

### Manga Editor (`.exe` dạng thư mục, tuỳ chọn)

```powershell
./build_release.ps1 -Version v0.3.0 -Clean
```

- Dùng `MangaEditor.spec`: icon `MangaEditor.ico`, `HL Fonts (Unicode)` được đóng kèm, loại `torch` / `torchvision` / `torchaudio`.
- Kết quả v0.3.0: thư mục `dist/MangaEditor` khoảng 3,7 GB (gồm các DLL CUDA của `onnxruntime`), zip khoảng 1,9 GB, sát giới hạn 2 GB mỗi file của GitHub Releases.
- **Không chạy độc lập:** `MangaEditor.exe` không đóng kèm PyTorch và bản đóng gói không tự cài được (`manga_editor/cuda_setup.py` chỉ báo lỗi khi `frozen`), nên nó hiện hộp thoại "Thiếu PyTorch/CUDA" rồi đóng. Muốn độc lập thật sự phải bỏ `torch*` khỏi `excludes` (hoặc dùng `MangaEditor_optimized.spec`), khi đó dung lượng lên hàng chục GB.
- `-Clean` chỉ xoá `build/MangaEditor` và `dist/MangaEditor`.
- Tham số: `-Version` (tên zip), `-SpecFile` (mặc định `MangaEditor.spec`), `-MainExeName` (mặc định `MangaEditor.exe`).

Mã script (`build_release.ps1`):

```powershell
param(
    [string]$Version = "v0.1.0",
    [switch]$Clean,
    [string]$SpecFile = "MangaEditor.spec",
    [string]$MainExeName = "MangaEditor.exe"
)

# Builds the Manga Editor as a PyInstaller folder (MangaEditor.exe + libraries) and zips it into release\.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Write-Step([string]$Message) { Write-Host "[editor-release] $Message" -ForegroundColor Cyan }

if (-not (Test-Path -LiteralPath $SpecFile)) { throw "Spec file not found: $SpecFile" }
$name = [System.IO.Path]::GetFileNameWithoutExtension($MainExeName)

if ($Clean) {
    Write-Step "Cleaning previous $name build output"
    foreach ($path in "build\$name", "dist\$name") {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
}

Write-Step "Running PyInstaller with $SpecFile"
$ErrorActionPreference = "Continue"  # PyInstaller logs to stderr, which "Stop" would treat as a failure
py -m PyInstaller $SpecFile --noconfirm
$exitCode = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($exitCode -ne 0) { throw "PyInstaller failed with exit code $exitCode" }

$targetFolder = Join-Path $PSScriptRoot "dist\$name"
if (-not (Test-Path -LiteralPath (Join-Path $targetFolder $MainExeName))) {
    throw "dist\$name\$MainExeName was not produced"
}

$releaseDir = Join-Path $PSScriptRoot "release"
New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null
$zipPath = Join-Path $releaseDir "$name-win64-$Version.zip"
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }

Write-Step "Compressing $targetFolder -> $zipPath"
Compress-Archive -Path (Join-Path $targetFolder "*") -DestinationPath $zipPath

$size = (Get-ChildItem -LiteralPath $targetFolder -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Folder: {0} ({1:N0} MB)" -f $targetFolder, $size) -ForegroundColor Green
Write-Host "Release archive: $zipPath" -ForegroundColor Green
```

Chạy thử nhanh file exe vừa build (không có PyTorch thì sẽ thấy hộp thoại "Thiếu PyTorch/CUDA"):

```powershell
$p = Start-Process dist\MangaEditor\MangaEditor.exe -PassThru; Start-Sleep 30
"còn chạy: $(-not $p.HasExited)  | cửa sổ: $((Get-Process MangaEditor).MainWindowTitle)"
Get-Process MangaEditor | Stop-Process -Force
```

### Manga Reader (`.exe` một file)

```powershell
./build_reader_release.ps1 -Version v0.3.0 -Clean
```

- `-Clean` xoá `build/MangaReader` và `dist/MangaReader.exe` trước khi build.
- Kết quả: `dist/MangaReader.exe` và `release/MangaReader-win64-v0.3.0.zip` (chỉ chứa `MangaReader.exe`, khoảng 49 MB).
- `MangaReader.spec` dùng icon `MangaReader.ico`, đóng kèm `HL Fonts (Unicode)` và loại các gói nặng Reader không dùng: `torch`, `tensorflow`, `cv2`, `easyocr`, `paddle`, `scipy`, `pandas`, `matplotlib`, `pymupdf`.

**Quan trọng:** nếu Reader import thêm một module của `manga_editor` mà module đó (hoặc thứ nó import) cần một gói trong danh sách loại trừ ở trên, file `.exe` sẽ không khởi động được. Hãy import gói đó theo kiểu lazy (bên trong hàm) như `manga_editor/text_fx.py` làm với `cv2` (có bản numpy dự phòng khi thiếu OpenCV), hoặc bỏ gói đó khỏi `excludes`.

Mã script (`build_reader_release.ps1`):

```powershell
param(
    [string]$Version = "v0.1.0",
    [switch]$Clean
)

# Builds the single-file MangaReader.exe with PyInstaller and zips it into release\.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Write-Step([string]$Message) { Write-Host "[reader-release] $Message" -ForegroundColor Cyan }

if (-not (Test-Path -LiteralPath "MangaReader.spec")) { throw "MangaReader.spec not found" }

if ($Clean) {
    Write-Step "Cleaning previous build output"
    foreach ($path in "build\MangaReader", "dist\MangaReader.exe") {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
}

Write-Step "Running PyInstaller"
$ErrorActionPreference = "Continue"  # PyInstaller logs to stderr, which "Stop" would treat as a failure
py -m PyInstaller MangaReader.spec --noconfirm
$exitCode = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($exitCode -ne 0) { throw "PyInstaller failed with exit code $exitCode" }

$exe = Join-Path $PSScriptRoot "dist\MangaReader.exe"
if (-not (Test-Path -LiteralPath $exe)) { throw "dist\MangaReader.exe was not produced" }

$releaseDir = Join-Path $PSScriptRoot "release"
New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null
$zipPath = Join-Path $releaseDir "MangaReader-win64-$Version.zip"
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }

Write-Step "Compressing -> $zipPath"
Compress-Archive -LiteralPath $exe -DestinationPath $zipPath

Write-Host ("Executable: {0} ({1:N1} MB)" -f $exe, ((Get-Item $exe).Length / 1MB)) -ForegroundColor Green
Write-Host "Release archive: $zipPath" -ForegroundColor Green
```

Chạy thử nhanh file exe vừa build:

```powershell
$p = Start-Process dist\MangaReader.exe -PassThru; Start-Sleep 8
"còn chạy: $(-not $p.HasExited)"
Get-Process MangaReader | Stop-Process -Force
```

## 4. Editor portable (tuỳ chọn)

```powershell
./build_portable_release.ps1 -Version v0.3.0
```

Script dựng thư mục `release/MangaEditor/` rồi nén thành `release/MangaEditor-portable-v0.3.0.zip`. Gói chứa:

- `MangaEditor.bat`, `bootstrap.ps1`, `README_run.txt` (từ thư mục `portable/`)
- `app/`: `run.py`, `requirements.txt`, file `VERSION`, toàn bộ `manga_editor/*.py`, mã `comic-text-detector` (không kèm file trọng số)

Người dùng giải nén và chạy `MangaEditor.bat`. Lần đầu chương trình tải Python 3.12, PyTorch và các gói OCR/dịch (vài GB, 10-20 phút) vào `%LOCALAPPDATA%\MangaEditor`; các lần sau chạy ngay. Gói nhỏ (dưới 1 MB) nhưng cần mạng ở lần đầu.

Nếu thêm file `.py` ở ngoài `manga_editor/` mà Editor cần, phải thêm bước copy vào `build_portable_release.ps1`, nếu không gói sẽ thiếu file.

## 5. Kiểm tra trên máy sạch

- **Editor (portable):** giải nén zip, chạy `MangaEditor.bat`, chờ cài Python và PyTorch xong. Kiểm tra: mở ảnh/thư mục, OCR và mask, lưu/mở JSON, dịch và sửa text, Ctrl+cuộn để zoom. Bản `.exe` thư mục chỉ chạy được khi đã có PyTorch trong bản đóng gói.
- **Reader:** chạy `MangaReader.exe`. Kiểm tra: mở thư mục ảnh và file CBZ/ZIP/RAR, mở JSON, chuyển chế độ đọc (webtoon / 1 trang / 2 trang), bật chế độ chỉnh sửa (chọn nhiều, resize, xoay, xoá, Ctrl+Z, bảng thuộc tính bên phải), lưu JSON.
- Nếu Windows SmartScreen hiện cảnh báo, chọn "More info" rồi "Run anyway" (file chưa ký số).

## 6. Phát hành lên GitHub

1. Commit và push mã nguồn, xem [GIT_PUSH_GUIDE.md](GIT_PUSH_GUIDE.md).
2. Tạo tag và push tag:

   ```powershell
   git tag v0.3.0
   git push origin v0.3.0
   ```

3. Vào GitHub, mục Releases, chọn Draft a new release, chọn tag `v0.3.0`.
4. Đặt tiêu đề (ví dụ `v0.3.0`), dán ghi chú từ `RELEASE_NOTES_TEMPLATE.md`.
5. Kéo vào `MangaEditor-portable-v0.3.0.zip` và `MangaReader-win64-v0.3.0.zip` (thêm `MangaEditor-win64-v0.3.0.zip`, ~1,9 GB, chỉ khi đã đưa PyTorch vào bản đó), rồi Publish.

Các thư mục `build/`, `dist/`, `release/` và mọi file `.zip` đã nằm trong `.gitignore`, vì vậy file build chỉ đưa lên GitHub qua mục Releases, không commit vào repo.

## Xử lý sự cố

| Lỗi | Cách xử lý |
|---|---|
| `Cannot remove item ... MangaReader.exe ... denied` | Còn tiến trình `MangaReader.exe` đang chạy: `Get-Process MangaReader \| Stop-Process -Force`. |
| `running scripts is disabled` | Chạy `Set-ExecutionPolicy -Scope Process Bypass -Force` rồi thử lại. |
| `powershell` không tìm thấy khi chạy từ công cụ khác | Mở terminal PowerShell trực tiếp trong VS Code rồi chạy script. |
| Exe mở lên rồi thoát ngay | Đặt `console=True` trong `MangaReader.spec`, build lại để xem lỗi trong cửa sổ console. Thường là một module bị thiếu do nằm trong `excludes`. |
| PyInstaller báo `NativeCommandError` khi ghi log ra file | Bình thường với PowerShell 5.1 (PyInstaller ghi log vào stderr); `build_reader_release.ps1` đã xử lý, chỉ cần để ý exit code. |
| Bản build chạy nhưng thiếu tính năng mới | Chưa build lại sau khi sửa mã. Build lại và kiểm tra giờ sửa đổi của `dist/MangaReader.exe`. |
