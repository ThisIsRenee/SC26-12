@echo off
setlocal
call "%~dp0mysql_env.local.cmd"
if errorlevel 1 exit /b 1

"%FIA_MYSQL_BIN%\mysqladmin.exe" --protocol=TCP --host=127.0.0.1 --port=%FIA_MYSQL_PORT% --user=%FIA_MYSQL_APP_USER% --password=%FIA_MYSQL_APP_PASSWORD% ping --silent >nul 2>&1
if not errorlevel 1 exit /b 0

powershell.exe -NoProfile -Command "Start-Process -FilePath '%FIA_MYSQL_BIN%\mysqld.exe' -ArgumentList '--defaults-file=\"%FIA_MYSQL_CONFIG%\"','--console' -WindowStyle Hidden"

for /L %%I in (1,1,30) do (
    "%FIA_MYSQL_BIN%\mysqladmin.exe" --protocol=TCP --host=127.0.0.1 --port=%FIA_MYSQL_PORT% --user=%FIA_MYSQL_APP_USER% --password=%FIA_MYSQL_APP_PASSWORD% ping --silent >nul 2>&1
    if not errorlevel 1 exit /b 0
    timeout /t 1 /nobreak >nul
)

echo [ERROR] MySQL did not become ready. Review "%FIA_MYSQL_HOME%\logs\mysql-error.log".
exit /b 1
