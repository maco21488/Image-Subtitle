@echo off
setlocal
cd /d "%~dp0"

set "MANGA_EDITOR_HOME=%LOCALAPPDATA%\MangaEditor"
set "MANGA_SKIP_CUDA_SETUP=1"
set "PYDIR=%MANGA_EDITOR_HOME%\python"

rem First run (or after an update that changed requirements.txt): download Python and the AI packages.
set "NEED_SETUP=0"
if not exist "%PYDIR%\python.exe" set "NEED_SETUP=1"
if not exist "%MANGA_EDITOR_HOME%\requirements.installed.txt" set "NEED_SETUP=1"
if "%NEED_SETUP%"=="0" (
    fc /b "%~dp0app\requirements.txt" "%MANGA_EDITOR_HOME%\requirements.installed.txt" >nul 2>&1
    if errorlevel 1 set "NEED_SETUP=1"
)

set "PS_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS_EXE%" set "PS_EXE=powershell"

if "%NEED_SETUP%"=="1" (
    "%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap.ps1" -AppDir "%~dp0app" -DataDir "%MANGA_EDITOR_HOME%"
    if errorlevel 1 (
        echo.
        echo Setup failed. Check your internet connection and run MangaEditor.bat again.
        pause
        exit /b 1
    )
)

start "" "%PYDIR%\pythonw.exe" "%~dp0app\run.py"
