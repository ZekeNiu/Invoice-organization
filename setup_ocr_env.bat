@echo off
setlocal EnableExtensions DisableDelayedExpansion

set "CONDA_EXE=D:\Application\Anaconda\Scripts\conda.exe"
set "ENV_NAME=invoice_ocr"

if not exist "%CONDA_EXE%" (
    echo [ERROR] Conda was not found:
    echo %CONDA_EXE%
    pause
    exit /b 1
)

echo Creating or updating OCR environment: %ENV_NAME%
"%CONDA_EXE%" create -n "%ENV_NAME%" python=3.11 -y
if errorlevel 1 exit /b 1

"%CONDA_EXE%" run -n "%ENV_NAME%" python -m pip install --upgrade pip
"%CONDA_EXE%" run -n "%ENV_NAME%" python -m pip install paddlepaddle paddleocr pymupdf pillow
if errorlevel 1 exit /b 1

echo.
echo OCR environment is ready.
pause
exit /b 0
