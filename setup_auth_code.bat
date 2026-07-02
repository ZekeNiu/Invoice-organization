@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem One-time QQ Mail IMAP auth-code setup v5.1
rem This .bat intentionally uses ASCII only to avoid Chinese encoding problems in Windows CMD.

chcp 65001 >nul

echo.
echo ============================================================
echo Set QQ Mail IMAP auth code
echo ============================================================
echo.
echo Use the QQ Mail IMAP/SMTP auth code, not your QQ password.
echo The input below is hidden.
echo.

for /f "usebackq delims=" %%A in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Read-Host 'Enter QQ Mail IMAP auth code' -AsSecureString; $b=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($p); try { $plain=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($b); [Environment]::SetEnvironmentVariable('QQ_MAIL_AUTH_CODE',$plain,'User'); [Console]::Out.Write($plain) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }"`) do set "QQ_MAIL_AUTH_CODE=%%A"

if "%QQ_MAIL_AUTH_CODE%"=="" (
    echo.
    echo [ERROR] Empty auth code. Nothing was saved.
    pause
    exit /b 1
)

echo.
echo Saved to Windows user environment variable: QQ_MAIL_AUTH_CODE
echo You can now run run_organize.bat.
echo.
pause
exit /b 0
