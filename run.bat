@echo off
setlocal enabledelayedexpansion

echo ========================================================
echo        Starting TeamDeploy Cloud Platform
echo ========================================================
echo.

REM Check if Docker is available
where docker >nul 2>nul
if %errorlevel% equ 0 (
    echo [OK] Docker detected. Starting full multi-container stack...
    echo Starting PostgreSQL, Redis, Control Plane, and Build Worker...
    docker compose -f docker-compose.dev.yml up --build
    goto :end
)

REM Check if Python is installed
python --version >nul 2>nul
if %errorlevel% neq 0 (
    echo [!] Neither Docker nor Python was detected.
    echo.
    echo To run TeamDeploy, please install ONE of the following:
    echo   1. Python 3.12 (Recommended & fastest):
    echo      Run in terminal: winget install --id Python.Python.3.12 --scope user
    echo      Or download from: https://www.python.org/downloads/
    echo.
    echo   2. Docker Desktop:
    echo      Download from: https://www.docker.com/products/docker-desktop/
    echo.
    pause
    exit /b 1
)

echo [OK] Python detected. Starting in standalone local mode...
cd control-plane

if not exist .venv (
    echo Creating virtual environment (.venv)...
    python -m venv .venv
)

echo Activating virtual environment...
call .venv\Scripts\activate.bat

echo Installing / verifying dependencies...
pip install --quiet fastapi uvicorn sqlalchemy jinja2 pydantic-settings

echo.
echo ========================================================
echo  TeamDeploy is running!
echo  Web Dashboard : http://localhost:8000/
echo  API Swagger   : http://localhost:8000/docs
echo ========================================================
echo.

start http://localhost:8000/
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

:end
pause
