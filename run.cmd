@echo off
REM Site Progress - local launcher (Windows).
REM Opens its own console so the server survives this window closing.
REM The server runs the preflight probes itself, so hardware status is printed
REM automatically at startup. No extra flags needed.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo [fatal] No virtualenv at .venv
    echo         Create it with:
    echo             python -m venv .venv
    echo             .venv\Scripts\python -m pip install -r requirements\windows-arm64.txt
    echo             .venv\Scripts\python -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)
REM The server prints the full preflight report to this console at startup.
REM (No `| tee` here: tee is a Unix tool and does not exist in cmd.exe - using
REM it silently swallows the whole command, so Python never runs.)
".venv\Scripts\python.exe" -m site_progress %*
echo.
echo Server stopped (exit %ERRORLEVEL%).
pause
