@echo off
REM Starts the Site Progress app server with HTTPS/SSL enabled
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u tools\app_server.py %*
) else (
    python -u tools\app_server.py %*
)
pause
