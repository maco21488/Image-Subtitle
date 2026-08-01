@echo off
REM Run script cho Windows
REM Chay ung dung Manga Editor

setlocal enabledelayedexpansion

REM Change to script directory
cd /d "%~dp0"

REM Check Python installation
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python khong duoc cai dat hoac khong trong PATH!
    echo.
    pause
    exit /b 1
)

REM Check if requirements are installed
python -c "import PyQt6; import torch" >nul 2>&1
if errorlevel 1 (
    echo.
    echo [WARNING] Dependencies chua duoc cai dat!
    echo.
    echo Vui long chay setup.bat trc tien:
    echo   setup.bat
    echo.
    pause
    exit /b 1
)

REM Run the application
echo [OK] Dang khoi dong ung dung...
python run.py
pause
