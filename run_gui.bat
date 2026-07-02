@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Browser GUI launcher.
rem This file intentionally uses ASCII-only messages to avoid CMD encoding issues.

chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "APP=%BASE_DIR%\organize_gui.py"
set "CONDA_EXE=D:\Application\Anaconda\Scripts\conda.exe"
set "GUI_ENV=invoice_gui"
set "STREAMLIT_URL=http://localhost:8501"
set "STREAMLIT_HEADLESS=false"

if "%INVOICE_GUI_NO_BROWSER%"=="1" set "STREAMLIT_HEADLESS=true"

echo.
echo ============================================================
echo Invoice Organizer GUI
echo Base directory: %BASE_DIR%
echo URL: %STREAMLIT_URL%
echo ============================================================
echo.

if not exist "%APP%" (
    echo [ERROR] organize_gui.py not found:
    echo %APP%
    pause
    exit /b 1
)

if not exist "%CONDA_EXE%" (
    echo [ERROR] Conda was not found:
    echo %CONDA_EXE%
    echo.
    echo Install Anaconda or update CONDA_EXE in this file.
    pause
    exit /b 1
)

"%CONDA_EXE%" run --no-capture-output -n "%GUI_ENV%" python --version >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Conda environment was not found: %GUI_ENV%
    echo.
    echo Run this once to create the GUI environment:
    echo %BASE_DIR%\setup_gui_env.bat
    echo.
    echo This launcher only starts the browser GUI. It will not ask for the QQ Mail auth code.
    echo If you see an auth-code prompt, you are running run_organize.bat or an older launcher.
    pause
    exit /b 1
)

for /f "usebackq delims=" %%P in (`"%CONDA_EXE%" run --no-capture-output -n "%GUI_ENV%" python -c "import sys; print(sys.executable)"`) do set "GUI_PYTHON=%%P"

echo [1/3] Using Python:
echo %GUI_PYTHON%
echo.

echo [2/3] Checking GUI dependencies...
"%CONDA_EXE%" run --no-capture-output -n "%GUI_ENV%" python -c "import streamlit, pandas, pypdf" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] GUI dependencies are incomplete in environment: %GUI_ENV%
    echo.
    echo Run this once to install or repair them:
    echo %BASE_DIR%\setup_gui_env.bat
    pause
    exit /b 1
)

cd /d "%BASE_DIR%"

echo [3/3] Starting browser GUI...
echo If the browser does not open, visit:
echo %STREAMLIT_URL%
echo.
if "%INVOICE_GUI_NO_BROWSER%"=="1" (
    echo Browser auto-open is disabled for this run.
) else (
    powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 3; Start-Process '%STREAMLIT_URL%'" >nul 2>nul
)
"%CONDA_EXE%" run --no-capture-output -n "%GUI_ENV%" python -m streamlit run "%APP%" --server.port 8501 --server.headless %STREAMLIT_HEADLESS% --browser.gatherUsageStats false
exit /b %ERRORLEVEL%
