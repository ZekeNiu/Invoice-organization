@echo off
setlocal EnableExtensions DisableDelayedExpansion

chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "CONDA_EXE=D:\Application\Anaconda\Scripts\conda.exe"
set "ENV_NAME=invoice_ocr"

if not exist "%CONDA_EXE%" (
    echo [ERROR] Conda was not found:
    echo %CONDA_EXE%
    pause
    exit /b 1
)

echo Creating or updating OCR environment: %ENV_NAME%
"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python --version >nul 2>nul
if errorlevel 1 (
    "%CONDA_EXE%" create -n "%ENV_NAME%" python=3.11 -y
    if errorlevel 1 exit /b 1
) else (
    echo Environment already exists: %ENV_NAME%
)

"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python -m pip install --upgrade pip
"%CONDA_EXE%" run --no-capture-output -n "%ENV_NAME%" python -m pip install paddlepaddle paddleocr pymupdf pillow
if errorlevel 1 exit /b 1

echo.
echo OCR environment is ready.
pause
exit /b 0
