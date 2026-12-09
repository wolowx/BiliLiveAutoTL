@echo off
cd /d "%~dp0"

if /i "%~1"=="--run" goto run_bot

if not exist ".venv\Scripts\pythonw.exe" (
    echo Missing .venv\Scripts\pythonw.exe. Run init_config.bat first.
    pause
    exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0tools\settings_gui.py"
exit /b 0

:run_bot
if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv\Scripts\python.exe. Run init_config.bat first.
    pause
    exit /b 1
)
set DANMAKUBOT_WINDOW=1
title DanmakuBot
"%~dp0.venv\Scripts\python.exe" "%~dp0src\main.py"
if errorlevel 1 pause
