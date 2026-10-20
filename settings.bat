@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Missing .venv\Scripts\pythonw.exe. Run init_config.bat first.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" tools\settings_gui.py
