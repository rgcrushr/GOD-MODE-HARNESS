@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title Cloud Cat - Desktop

where py.exe >nul 2>&1
if errorlevel 1 goto python
py.exe -3 -c "import sys, tkinter; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto python
py.exe -3 gui.py
goto done

:python
where python.exe >nul 2>&1
if errorlevel 1 goto missing
python.exe -c "import sys, tkinter; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto missing
python.exe gui.py
goto done

:missing
echo Python 3.10 or newer with Tkinter was not found.
echo Install Python from https://www.python.org/downloads/windows/
echo Select Add Python to PATH, then open this file again.
pause
exit /b 1

:done
if errorlevel 1 pause
