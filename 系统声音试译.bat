@echo off
cd /d "%~dp0"
chcp 65001 >nul
title BiliLiveAutoTL System Audio Test
if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv\Scripts\python.exe. Run init_config.bat first.
    pause
    exit /b 1
)
echo Starting system audio test. Play system audio now; logs show below in real time.
echo Press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" "tools\system_audio_test.py" %*
if errorlevel 1 pause
exit /b %ERRORLEVEL%
