@echo off
rem ============================================================
rem  Campus Network Fault Helper - one-click launcher (Windows)
rem  Double-click: start the Flask server and open the browser.
rem  Picks the first Python that has all dependencies installed.
rem ============================================================
cd /d "%~dp0"

echo.
echo ============================================================
echo   Campus Network Fault Helper - one-click launcher
echo ============================================================
echo.

set "PYEXE="
set "DEPS=import flask, flask_sqlalchemy, flask_login, werkzeug"

rem --- 1) project-local venv (if present) ---
for %%P in ("%~dp0.venv\Scripts\python.exe" "%~dp0venv\Scripts\python.exe") do (
    if not defined PYEXE if exist %%P (
        %%P -c "%DEPS%" >nul 2>nul
        if not errorlevel 1 set "PYEXE=%%P"
    )
)

rem --- 2) python on PATH ---
if not defined PYEXE (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "%DEPS%" >nul 2>nul
        if not errorlevel 1 set "PYEXE=python"
    )
)

rem --- 3) Windows Python launcher ---
if not defined PYEXE (
    py -3 -c "%DEPS%" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py -3"
)

rem --- 4) local fallback interpreter (if present) ---
if not defined PYEXE if exist "C:\Users\21431\.workbuddy\binaries\python\versions\3.13.12\python.exe" (
    "C:\Users\21431\.workbuddy\binaries\python\versions\3.13.12\python.exe" -c "%DEPS%" >nul 2>nul
    if not errorlevel 1 set "PYEXE=C:\Users\21431\.workbuddy\binaries\python\versions\3.13.12\python.exe"
)

if not defined PYEXE (
    echo [ERROR] No Python with required packages found.
    echo         Run:  python -m pip install -r requirements.txt
    echo         Then double-click this file again.
    echo.
    pause
    exit /b 1
)

echo [INFO] Python: %PYEXE%

netstat -ano | findstr ":5000 " | findstr "LISTENING" >nul 2>nul
if not errorlevel 1 (
    echo [INFO] Server is already running. Opening browser...
    start "" "http://127.0.0.1:5000"
    exit /b 0
)

echo [INFO] Starting server. The browser will open in a few seconds.
echo [INFO] URL   : http://127.0.0.1:5000
echo [INFO] To stop: press Ctrl+C in this window.
echo.

start "" /min powershell -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process 'http://127.0.0.1:5000'"

%PYEXE% app.py

echo.
echo [INFO] Server stopped.
pause
