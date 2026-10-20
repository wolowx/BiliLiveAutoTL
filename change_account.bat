@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe src\login.py --login-only --change-account
if errorlevel 1 pause
