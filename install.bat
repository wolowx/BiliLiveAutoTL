@echo off
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
  py -3.12 "tools\bootstrap.py"
  goto end
)

python "tools\bootstrap.py"

:end
pause
