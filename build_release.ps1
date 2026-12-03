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
