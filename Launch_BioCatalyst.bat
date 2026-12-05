@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
    py -3 app.py
    if errorlevel 1 pause
    exit /b
)
where python >nul 2>nul
if %errorlevel% equ 0 (
    python app.py
    if errorlevel 1 pause
    exit /b
)
echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/windows/ and enable the PATH option.
pause
