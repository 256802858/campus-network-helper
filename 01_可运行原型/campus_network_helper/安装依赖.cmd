@echo off
rem ============================================================
rem  Campus Network Fault Helper - dependency installer (Windows)
rem  Double-click: install Python dependencies, then start the app.
rem  For first-time users who do not have the packages installed.
rem ============================================================
cd /d "%~dp0"

echo.
echo ============================================================
echo   Campus Network Fault Helper - install dependencies
echo ============================================================
echo.

set "PYEXE="
set "DEPS=flask flask_sqlalchemy flask_login werkzeug"

rem --- 1) Windows Python launcher (preferred) ---
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py -3"
)

rem --- 2) python on PATH ---
if not defined PYEXE (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import sys" >nul 2>nul
        if not errorlevel 1 set "PYEXE=python"
    )
)

if not defined PYEXE (
    echo [ERROR] Python not found.
    echo         Install Python 3.11 ~ 3.13 from https://www.python.org/downloads/
    echo         Remember to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

echo [INFO] Python : %PYEXE%
echo [INFO] Installing 4 required packages ...
%PYEXE% -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Installation failed. Check your network or pip configuration.
    echo         You can also run manually:
    echo           %PYEXE% -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

echo.
echo [INFO] Dependencies ready. Starting the system ...
call "%~dp0启动系统.cmd"
