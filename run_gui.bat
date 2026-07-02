@echo off
setlocal EnableExtensions DisableDelayedExpansion

chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "APP=%BASE_DIR%\organize_gui.py"
set "REQ=%BASE_DIR%\requirements.txt"
set "ANACONDA_PYTHON=D:\Application\Anaconda\python.exe"

if exist "%ANACONDA_PYTHON%" (
    set "PYTHON_CMD=%ANACONDA_PYTHON%"
) else (
    where py >nul 2>nul
    if "%ERRORLEVEL%"=="0" (
        set "PYTHON_CMD=py -3"
    ) else (
        where python >nul 2>nul
        if "%ERRORLEVEL%"=="0" (
            set "PYTHON_CMD=python"
        ) else (
            echo [ERROR] Python 3 was not found.
            pause
            exit /b 1
        )
    )
)

if not exist "%APP%" (
    echo [ERROR] organize_gui.py not found:
    echo %APP%
    pause
    exit /b 1
)

%PYTHON_CMD% -c "import streamlit, pandas" >nul 2>nul
if errorlevel 1 (
    echo Installing GUI dependencies for the current user...
    %PYTHON_CMD% -m pip install --user -r "%REQ%"
    if errorlevel 1 (
        echo [ERROR] Failed to install GUI dependencies.
        pause
        exit /b 1
    )
)

cd /d "%BASE_DIR%"
%PYTHON_CMD% -m streamlit run "%APP%"
exit /b %ERRORLEVEL%
