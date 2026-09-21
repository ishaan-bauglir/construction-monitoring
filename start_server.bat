@echo off
rem Starts the construction-monitoring app server on http://127.0.0.1:8000
rem Keeps running; close this window to stop the server.
cd /d "%~dp0"
echo Starting server on http://127.0.0.1:8000/ui/ ...
.venv\Scripts\python.exe -u tools\app_server.py --host 127.0.0.1 --port 8000
pause
