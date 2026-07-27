@echo off
setlocal
call "%~dp0mysql_env.local.cmd"
if errorlevel 1 exit /b 1

"%FIA_MYSQL_BIN%\mysqladmin.exe" --protocol=TCP --host=127.0.0.1 --port=%FIA_MYSQL_PORT% --user=root --password=%FIA_MYSQL_ROOT_PASSWORD% shutdown
exit /b %ERRORLEVEL%
