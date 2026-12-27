@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title Cloud Cat - Private Mobile Server
where py.exe >nul 2>&1
if errorlevel 1 goto python
py.exe -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto python
py.exe -3 start_mobile_server.py %*
goto done

:python
where python.exe >nul 2>&1
if errorlevel 1 goto missing
python.exe -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto missing
python.exe start_mobile_server.py %*
goto done

:missing
echo Python 3.10 or newer was not found. Follow START HERE.html.
pause
exit /b 1

:done
if errorlevel 1 pause
