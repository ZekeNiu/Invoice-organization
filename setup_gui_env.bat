@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem One-time setup for the browser GUI environment.
rem OCR uses setup_ocr_env.bat and a separate invoice_ocr environment.
rem This file intentionally uses ASCII-only messages to avoid CMD encoding issues.

chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "CONDA_EXE=D:\Application\Anaconda\Scripts\conda.exe"
set "ENV_NAME=invoice_gui"
set "REQ=%BASE_DIR%\requirements.txt"

echo.
echo ============================================================
echo Invoice Organizer GUI environment setup
echo Environment: %ENV_NAME%
echo Base directory: %BASE_DIR%
echo ============================================================
echo.

if not exist "%CONDA_EXE%" (
    echo [ERROR] Conda was not found:
    echo %CONDA_EXE%
    echo.
    echo Install Anaconda or update CONDA_EXE in this file.
    pause
    exit /b 1
)

if not exist "%REQ%" (
    echo [ERROR] requirements.txt not found:
    echo %REQ%
    pause
    exit /b 1
)

"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python --version >nul 2>nul
if errorlevel 1 (
    echo [1/4] Creating conda environment: %ENV_NAME%
    "%CONDA_EXE%" create -n "%ENV_NAME%" python=3.11 -y
    if errorlevel 1 (
        echo [ERROR] Failed to create environment: %ENV_NAME%
        pause
        exit /b 1
    )
) else (
    echo [1/4] Environment already exists: %ENV_NAME%
)

echo [2/4] Upgrading pip...
"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python -m pip install --upgrade pip
if errorlevel 1 (
    echo [ERROR] Failed to upgrade pip.
    pause
    exit /b 1
)

echo [3/4] Installing GUI dependencies...
"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python -m pip install -r "%REQ%"
if errorlevel 1 (
    echo [ERROR] Failed to install GUI dependencies.
    pause
    exit /b 1
)

echo [4/4] Verifying GUI dependencies...
"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python -c "import streamlit, pandas, pypdf; print('GUI dependencies OK')"
if errorlevel 1 (
    echo [ERROR] Dependency verification failed.
    pause
    exit /b 1
)

echo.
echo GUI environment is ready.
echo You can now run:
echo %BASE_DIR%\run_gui.bat
echo.
pause
exit /b 0
