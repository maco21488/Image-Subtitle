param(
    [string]$Version = ""
)

# Stages release\MangaEditor with only the files the app needs; MangaEditor.exe downloads Python and the
# AI packages on first launch.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

# The version the updater compares against lives in manga_editor\version.py.
$appVersion = [regex]::Match((Get-Content -LiteralPath (Join-Path $root "manga_editor\version.py") -Raw), 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $Version) { $Version = "v$appVersion" }
if ($Version.TrimStart("v") -ne $appVersion) { throw "Version $Version does not match APP_VERSION $appVersion in manga_editor\version.py" }
$stage = Join-Path $root "release\MangaEditor"
$app = Join-Path $stage "app"

function Write-Step([string]$Message) { Write-Host "[portable-release] $Message" -ForegroundColor Cyan }

if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Path $app | Out-Null

Write-Step "Building MangaEditor.exe launcher"
$launcherDist = Join-Path $root "build\launcher-dist"
$previous = $ErrorActionPreference
$ErrorActionPreference = "Continue"  # PyInstaller logs to stderr, which "Stop" would treat as a failure
py -m PyInstaller (Join-Path $root "MangaEditorLauncher.spec") --noconfirm --distpath $launcherDist --workpath (Join-Path $root "build\launcher")
$exitCode = $LASTEXITCODE
$ErrorActionPreference = $previous
if ($exitCode -ne 0) { throw "PyInstaller failed with exit code $exitCode" }
$launcherExe = Join-Path $launcherDist "MangaEditor.exe"
if (-not (Test-Path -LiteralPath $launcherExe)) { throw "MangaEditor.exe launcher was not produced" }
Copy-Item -LiteralPath $launcherExe -Destination $stage

Write-Step "Copying launcher scripts"
foreach ($name in "MangaEditor.bat", "bootstrap.ps1", "README_run.txt") {
    Copy-Item -LiteralPath (Join-Path $root "portable\$name") -Destination $stage
}

Write-Step "Copying application"
Copy-Item -LiteralPath (Join-Path $root "portable\bootstrap_deps.py") -Destination $app
Copy-Item -LiteralPath (Join-Path $root "run.py") -Destination $app
Copy-Item -LiteralPath (Join-Path $root "requirements.txt") -Destination $app
Set-Content -LiteralPath (Join-Path $app "VERSION") -Value $Version

$package = Join-Path $app "manga_editor"
New-Item -ItemType Directory -Path $package | Out-Null
Copy-Item -Path (Join-Path $root "manga_editor\*.py") -Destination $package

# Comic text detector: Python sources only. The weights are downloaded on first use; data/ is training material.
$detectorSource = Join-Path $root "comic-text-detector"
$detector = Join-Path $app "comic-text-detector"
New-Item -ItemType Directory -Path $detector | Out-Null
foreach ($name in "inference.py", "basemodel.py") {
    Copy-Item -LiteralPath (Join-Path $detectorSource $name) -Destination $detector
}
foreach ($folder in "utils", "models") {
    $target = Join-Path $detector $folder
    Copy-Item -Path (Join-Path $detectorSource $folder) -Destination $target -Recurse `
        -Exclude "__pycache__", "*.pt", "*.pth", "*.onnx", "*.pyc"
}
Get-ChildItem -Path $detector -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem -Path $detector -Recurse -File | Where-Object { $_.Extension -in ".pt", ".pth", ".onnx", ".pyc" } | Remove-Item -Force

$zipPath = Join-Path $root "release\MangaEditor-portable-$Version.zip"
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
Write-Step "Compressing -> $zipPath"
Compress-Archive -Path $stage -DestinationPath $zipPath

$bytes = (Get-ChildItem -LiteralPath $stage -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("Release folder: {0} ({1:N2} MB)" -f $stage, ($bytes / 1MB)) -ForegroundColor Green
Write-Host ("Release archive: {0}" -f $zipPath) -ForegroundColor Green
