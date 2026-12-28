@echo off
setlocal enableextensions
cd /d "%~dp0"
title DMSE Inventory Server

echo ==================================================
echo   DMSE Inventory - One-Click Launcher
echo ==================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo ERROR: Python was not found. Please install Python 3.12+ and add it to PATH.
        pause
        exit /b 1
    )
    echo [1/4] Installing Python dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo ERROR: Failed to install Python dependencies.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Using existing Python virtual environment.
)

if not exist "app\dist\spa\index.html" (
    echo [2/4] Building PWA frontend...
    pushd app
    if not exist "node_modules" call npm install
    call npm run build
    if errorlevel 1 (
        popd
        echo ERROR: Frontend build failed. Ensure Node.js is installed.
        pause
        exit /b 1
    )
    popd
) else (
    echo [2/4] Frontend PWA build found.
)

echo [3/4] Running database migrations...
".venv\Scripts\python.exe" manage.py migrate --noinput
if errorlevel 1 (
    echo ERROR: Database migration failed.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -c "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE','greaterwms.settings'); django.setup(); from django.contrib.auth import get_user_model; User=get_user_model(); raise SystemExit(0 if User.objects.exists() else 1)"
if errorlevel 1 (
    echo [3/4] Empty database detected - seeding demo labs, chemicals, and accounts...
    ".venv\Scripts\python.exe" manage.py seed_dmse_demo
)

echo.
echo [4/4] Starting DMSE Inventory at http://127.0.0.1:8000
echo.
echo   Demo logins (if seeded):
echo     Sys Admin : sysadmin  / AdminPass123!
echo     Chemist   : chemist   / ChemPass123!
echo     Academic  : academic  / AcadPass123!
echo     Tech Off. : to_syn    / OfficerPass123!
echo     Lab Att.  : la_syn    / AttendantPass123!
echo     Student   : student1  / StudentPass123!
echo.
echo   Press Ctrl+C to stop the server.
echo ==================================================

start "" /b cmd /c "timeout /t 2 /nobreak >nul & start "" http://127.0.0.1:8000"
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000

if errorlevel 1 (
    echo.
    echo Server exited with an error.
    pause
)
endlocal
