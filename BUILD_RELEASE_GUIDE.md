# Hướng dẫn build release

Project có hai ứng dụng độc lập, mỗi ứng dụng có một `MangaEditor.exe` / `MangaReader.exe` để người dùng chạy:

| Ứng dụng | Điểm vào | Cách đóng gói | Script | Kết quả |
|---|---|---|---|---|
| Manga Editor | `run.py` | `MangaEditor.exe` nhỏ (launcher, `MangaEditorLauncher.spec`) cạnh thư mục `app/`; lần chạy đầu tự tải Python + PyTorch + thư viện AI vào `%LOCALAPPDATA%\MangaEditor` | `build_portable_release.ps1` | `release/MangaEditor-portable-<version>.zip` (~7 MB) |
| Manga Reader | `MangaReader.py` | Một file `.exe` độc lập (`MangaReader.spec`) | `build_reader_release.ps1` | `dist/MangaReader.exe` và `release/MangaReader-win64-<version>.zip` (~51 MB) |

**Vì sao Editor không đóng gói thành một `.exe` PyInstaller đầy đủ:** PyTorch không thể nằm trong gói (quá nặng, thêm vào sẽ vượt giới hạn 2 GB mỗi file của GitHub Releases) và ứng dụng đóng gói không tự `pip install` được. Vì vậy `MangaEditor.exe` chỉ là launcher (chỉ dùng thư viện chuẩn của Python): nó cài Python 3.12 cùng các gói trong `requirements.txt` vào `%LOCALAPPDATA%\MangaEditor` (bằng `bootstrap.ps1`), rồi mở Editor từ mã nguồn trong `app/` bằng Python đó. Bản dựng sẵn `MangaEditor.bat` làm cùng việc và được giữ làm phương án dự phòng.

Cách đóng gói `.exe` đầy đủ cũ (`MangaEditor.spec` + `build_release.ps1`) vẫn còn ở mục 3 nhưng không dùng được: nó loại `torch` nên hiện hộp thoại "Thiếu PyTorch/CUDA" rồi thoát.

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

Mỗi script chỉ xoá bản build của chính nó nên các bản không đè nhau. Cả hai build trong vài chục giây.

```powershell
$version = 'v0.3.0'
Get-Process MangaReader, MangaEditor -ErrorAction SilentlyContinue | Stop-Process -Force
./build_reader_release.ps1 -Version $version -Clean    # Reader: dist/MangaReader.exe + zip (~51 MB)
./build_portable_release.ps1 -Version $version         # Editor: MangaEditor.exe launcher + app/ + zip (~7 MB)
Get-ChildItem release | Where-Object Name -like "*$version*"
```

Script dừng với lỗi nếu PyInstaller trả mã khác 0 hoặc không thấy file exe.

## 3. Build từng bản

### Manga Editor: launcher `MangaEditor.exe` + `app/` (bản người dùng)

```powershell
./build_portable_release.ps1 -Version v0.3.0
```

Script làm theo thứ tự: build launcher bằng PyInstaller, dựng `release/MangaEditor/`, nén thành `release/MangaEditor-portable-v0.3.0.zip` (~7 MB). Bước build launcher:

```powershell
py -m PyInstaller MangaEditorLauncher.spec --noconfirm --distpath build\launcher-dist --workpath build\launcher
```

Gói chứa:

- `MangaEditor.exe` (launcher, mã trong `portable/launcher.py`, icon `MangaEditor.ico`), `bootstrap.ps1`, `MangaEditor.bat` (dự phòng), `README_run.txt`
- `app/`: `run.py`, `requirements.txt`, `bootstrap_deps.py`, file `VERSION`, toàn bộ `manga_editor/*.py`, mã `comic-text-detector` (không kèm file trọng số)

Launcher chạy như sau:

