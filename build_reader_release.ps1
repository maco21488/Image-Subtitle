param(
    [string]$Version = "",
    [switch]$Clean
)

# Builds the single-file MangaReader.exe with PyInstaller and zips it into release\.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

# The version baked into the exe (what the updater compares against) lives in manga_editor\version.py.
$appVersion = [regex]::Match((Get-Content -LiteralPath (Join-Path $PSScriptRoot "manga_editor\version.py") -Raw), 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $Version) { $Version = "v$appVersion" }
if ($Version.TrimStart("v") -ne $appVersion) { throw "Version $Version does not match APP_VERSION $appVersion in manga_editor\version.py" }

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
