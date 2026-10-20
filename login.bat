@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe src\login.py --login-only
if errorlevel 1 pause
