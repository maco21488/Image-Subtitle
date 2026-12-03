param(
    [Parameter(Mandatory = $true)][string]$AppDir,
    [Parameter(Mandatory = $true)][string]$DataDir,
    [switch]$SkipTorch
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$PythonVersion = "3.12.10"
$pyDir = Join-Path $DataDir "python"
$pyExe = Join-Path $pyDir "python.exe"

function Write-Step([string]$Message) {
    Write-Host "[MangaEditor] $Message" -ForegroundColor Cyan
}

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $Exe @Arguments
    $code = $LASTEXITCODE
    $ErrorActionPreference = $previous
    if ($code -ne 0) { throw "$Exe exited with code $code" }
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

if (-not (Test-Path -LiteralPath $pyExe)) {
    Write-Step "Downloading Python $PythonVersion (about 10 MB)..."
    $zip = Join-Path $env:TEMP "python-$PythonVersion-embed-amd64.zip"
    Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $zip
    if (Test-Path -LiteralPath $pyDir) { Remove-Item -LiteralPath $pyDir -Recurse -Force }
    Expand-Archive -LiteralPath $zip -DestinationPath $pyDir -Force
    Remove-Item -LiteralPath $zip -Force

    # The embeddable build ignores site-packages unless its ._pth file enables them.
    $pth = Get-ChildItem -LiteralPath $pyDir -Filter "python*._pth" | Select-Object -First 1
    $stdlibZip = [IO.Path]::GetFileNameWithoutExtension($pth.Name).Replace("._pth", "") + ".zip"
    New-Item -ItemType Directory -Force -Path (Join-Path $pyDir "Lib\site-packages") | Out-Null
    Set-Content -LiteralPath $pth.FullName -Value @($stdlibZip, ".", "Lib\site-packages", "import site")
}

$previous = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $pyExe -m pip --version *> $null
$hasPip = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $previous
if (-not $hasPip) {
    Write-Step "Installing pip..."
    $getPip = Join-Path $env:TEMP "get-pip.py"
    Invoke-WebRequest -UseBasicParsing -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getPip
    Invoke-Native $pyExe @($getPip, "--no-warn-script-location")
    Remove-Item -LiteralPath $getPip -Force
}

Write-Step "Downloading AI packages (PyTorch, OCR engines...). This can take 10-20 minutes the first time."
$depsArgs = @((Join-Path $AppDir "bootstrap_deps.py"))
if ($SkipTorch) { $depsArgs += "--skip-torch" }
Invoke-Native $pyExe $depsArgs

Copy-Item -LiteralPath (Join-Path $AppDir "requirements.txt") -Destination (Join-Path $DataDir "requirements.installed.txt") -Force
Write-Step "Setup complete."
