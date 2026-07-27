@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title FinancialReportAssistant + MinerU

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
if not defined FIA_CONSOLE_LOG_LEVEL set "FIA_CONSOLE_LOG_LEVEL=INFO"

echo [%date% %time%] [BOOT] Loading local MySQL configuration...
if not exist "scripts\mysql_env.local.cmd" (
    echo [ERROR] Missing scripts\mysql_env.local.cmd
    pause
    exit /b 1
)
call "scripts\mysql_env.local.cmd"
echo [%date% %time%] [BOOT] Starting portable MySQL: home=%FIA_MYSQL_HOME% port=%FIA_MYSQL_PORT%
call "scripts\start_mysql_portable.cmd"
if errorlevel 1 (
    echo [ERROR] Portable MySQL failed to start.
    pause
    exit /b 1
)
echo [%date% %time%] [READY] Portable MySQL is available on 127.0.0.1:%FIA_MYSQL_PORT%

echo ============================================================
echo FinancialReportAssistant + MinerU live log console
echo Project: %CD%
echo Database: MySQL 8.4.10 on 127.0.0.1:%FIA_MYSQL_PORT%
echo Full log: %CD%\logs\app.log
echo Error log: %CD%\logs\errors.log
echo Console level: %FIA_CONSOLE_LOG_LEVEL%
echo Runtime logs below are emitted live and unbuffered.
echo Press Ctrl+C to stop the services.
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Project Python was not found: %CD%\.venv\Scripts\python.exe
    echo Install the project environment first.
    pause
    exit /b 1
)

if not exist ".mineru-venv\Scripts\mineru.exe" (
    echo [ERROR] MinerU CLI was not found: %CD%\.mineru-venv\Scripts\mineru.exe
    pause
    exit /b 1
)
if not exist ".mineru-venv\Scripts\mineru-api.exe" (
    echo [ERROR] MinerU API was not found: %CD%\.mineru-venv\Scripts\mineru-api.exe
    pause
    exit /b 1
)
if not exist "data\models\mineru\mineru.json" (
    echo [ERROR] MinerU configuration was not found: %CD%\data\models\mineru\mineru.json
    pause
    exit /b 1
)

echo [%date% %time%] [BOOT] Starting MinerU API and FinancialReportAssistant...
".venv\Scripts\python.exe" -u "run_app_with_mineru.py" %* 2>&1
set "APP_EXIT_CODE=%ERRORLEVEL%"
echo [%date% %time%] [SHUTDOWN] Application stack exited; stopping portable MySQL...
call "scripts\stop_mysql_portable.cmd"

echo.
echo ============================================================
echo Services exited with code: %APP_EXIT_CODE%
echo Review logs\app.log and logs\errors.log for diagnostics.
echo ============================================================
pause
endlocal & exit /b %APP_EXIT_CODE%
