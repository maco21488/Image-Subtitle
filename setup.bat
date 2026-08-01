@echo off
REM Setup script cho Windows
REM Chạy lần đầu tiên để setup toàn bộ dependencies

setlocal enabledelayedexpansion

echo.
echo ===============================================================================
echo  MANGA EDITOR - AUTO SETUP
echo ===============================================================================
echo.
echo Script nay se setup toan bo dependencies va CUDA/PyTorch tu dong.
echo.
echo. Thoi gian cai dat: ~10-15 phut (tuy vao toc do internet)
echo.
pause

REM Check Python installation
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python khong duoc cai dat hoac khong trong PATH!
    echo.
    echo Vui long cai dat Python 3.10+ tu: https://www.python.org/
    echo.
    pause
    exit /b 1
)

echo [OK] Python detected
echo.

REM Run setup script
echo Dang chay setup script...
python setup.py
if errorlevel 1 (
    echo.
    echo [ERROR] Setup that bai!
    echo.
    pause
    exit /b 1
)

echo.
echo ===============================================================================
echo  SETUP HOAN THANH!
echo ===============================================================================
echo.
echo Ban co the chay ung dung bang lenh:
echo   python run.py
echo.
pause
