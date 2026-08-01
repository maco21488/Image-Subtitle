param(
    [string]$Version = "v0.1.0",
    [switch]$Clean,
    [string]$SpecFile = "MangaEditor.spec",
    [string]$MainExeName = "MangaEditor.exe"
)

$ErrorActionPreference = "Stop"

function Write-Step {
    param([string]$Message)
    Write-Host "[build-release] $Message" -ForegroundColor Cyan
}

if (-not (Test-Path -LiteralPath $SpecFile)) {
    throw "Spec file not found: $SpecFile"
}

if ($Clean) {
    Write-Step "Cleaning previous build artifacts"
    if (Test-Path -LiteralPath "build") { Remove-Item -LiteralPath "build" -Recurse -Force }
    if (Test-Path -LiteralPath "dist") { Remove-Item -LiteralPath "dist" -Recurse -Force }
}

Write-Step "Running PyInstaller with $SpecFile"
pyinstaller $SpecFile

$distFolder = Join-Path (Get-Location) "dist"
if (-not (Test-Path -LiteralPath $distFolder)) {
    throw "dist folder not found after build"
}

$targetFolder = $null
$candidates = Get-ChildItem -LiteralPath $distFolder -Directory
foreach ($dir in $candidates) {
    $exePath = Join-Path $dir.FullName $MainExeName
    if (Test-Path -LiteralPath $exePath) {
        $targetFolder = $dir.FullName
        break
    }
}

if (-not $targetFolder) {
    throw "Could not find output folder containing $MainExeName under dist"
}

$releaseDir = Join-Path (Get-Location) "release"
if (-not (Test-Path -LiteralPath $releaseDir)) {
    New-Item -ItemType Directory -Path $releaseDir | Out-Null
}

$zipName = "MangaEditor-win64-$Version.zip"
$zipPath = Join-Path $releaseDir $zipName
if (Test-Path -LiteralPath $zipPath) {
    Remove-Item -LiteralPath $zipPath -Force
}

Write-Step "Compressing $targetFolder -> $zipPath"
Compress-Archive -Path (Join-Path $targetFolder "*") -DestinationPath $zipPath

Write-Step "Build completed"
Write-Host "Release archive: $zipPath" -ForegroundColor Green
Write-Host "Next: upload this file to GitHub Releases" -ForegroundColor Yellow
