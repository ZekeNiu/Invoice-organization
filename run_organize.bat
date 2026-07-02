@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Invoice organizer launcher v5.2
rem This .bat intentionally uses ASCII only to avoid Chinese encoding problems in Windows CMD.

chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "SCRIPT=%BASE_DIR%\organize.py"
set "CONFIG=%BASE_DIR%\config.json"
set "AUTH_ENV=QQ_MAIL_AUTH_CODE"

echo.
echo ============================================================
echo Invoice Organizer v5.2
echo Base directory: %BASE_DIR%
echo ============================================================
echo.

if not exist "%SCRIPT%" (
    echo [ERROR] organize.py not found:
    echo %SCRIPT%
    pause
    exit /b 1
)

if not exist "%CONFIG%" (
    echo [ERROR] config.json not found:
    echo %CONFIG%
    pause
    exit /b 1
)

where py >nul 2>nul
if "%ERRORLEVEL%"=="0" (
    set "PYTHON_CMD=py -3"
) else (
    where python >nul 2>nul
    if "%ERRORLEVEL%"=="0" (
        set "PYTHON_CMD=python"
    ) else (
        echo [ERROR] Python 3 was not found.
        echo Install Python 3 and select "Add Python to PATH" during installation.
        pause
        exit /b 1
    )
)

echo [1/4] Checking QQ Mail auth code...
if "%QQ_MAIL_AUTH_CODE%"=="" (
    echo QQ_MAIL_AUTH_CODE is not set for this Windows user.
    echo You need the QQ Mail IMAP/SMTP auth code, not your QQ password.
    echo The input below is hidden.
    echo.
    for /f "usebackq delims=" %%A in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Read-Host 'Enter QQ Mail IMAP auth code' -AsSecureString; $b=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($p); try { $plain=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($b); [Environment]::SetEnvironmentVariable('QQ_MAIL_AUTH_CODE',$plain,'User'); [Console]::Out.Write($plain) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }"`) do set "QQ_MAIL_AUTH_CODE=%%A"
    if "%QQ_MAIL_AUTH_CODE%"=="" (
        echo [ERROR] Empty auth code. Stopped.
        pause
        exit /b 1
    )
    echo Auth code saved to Windows user environment variable: QQ_MAIL_AUTH_CODE
    echo.
)

echo [2/4] Checking Python dependency: pypdf...
%PYTHON_CMD% -c "import pypdf" >nul 2>nul
if errorlevel 1 (
    echo pypdf is not installed. Trying to install it for the current user...
    %PYTHON_CMD% -m pip install --user pypdf
    if errorlevel 1 (
        echo [WARNING] pypdf installation failed. The script can still run, but PDF text recognition will be weaker.
    )
)

echo [3/4] Running organizer...
cd /d "%BASE_DIR%"
%PYTHON_CMD% "%SCRIPT%"
set "RUN_CODE=%ERRORLEVEL%"

if not "%RUN_CODE%"=="0" (
    echo.
    echo [ERROR] organize.py failed. Exit code: %RUN_CODE%
    echo Check log file:
    echo %BASE_DIR%\organize_log.txt
    pause
    exit /b %RUN_CODE%
)

echo.
echo [4/4] Done.
echo Log file:
echo %BASE_DIR%\organize_log.txt
echo.
pause
exit /b 0