1. Cần `app/` nằm cạnh `MangaEditor.exe`, nếu thiếu thì báo lỗi (người dùng phải giải nén cả zip).
2. Lần đầu, hoặc khi `app/requirements.txt` khác `%LOCALAPPDATA%\MangaEditor\requirements.installed.txt`: chạy `bootstrap.ps1` (tải Python 3.12 embeddable, pip, PyTorch và các gói OCR/dịch; vài GB, 10-20 phút) trong cửa sổ console.
3. Mở Editor bằng `%LOCALAPPDATA%\MangaEditor\python\pythonw.exe app\run.py` với `MANGA_EDITOR_HOME` và `MANGA_SKIP_CUDA_SETUP=1`, rồi launcher thoát. Từ lần sau console bị ẩn và Editor mở ngay.

Nếu thêm file `.py` ở ngoài `manga_editor/` mà Editor cần, phải thêm bước copy vào `build_portable_release.ps1`, nếu không gói sẽ thiếu file.

### Editor `.exe` đầy đủ (cũ, không dùng được, chỉ để tham khảo)

```powershell
./build_release.ps1 -Version v0.3.0 -Clean
```

- Dùng `MangaEditor.spec`: icon `MangaEditor.ico`, đóng kèm thư mục `HL Fonts (Unicode)` (bộ HL Comic; font khác người dùng tự **Công cụ > Nhập font**), loại `torch` / `torchvision` / `torchaudio`. Font chỉ nằm trong ứng dụng, không bao giờ ghi vào `.mgt`.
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
- `MangaReader.spec` dùng icon `MangaReader.ico`, đóng kèm thư mục `HL Fonts (Unicode)` (bộ HL Comic; Reader còn nạp font người dùng đã nhập từ thư mục font cá nhân) và loại các gói nặng Reader không dùng: `torch`, `tensorflow`, `cv2`, `easyocr`, `paddle`, `scipy`, `pandas`, `matplotlib`, `pymupdf`.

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

## 4. Không dùng nữa: build Editor `.exe` dạng thư mục

Mục 3 ở trên ghi lại cách cũ `./build_release.ps1` để tham khảo. Đừng phát hành bản đó. File `dist/MangaEditor/` (~3,7 GB) và `release/MangaEditor-win64-*.zip` sinh ra từ lệnh này có thể xoá để lấy lại dung lượng đĩa.

## 5. Kiểm tra trên máy sạch

- **Editor:** giải nén cả zip, chạy `MangaEditor.exe`, chờ cài Python và PyTorch xong (cửa sổ console tự đóng, Editor mở). Kiểm tra: mở ảnh/thư mục, OCR và mask, lưu/mở JSON, dịch và sửa text, Ctrl+cuộn để zoom; đóng rồi mở lại để chắc lần sau không cài lại. Phần cài đặt lần đầu (tải Python và PyTorch) chưa được chạy thử trên máy sạch khi build v0.3.0.
- **Reader:** chạy `MangaReader.exe`. Kiểm tra: mở thư mục ảnh và file CBZ/ZIP/RAR, mở JSON, chuyển chế độ đọc (webtoon / 1 trang / 2 trang), bật chế độ chỉnh sửa (chọn nhiều, resize, xoay, xoá, Ctrl+Z, bảng thuộc tính bên phải), lưu JSON.
- Nếu Windows SmartScreen hiện cảnh báo, chọn "More info" rồi "Run anyway" (file chưa ký số).

## 6. Phát hành lên GitHub

1. Commit và push mã nguồn (`git add`, `git commit`, `git push origin master`).
2. Tạo tag và push tag:

   ```powershell
   git tag v0.3.0
   git push origin v0.3.0
   ```

3. Vào GitHub, mục Releases, chọn Draft a new release, chọn tag `v0.3.0`.
4. Đặt tiêu đề (ví dụ `v0.3.0`), dán ghi chú từ `RELEASE_NOTES_TEMPLATE.md`.
5. Kéo vào `MangaEditor-portable-v0.3.0.zip` và `MangaReader-win64-v0.3.0.zip`, rồi Publish.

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
