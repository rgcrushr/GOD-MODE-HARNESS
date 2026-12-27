@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Cloud Cat - Ollama Server
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
    set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
    goto found
)
where ollama.exe >nul 2>&1
if errorlevel 1 goto missing
set "OLLAMA=ollama.exe"

:found
"%OLLAMA%" list >nul 2>&1
if not errorlevel 1 (
    echo Ollama is already running. You do not need a second server.
    pause
    exit /b 0
)
echo Starting Ollama. Keep this window open while using it.
echo Do not publicly expose the Ollama API.
"%OLLAMA%" serve
if errorlevel 1 (
    echo.
    echo Ollama stopped or could not start. If the port is in use, check the Ollama tray app.
    pause
    exit /b 1
)
exit /b 0

:missing
echo Ollama was not found. Install it at https://ollama.com/download/windows
pause
exit /b 1
